"""MuJoCo digital twin of our SO-101 follower.

The solid arm shows where the robot IS (observation.state); a translucent blue "ghost" arm shows where it
is being TOLD to go (action: the leader arm during teleop, the policy during a rollout). The gripper's
recent path is drawn as a trail. The arm is driven kinematically (joint angles set directly, no physics),
so a replay is exactly what the real arm did.

    mjpython sim/twin.py replay <dataset dir | episode .npz> [--episode N] [--speed 1.0] [--loop]
    mjpython sim/twin.py replay <...> --video out.mp4          # render to MP4 instead of a window
    mjpython sim/twin.py live [--port 9876]                     # mirror a running teleop/rollout (sim/tap.py)

On macOS the interactive window needs `mjpython` (ships with the mujoco package); --video works with plain python.
Joint values follow LeRobot's so101 convention (use_degrees=True): degrees from the middle of each joint's
calibrated range, which is also the zero of the model (TheRobotStudio so101_new_calib). Gripper is 0..100.
"""

from __future__ import annotations

import argparse
import json
import queue
import socket
import sys
import threading
import time
from collections import deque
from pathlib import Path

import mujoco
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import objects  # noqa: E402

SIM_DIR = Path(__file__).resolve().parent
ROBOT_XML = SIM_DIR / "so101" / "so101_new_calib_camera.xml"
JOINTS = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"]
GHOST_RGBA = (0.25, 0.65, 1.0, 0.28)
TRAIL_LEN = 90  # frames (3 s at 30 fps)
LIVE_PORT = 9876
CALIBRATION = SIM_DIR.parent / "calibration" / "robots" / "so_follower" / "follower.json"
# Table plane. With the calibration offsets below, the lowest point the real gripper reaches in our recordings
# (1st percentile over bear_horizontal, 29 Nov) is 1.8 cm under the base: that is where it touches the table.
# The base stands on a mounting plate that fills the gap.
DESK_Z = -0.018
BASE_BOTTOM_Z = -0.0024  # lowest point of the model's base meshes


# ---------------------------------------------------------------- model

def _add_scene(spec: mujoco.MjSpec) -> None:
    spec.visual.headlight.diffuse = (0.55, 0.55, 0.55)
    spec.visual.headlight.ambient = (0.35, 0.35, 0.35)
    spec.visual.global_.offwidth = 1280
    spec.visual.global_.offheight = 720
    spec.add_texture(name="sky", type=mujoco.mjtTexture.mjTEXTURE_SKYBOX, builtin=mujoco.mjtBuiltin.mjBUILTIN_GRADIENT,
                     rgb1=(0.92, 0.93, 0.95), rgb2=(0.55, 0.6, 0.68), width=256, height=1536)
    spec.add_texture(name="desk", type=mujoco.mjtTexture.mjTEXTURE_2D, builtin=mujoco.mjtBuiltin.mjBUILTIN_CHECKER,
                     rgb1=(0.78, 0.72, 0.64), rgb2=(0.74, 0.68, 0.6), mark=mujoco.mjtMark.mjMARK_EDGE,
                     markrgb=(0.6, 0.55, 0.5), width=300, height=300)
    mat = spec.add_material(name="desk", texrepeat=(20, 20), texuniform=True, reflectance=0.0)
    mat.textures[mujoco.mjtTextureRole.mjTEXROLE_RGB] = "desk"
    wb = spec.worldbody
    wb.add_light(pos=(0.3, -0.3, 1.5), dir=(-0.2, 0.2, -1), type=mujoco.mjtLightType.mjLIGHT_DIRECTIONAL, diffuse=(0.6, 0.6, 0.6), castshadow=1)
    wb.add_geom(name="desk", type=mujoco.mjtGeom.mjGEOM_PLANE, size=(1, 1, 0.01), pos=(0, 0, DESK_Z), material="desk",
                contype=0, conaffinity=0)
    plate_h = (BASE_BOTTOM_Z - DESK_Z) / 2
    wb.add_geom(name="mount_plate", type=mujoco.mjtGeom.mjGEOM_BOX, size=(0.055, 0.06, plate_h),
                pos=(0.0, 0, DESK_Z + plate_h), rgba=(0.25, 0.25, 0.27, 1), contype=0, conaffinity=0)
    # fixed views: a 3/4 overview and a side view. The arm reaches along +x from the origin.
    for name, pos, target in [("overview", (0.78, -0.55, 0.55), (0.2, 0.05, 0.13)),
                              ("side", (0.17, -0.55, 0.14), (0.17, 0.0, 0.1))]:
        wb.add_camera(name=name, pos=pos, quat=_look_at(pos, target), fovy=45)


def _look_at(pos, target, up=(0.0, 0.0, 1.0)) -> np.ndarray:
    """Quaternion of a MuJoCo camera at pos looking at target (camera looks along its -z, y is up)."""
    f = np.subtract(target, pos, dtype=float)
    f /= np.linalg.norm(f)
    x = np.cross(f, up)
    x /= np.linalg.norm(x)
    y = np.cross(x, f)
    quat = np.zeros(4)
    mujoco.mju_mat2Quat(quat, np.column_stack([x, y, -f]).flatten())
    return quat


def build_model(ghost: bool = True) -> mujoco.MjModel:
    spec = mujoco.MjSpec.from_file(str(ROBOT_XML))
    _add_scene(spec)
    objects.add_to_spec(spec)
    if ghost:
        g = mujoco.MjSpec.from_file(str(ROBOT_XML))
        for m in g.materials:
            m.rgba = GHOST_RGBA
        for geom in g.geoms:
            geom.contype = geom.conaffinity = 0
        for geom in list(g.body("base").geoms):  # the base never moves: a ghost copy only tints the real one
            g.delete(geom)
        for a in list(g.actuators):  # kinematic twin: no actuators needed, and the names would clash
            g.delete(a)
        frame = spec.worldbody.add_frame()
        frame.attach_body(g.body("base"), "ghost_", "")
    return spec.compile()


def _calibration_offsets() -> np.ndarray:
    """Degrees to add to LeRobot joint values to get the model's joint angles.

    LeRobot (use_degrees=True) measures each joint from the middle of the range swept during calibration,
    (range_min + range_max) / 2. The model's zero is the pose the arm was held in when calibrating, which the
    homing offset maps to raw 2047. The two differ by a few degrees (8.7 on our elbow), which put the gripper
    up to 4 cm through the table. Uses our follower's calibration; other teams' data gets the same correction.
    """
    off = np.zeros(6)
    try:
        cal = json.loads(CALIBRATION.read_text())
        for i, j in enumerate(JOINTS[:5]):
            off[i] = ((cal[j]["range_min"] + cal[j]["range_max"]) / 2 - 2047) * 360 / 4095
    except (OSError, KeyError, ValueError):
        print(f"twin: no calibration at {CALIBRATION}, joint zeros may be off by a few degrees", file=sys.stderr)
    return off


JOINT_OFFSETS_DEG = _calibration_offsets()


def lerobot_to_qpos(v) -> np.ndarray:
    """LeRobot so101 joint vector (5 x degrees, gripper 0..100) -> MuJoCo joint angles (rad)."""
    v = np.asarray(v, dtype=float)
    q = np.deg2rad(v[:6] + JOINT_OFFSETS_DEG).copy()
    q[5] = np.deg2rad(-10.0) + np.clip(v[5], 0, 100) / 100.0 * np.deg2rad(110.0)  # gripper: closed..open
    return q


class Twin:
    def __init__(self, ghost: bool = True):
        self.model = build_model(ghost)
        self.data = mujoco.MjData(self.model)
        self.has_ghost = ghost
        self.desk_z = DESK_Z
        adr = lambda name: self.model.jnt_qposadr[mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_JOINT, name)]
        self.q_real = np.array([adr(j) for j in JOINTS])
        self.q_ghost = np.array([adr("ghost_" + j) for j in JOINTS]) if ghost else None
        self.tip = mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_SITE, "gripperframe")
        self.trail: deque[np.ndarray] = deque(maxlen=TRAIL_LEN)
        self.plan: list[np.ndarray] = []  # future tip positions of the policy's current action chunk

    def set(self, state, action=None) -> None:
        self.data.qpos[self.q_real] = lerobot_to_qpos(state)
        if self.has_ghost:
            # no action known: the ghost sits inside the real arm
            self.data.qpos[self.q_ghost] = lerobot_to_qpos(action if action is not None else state)
        mujoco.mj_kinematics(self.model, self.data)  # also places the mocap objects (sim/objects.py)
        mujoco.mj_camlight(self.model, self.data)  # fixed cameras and lights need this too
        self.trail.append(self.data.site_xpos[self.tip].copy())

    def tip_positions(self, joint_vectors) -> list[np.ndarray]:
        """Forward kinematics of the gripper tip for a sequence of LeRobot joint vectors (for the plan line)."""
        d = mujoco.MjData(self.model)
        out = []
        for v in joint_vectors:
            d.qpos[self.q_real] = lerobot_to_qpos(v)
            mujoco.mj_kinematics(self.model, d)
            out.append(d.site_xpos[self.tip].copy())
        return out

    def draw_overlays(self, scn: mujoco.MjvScene, reset: bool) -> None:
        """Trail (orange, fading) and policy plan (green) as capsules in the scene's spare geom slots."""
        if reset:
            scn.ngeom = 0
        def seg(a, b, rgba, width):
            if scn.ngeom >= scn.maxgeom:
                return
            g = scn.geoms[scn.ngeom]
            mujoco.mjv_initGeom(g, mujoco.mjtGeom.mjGEOM_CAPSULE, np.zeros(3), np.zeros(3), np.zeros(9), np.asarray(rgba, np.float32))
            mujoco.mjv_connector(g, mujoco.mjtGeom.mjGEOM_CAPSULE, width, a, b)
            scn.ngeom += 1
        pts = list(self.trail)
        for i in range(1, len(pts)):
            alpha = 0.15 + 0.85 * i / len(pts)
            seg(pts[i - 1], pts[i], (1.0, 0.45, 0.1, alpha), 0.0025)
        for i in range(1, len(self.plan)):
            seg(self.plan[i - 1], self.plan[i], (0.1, 0.85, 0.3, 0.9), 0.003)


# ---------------------------------------------------------------- episodes

def load_episode(src: Path, episode: int) -> dict:
    """state/action/fps/task of one episode, from a LeRobot dataset folder or an .npz made by sim_export.py."""
    if src.suffix == ".npz":
        z = np.load(src, allow_pickle=False)
        meta = json.loads(str(z["meta"]))
        return {"state": z["state"], "action": z["action"], "fps": meta.get("fps", 30), "task": meta.get("task", ""),
                "label": meta.get("sequence", src.stem)}
    import pandas as pd
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    info = json.loads((src / "meta" / "info.json").read_text())
    parts = []
    for f in sorted((src / "data").glob("*/*.parquet")):
        try:
            tab = pq.read_table(f, columns=["observation.state", "action", "frame_index", "task_index", "episode_index"])
        except Exception:  # the file a running `just record` is still writing has no footer yet
            continue
        parts.append(tab.filter(pc.equal(tab["episode_index"], episode)).to_pandas())
    t = pd.concat(parts).sort_values("frame_index") if parts else pd.DataFrame()
    if t.empty:
        sys.exit(f"{src}: no episode {episode} (it has {info.get('total_episodes')})")
    task = ""
    tp = src / "meta" / "tasks.parquet"
    if tp.exists():
        tasks = pd.read_parquet(tp)
        ti = int(t["task_index"].iloc[0])
        hit = tasks[tasks["task_index"] == ti] if "task_index" in tasks.columns else tasks.iloc[[ti]]
        task = str(hit.index[0]) if len(hit) else ""
    return {"state": np.stack(t["observation.state"]), "action": np.stack(t["action"]), "fps": info["fps"],
            "task": task, "label": f"{src.name} episode {episode}"}


# ---------------------------------------------------------------- output

def _hud(ep: dict, i: int) -> tuple[str, str]:
    n = len(ep["state"])
    return (f"{ep['label']}\n{ep['task']}", f"frame {i + 1}/{n}  t={i / ep['fps']:.1f}s")


def _describe(fixtures: dict, mode: str | None) -> str:
    if mode == "box" and fixtures.get("box"):
        b = fixtures["box"]
        return f"box at ({b['center'][0]:.2f}, {b['center'][1]:.2f}), {b['height'] * 100:.0f} cm tall"
    if mode == "rack":
        r = fixtures.get("rack") or objects.DEFAULT_RACK
        how = "learned from releases" if r.get("learned") else "placed from too few releases, check it"
        return f"rack at ({r['center'][0]:.2f}, {r['center'][1]:.2f}), {np.degrees(r['yaw']):.0f} deg ({how})"
    return "no fixture"


def _analyse(twin: Twin, ep: dict):
    preset, fixtures = objects.analyse_episode(twin, ep)
    twin.trail.clear()
    where = ", ".join(f"({p[0]:.2f}, {p[1]:.2f}{', ' + p[2] if len(p) > 2 else ''})" for p in preset)
    print(f"scene from the robot's own grasps: objects at {where or '-'}; "
          f"{_describe(fixtures, objects.task_mode(ep['task']))}")
    return preset, fixtures


def scene_for(twin: Twin, ep: dict) -> "objects.SceneTracker":
    preset, fixtures = _analyse(twin, ep)
    return objects.SceneTracker(twin, ep["task"], fixtures, preset)


def render_video(ep: dict, out: Path, camera: str, speed: float) -> None:
    import cv2

    twin = Twin()
    scene = scene_for(twin, ep)
    w, h = 1280, 720
    r = mujoco.Renderer(twin.model, h, w)
    fps = ep["fps"]
    step = max(1, round(speed))  # >1x: skip frames; video stays at the dataset fps
    vw = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for i in range(len(ep["state"])):
        twin.set(ep["state"][i], ep["action"][i])
        scene.step(ep["state"][i], ep["action"][i], i)
        if i % step:
            continue
        r.update_scene(twin.data, camera=camera)
        twin.draw_overlays(r.scene, reset=False)
        img = cv2.cvtColor(r.render(), cv2.COLOR_RGB2BGR)
        top, bottom = _hud(ep, i)
        for k, line in enumerate(top.split("\n")):
            cv2.putText(img, line, (24, 44 + 34 * k), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (30, 30, 30), 2, cv2.LINE_AA)
        cv2.putText(img, bottom, (24, h - 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (30, 30, 30), 2, cv2.LINE_AA)
        cv2.putText(img, "solid: real arm   blue ghost: commanded   orange: gripper path", (w - 760, h - 28),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (60, 60, 60), 1, cv2.LINE_AA)
        vw.write(img)
    vw.release()
    print(f"wrote {out} ({len(ep['state'])} frames, {len(ep['state']) / fps:.1f} s of robot time)")


def _viewer(twin: Twin):
    import mujoco.viewer

    v = mujoco.viewer.launch_passive(twin.model, twin.data, show_left_ui=False, show_right_ui=False)
    with v.lock():
        v.cam.type = mujoco.mjtCamera.mjCAMERA_FIXED
        v.cam.fixedcamid = mujoco.mj_name2id(twin.model, mujoco.mjtObj.mjOBJ_CAMERA, "overview")
    return v


def _push(v, twin: Twin, texts=None) -> None:
    with v.lock():
        twin.draw_overlays(v.user_scn, reset=True)
    # set_texts takes the viewer lock itself: calling it inside `with v.lock()` deadlocks
    if texts is not None and hasattr(v, "set_texts"):
        v.set_texts((mujoco.mjtFontScale.mjFONTSCALE_150, mujoco.mjtGridPos.mjGRID_TOPLEFT, texts[0], texts[1]))
    v.sync()


def replay_window(ep: dict, speed: float, loop: bool) -> None:
    twin = Twin()
    preset, fixtures = _analyse(twin, ep)
    v = _viewer(twin)
    dt = 1.0 / (ep["fps"] * speed)
    while v.is_running():
        twin.trail.clear()
        with v.lock():  # the tracker reshapes model geoms: never while the viewer thread is drawing
            scene = objects.SceneTracker(twin, ep["task"], fixtures, preset)
        t0 = time.perf_counter()
        for i in range(len(ep["state"])):
            if not v.is_running():
                return
            with v.lock():
                twin.set(ep["state"][i], ep["action"][i])
                scene.step(ep["state"][i], ep["action"][i], i)
            top, bottom = _hud(ep, i)
            _push(v, twin, (top.replace("\n", " | "), bottom))
            time.sleep(max(0.0, t0 + (i + 1) * dt - time.perf_counter()))
        if not loop:
            while v.is_running():  # keep the last pose up until the window is closed
                time.sleep(0.1)
            return


def learn_scene(srcs: list[Path]) -> None:
    """Where the box or rack is, from every release in some datasets -> sim/scene.json (live mode and replays).

    For the rack, give recordings of several shapes (shape_circle shape_triangle ...): two or more stations fix
    its direction; with one, the direction stays the default."""
    twin, releases, mode = Twin(ghost=False), [], None
    for src in srcs:
        info = json.loads((src / "meta" / "info.json").read_text())
        for e in range(info["total_episodes"]):
            try:
                ep = load_episode(src, e)
            except SystemExit:  # episode still being recorded
                continue
            mode = mode or objects.task_mode(ep["task"])
            tr = objects.run_events(twin, ep)
            named = objects._named_shape(ep["task"])
            releases += [(ev["pos"], named) for ev in tr.events if ev["event"] == "release"]
    src = ", ".join(p.name for p in srcs)
    if mode not in ("box", "rack"):
        sys.exit(f"{src}: the task sentence names neither a box nor a rack/shapes, nothing to learn")
    scene = objects.load_scene()
    if mode == "box":
        drops = [p for p, _ in releases if p[2] > DESK_Z + 0.06]
        if not drops:
            sys.exit(f"{src}: no drops from above the table found, so no box to place")
        scene["box"] = objects.box_from_drops(drops, DESK_Z)
    else:
        if not releases:
            sys.exit(f"{src}: no releases found, so no rack to place")
        scene["rack"] = objects.rack_from_releases(releases, DESK_Z)
    scene["last"] = mode
    scene.setdefault("sources", {})[mode] = f"{src} ({len(releases)} releases)"
    objects.SCENE_FILE.write_text(json.dumps(scene, indent=2))
    print(f"{_describe(scene, mode)}, from {len(releases)} releases -> {objects.SCENE_FILE}")


def _preset(fixtures: dict) -> list:
    """Objects placed by hand (`just sim-objects`, or typed in the live twin): [(x, y, kind)]."""
    return [(o["pos"][0], o["pos"][1], o["kind"]) for o in fixtures.get("objects", [])]


def save_objects(objs: list[dict]) -> dict:
    """Store the hand-placed objects in sim/scene.json; they sit on the table with the box (box mode)."""
    scene = objects.load_scene()
    scene["objects"] = objs
    if objs:
        scene["last"] = "box"
    objects.SCENE_FILE.write_text(json.dumps(scene, indent=2))
    return scene


def _kind(word: str) -> str | None:
    k = word.strip().lower().replace("_", " ")
    return k if k in objects.KINDS else None


def place_objects(tokens: list[str], clear: bool) -> None:
    """`twin.py objects tree 30 -10 snowman 30 0 bear 22 0`: kind and x, y in cm from the robot base
    (x forward, away from the base; y to the robot's left)."""
    objs = [] if clear else objects.load_scene().get("objects", [])
    if len(tokens) % 3:
        sys.exit("give objects as: <kind> <x cm> <y cm> ...")
    for i in range(0, len(tokens), 3):
        kind = _kind(tokens[i])
        if not kind:
            sys.exit(f"unknown object {tokens[i]!r}; one of: {', '.join(k.replace(' ', '_') for k in objects.KINDS)}")
        objs = [o for o in objs if o["kind"] != kind] + [{"kind": kind, "pos": [float(tokens[i + 1]) / 100,
                                                                                 float(tokens[i + 2]) / 100]}]
    save_objects(objs)
    for o in objs:
        print(f"{o['kind']:10s} x {100 * o['pos'][0]:5.1f} cm  y {100 * o['pos'][1]:5.1f} cm")
    print(f"{len(objs)} objects -> {objects.SCENE_FILE}")


def _stdin_lines(q: "queue.Queue[str]") -> None:
    for line in sys.stdin:
        q.put(line.strip())


def live_window(port: int) -> None:
    """Show what sim/tap.py streams over UDP: {"state": [...], "action": [...]} and {"chunk": [[...], ...]}."""
    twin = Twin()
    v = _viewer(twin)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", port))
    sock.settimeout(0.05)
    print(f"twin listening on udp 127.0.0.1:{port}; start `just teleop-sim` or `just rollout-sim ...`", flush=True)
    fixtures = objects.load_scene()
    print(f"scene: {_describe(fixtures, fixtures.get('last'))} (sim/scene.json; `just sim-scene <dataset>` to relearn)",
          flush=True)
    print("objects: hold the gripper over one and type its name + Enter (tree, snowman, bear, ...) to place it there; "
          "'reset' puts them back, 'clear' removes them", flush=True)
    task = ""
    with v.lock():  # the tracker reshapes model geoms: never while the viewer thread is drawing
        scene = objects.SceneTracker(twin, task, fixtures, _preset(fixtures))
    commands: queue.Queue[str] = queue.Queue()
    threading.Thread(target=_stdin_lines, args=(commands,), daemon=True).start()
    state, action, last, n, chunks, logged, drawn = None, None, 0.0, 0, 0, time.time(), 0.0
    while v.is_running():
        while not commands.empty():  # typed in the twin's terminal
            cmd = commands.get()
            if not cmd:
                continue
            objs = fixtures.get("objects", [])
            if cmd == "clear":
                fixtures = save_objects([])
            elif _kind(cmd) and state is not None:
                with v.lock():
                    tip = twin.data.site_xpos[twin.tip].copy()
                kind = _kind(cmd)
                fixtures = save_objects([o for o in objs if o["kind"] != kind]
                                        + [{"kind": kind, "pos": [round(float(tip[0]), 4), round(float(tip[1]), 4)]}])
                print(f"{kind} placed at x {100 * tip[0]:.1f} cm, y {100 * tip[1]:.1f} cm (saved in sim/scene.json)",
                      flush=True)
            elif _kind(cmd):
                print("no arm data yet: start `just teleop-sim` first, then point the gripper at the object", flush=True)
                continue
            elif cmd != "reset":
                print(f"unknown command {cmd!r}: an object name, 'reset' or 'clear'", flush=True)
                continue
            with v.lock():
                scene = objects.SceneTracker(twin, task, fixtures, _preset(fixtures))

        # wait for the first packet, then drain everything queued so the window never lags behind the arm
        msgs = []
        try:
            msgs.append(json.loads(sock.recv(65536)))
            sock.setblocking(False)
            while True:
                msgs.append(json.loads(sock.recv(65536)))
        except (socket.timeout, BlockingIOError):
            pass
        finally:
            sock.settimeout(0.05)
        for msg in msgs:
            if msg.get("task") and msg["task"] != task:  # the tap repeats the task sentence: new task, new objects
                task = msg["task"]
                with v.lock():
                    scene = objects.SceneTracker(twin, task, fixtures, _preset(fixtures))
                print(f"task: {task}", flush=True)
            if "chunk" in msg:
                twin.plan = twin.tip_positions(msg["chunk"])
                chunks += 1
            state = msg.get("state", state)
            action = msg.get("action", action)
            if "state" in msg:
                with v.lock():
                    twin.set(state, action)
                    scene.step(state, action, n)
                n += 1
            last = time.time()
        status = "LIVE" if time.time() - last < 1.0 else "waiting for robot..."
        if time.time() - drawn >= 1 / 30:  # redraw at 30 Hz at most: more only burns CPU the recording needs
            drawn = time.time()
            _push(v, twin, (f"SO-101 digital twin  [{status}]", f"{n} frames  green: policy plan"))
        if time.time() - logged > 2.0:  # a line in the terminal too, to check the twin without looking at it
            logged = time.time()
            joints = " ".join(f"{x:6.1f}" for x in state) if state is not None else "-"
            held = "holding" if scene.held else "free"
            print(f"[{status}] frames {n}  chunks {chunks}  gripper {held}, {len(scene.events)} grasp/release events  "
                  f"state {joints}", flush=True)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("replay")
    r.add_argument("src", type=Path)
    r.add_argument("--episode", type=int, default=0)
    r.add_argument("--speed", type=float, default=1.0)
    r.add_argument("--loop", action="store_true")
    r.add_argument("--video", type=Path)
    r.add_argument("--camera", default="overview", choices=["overview", "side"])
    l = sub.add_parser("live")
    l.add_argument("--port", type=int, default=LIVE_PORT)
    sc = sub.add_parser("scene", help="learn where the box or rack is from a dataset's releases (sim/scene.json)")
    sc.add_argument("src", type=Path, nargs="+")
    ob = sub.add_parser("objects", help="put objects on the twin's table: <kind> <x cm> <y cm> ... (from the base)")
    ob.add_argument("tokens", nargs="*")
    ob.add_argument("--clear", action="store_true", help="drop the objects placed before")
    a = p.parse_args()
    if a.cmd == "objects":
        place_objects(a.tokens, a.clear)
    elif a.cmd == "scene":
        learn_scene([p.expanduser() for p in a.src])
    elif a.cmd == "replay":
        ep = load_episode(a.src.expanduser(), a.episode)
        if a.video:
            render_video(ep, a.video, a.camera, a.speed)
        else:
            replay_window(ep, a.speed, a.loop)
    else:
        live_window(a.port)


if __name__ == "__main__":
    main()
