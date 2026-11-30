"""The task's objects in the digital twin, placed from what the robot itself did.

No camera calibration needed: the gripper tells us everything. While it holds something, the measured
gripper opening stays well above the commanded one (the object is between the jaws: e.g. 9 measured vs 4
commanded), so
    grasp   = that starts near the table  -> the object was here
    release = the jaws open again         -> the object drops (into the box, or onto its rack station)
For a replay the whole episode is analysed first, so the object already stands where it will be picked.
Live, an object appears the moment it is grasped.

Two fixtures, chosen by the task sentence:
  box  (Task 1: "Put the tree in the box")   placed under the high releases
  rack (Task 2: "... on the rack" / shapes)  5 stations with 1..5 pegs, placed from where pieces are released;
                                             a piece released on a station takes that station's shape
`just sim-scene <dataset>` learns where the fixture is from a whole recording (sim/scene.json), for live mode.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import mujoco
import numpy as np

N_SLOTS = 5
HIDDEN = (0.0, 0.0, -1.0)  # under the desk
SCENE_FILE = Path(__file__).resolve().parent / "scene.json"
G = mujoco.mjtGeom

# kind -> (geom type, size or mesh name, rgba, half height); sizes are MuJoCo half-sizes (m)
KINDS = {
    "tree": (G.mjGEOM_CYLINDER, (0.016, 0.03, 0), (0.12, 0.5, 0.2, 1), 0.03),
    "polar bear": (G.mjGEOM_ELLIPSOID, (0.02, 0.014, 0.022), (0.97, 0.97, 0.97, 1), 0.022),
    "bear": (G.mjGEOM_ELLIPSOID, (0.02, 0.014, 0.022), (0.93, 0.91, 0.87, 1), 0.022),  # ours: white, red scarf
    "snowman": (G.mjGEOM_ELLIPSOID, (0.015, 0.015, 0.028), (0.97, 0.97, 0.99, 1), 0.028),
    "reindeer": (G.mjGEOM_ELLIPSOID, (0.022, 0.011, 0.024), (0.5, 0.32, 0.18, 1), 0.024),
    "gift": (G.mjGEOM_BOX, (0.017, 0.017, 0.017), (0.85, 0.12, 0.15, 1), 0.017),
    "cube": (G.mjGEOM_BOX, (0.015, 0.015, 0.015), (0.95, 0.75, 0.1, 1), 0.015),
    # Task 2 shape rack (colours from the wrist camera, 29 Nov)
    "circle": (G.mjGEOM_CYLINDER, (0.022, 0.011, 0), (0.80, 0.66, 0.78, 1), 0.011),
    "rectangle": (G.mjGEOM_BOX, (0.018, 0.024, 0.011), (0.96, 0.87, 0.66, 1), 0.011),
    "triangle": (G.mjGEOM_MESH, "prism_triangle", (0.95, 0.72, 0.6, 1), 0.011),
    "square": (G.mjGEOM_BOX, (0.024, 0.024, 0.011), (0.55, 0.8, 0.7, 1), 0.011),
    "house": (G.mjGEOM_MESH, "prism_house", (0.55, 0.68, 0.82, 1), 0.011),
}
SHAPE_WORDS = {"circle": "circle", "round": "circle", "ring": "circle", "rectangle": "rectangle", "two": "rectangle",
               "triangle": "triangle", "square": "square", "pentagon": "house", "house": "house"}
RACK_WORDS = ("rack", "peg", "shape", "insert", "sort")
COLOURS = {"green": (0.15, 0.65, 0.25, 1), "purple": (0.5, 0.25, 0.7, 1), "red": (0.85, 0.15, 0.15, 1),
           "blue": (0.2, 0.4, 0.85, 1), "yellow": (0.95, 0.8, 0.1, 1), "orange": (0.95, 0.5, 0.1, 1)}
OBJECT = (G.mjGEOM_ELLIPSOID, (0.018, 0.018, 0.022), (0.75, 0.75, 0.78, 1), 0.022)  # task names nothing we know
PIECE = (G.mjGEOM_CYLINDER, (0.02, 0.011, 0), (0.75, 0.75, 0.78, 1), 0.011)  # rack piece, shape not known yet
BOX_RGBA = (0.8, 0.12, 0.12, 0.55)  # see-through, so you can watch things land inside
WALL = 0.004
GRAB_RADIUS = 0.035  # a grasp takes an object only this close (real grasps land within ~2 cm of it)
MIN_HOLD = 12  # frames (0.4 s): shorter 'holds' are the jaws dragging while the arm moves, not a grasp

# Rack: stations along the rack's x axis, circle end first (as seen from the wrist camera); pegs in the rack frame
RACK_SPACING = 0.062
RACK_BASE = (0.175, 0.035, 0.007)  # half sizes
PEG_R, PEG_HALF = 0.004, 0.017
_s = 0.011
RACK_STATIONS = [
    ("circle", [(0, 0)]),
    ("rectangle", [(0, -_s), (0, _s)]),
    ("triangle", [(0, _s), (-_s, -0.7 * _s), (_s, -0.7 * _s)]),
    ("square", [(-_s, -_s), (_s, -_s), (-_s, _s), (_s, _s)]),
    ("house", [(-_s, -_s), (_s, -_s), (-_s, _s), (_s, _s), (0, 1.9 * _s)]),
]
# default rack pose until a recording says otherwise: to the right of the reach, running along +y
DEFAULT_RACK = {"center": [0.36, 0.0], "yaw": float(np.pi / 2), "learned": False}


def _station_offsets() -> np.ndarray:
    return (np.arange(len(RACK_STATIONS)) - (len(RACK_STATIONS) - 1) / 2) * RACK_SPACING


def task_mode(task: str) -> str | None:
    t = (task or "").lower()
    if any(w in t for w in RACK_WORDS) or any(w in t.split() for w in SHAPE_WORDS):
        return "rack"
    if "box" in t:
        return "box"
    return None


def kinds_from_task(task: str) -> list[tuple]:
    """Shapes for the objects the task sentence names, in the order they will probably be picked."""
    t = (task or "").lower()
    if task_mode(t) == "rack":
        named = [SHAPE_WORDS[w] for w in re.findall(r"[a-z]+", t) if w in SHAPE_WORDS]
        return [KINDS[k] for k in named] or [PIECE]
    if "cube" in t or "tower" in t or "stack" in t:
        cols = [c for c in re.findall(r"green|purple|red|blue|yellow|orange", t)] or ["green", "purple", "yellow"]
        gtype, size, _, hh = KINDS["cube"]
        return [(gtype, size, COLOURS[c], hh) for c in cols]
    found = sorted((t.find(k), k) for k in KINDS if k in t and k not in ("cube",) and k not in SHAPE_WORDS.values())
    found = [k for i, k in found if not (k == "bear" and "polar bear" in t)]
    return [KINDS[k] for k in found] or [OBJECT]


def _prism(points_xy, half_h) -> list[float]:
    v = []
    for z in (-half_h, half_h):
        for x, y in points_xy:
            v += [x, y, z]
    return v


def add_to_spec(spec: mujoco.MjSpec) -> None:
    """Mocap bodies for the objects, a box and a rack, all hidden until used. Called by twin.build_model."""
    spec.add_mesh(name="prism_triangle", uservert=_prism([(0, 0.026), (-0.025, -0.017), (0.025, -0.017)], 0.011))
    spec.add_mesh(name="prism_house", uservert=_prism([(-0.024, -0.022), (0.024, -0.022), (0.024, 0.012),
                                                      (0, 0.032), (-0.024, 0.012)], 0.011))
    wb = spec.worldbody
    for i in range(N_SLOTS):
        b = wb.add_body(name=f"obj{i}", mocap=True, pos=HIDDEN)
        b.add_geom(name=f"obj{i}", type=G.mjGEOM_ELLIPSOID, size=(0.02, 0.02, 0.02), rgba=(1, 1, 1, 1),
                   contype=0, conaffinity=0)
    box = wb.add_body(name="box", mocap=True, pos=HIDDEN)
    for part in ("floor", "n", "s", "e", "w"):
        box.add_geom(name=f"box_{part}", type=G.mjGEOM_BOX, size=(0.01, 0.01, 0.01), rgba=BOX_RGBA,
                     contype=0, conaffinity=0)
    rack = wb.add_body(name="rack", mocap=True, pos=HIDDEN)
    rack.add_geom(name="rack_base", type=G.mjGEOM_BOX, size=RACK_BASE, pos=(0, 0, RACK_BASE[2]),
                  rgba=(0.86, 0.72, 0.52, 1), contype=0, conaffinity=0)
    for (kind, pegs), sx in zip(RACK_STATIONS, _station_offsets()):
        for j, (px, py) in enumerate(pegs):
            rack.add_geom(name=f"peg_{kind}_{j}", type=G.mjGEOM_CYLINDER, size=(PEG_R, PEG_HALF, 0),
                          pos=(sx + px, py, 2 * RACK_BASE[2] + PEG_HALF), rgba=(0.93, 0.86, 0.72, 1),
                          contype=0, conaffinity=0)


def _yaw_quat(yaw: float) -> np.ndarray:
    return np.array([np.cos(yaw / 2), 0, 0, np.sin(yaw / 2)])


@dataclass
class Obj:
    slot: int
    half_h: float
    pos: np.ndarray
    status: str = "table"  # table | held | falling | resting
    offset: np.ndarray = field(default_factory=lambda: np.zeros(3))  # in the gripper's frame while held
    rest_z: float = 0.0
    kind: str = ""
    grab_frame: int = 0
    spawned: bool = False  # appeared at its grasp (no preset position)
    home: np.ndarray = field(default_factory=lambda: np.zeros(3))  # where it was before this grasp


class SceneTracker:
    def __init__(self, twin, task: str, fixtures: dict | None = None, preset: list | None = None):
        """fixtures: {"box": {...}} and/or {"rack": {...}}; preset: [(x, y) or (x, y, kind)] objects on the table."""
        self.desk = twin.desk_z
        self.m, self.d, self.tip = twin.model, twin.data, twin.tip
        self.task = task or ""
        self.kinds = kinds_from_task(task)
        fixtures = fixtures or {}
        mode = task_mode(task) or (fixtures.get("last") if not task else None)  # teleop has no task sentence
        self.box = fixtures.get("box") if mode == "box" else None
        self.rack = (fixtures.get("rack") or DEFAULT_RACK) if mode == "rack" else None
        self.objs: list[Obj] = []
        self.held: Obj | None = None
        self.hold_n = self.free_n = 0
        self.events: list[dict] = []
        self.mocap = [self.m.body_mocapid[self.m.body(f"obj{i}").id] for i in range(N_SLOTS)]
        for i in range(N_SLOTS):
            self.d.mocap_pos[self.mocap[i]] = HIDDEN
        self._place_box()
        self._place_rack()
        for p in preset or []:
            o = self._new(p[2] if len(p) > 2 else None)
            if o:
                o.pos = np.array([p[0], p[1], self.desk + o.half_h])
        self._write()

    # ---- setup
    def _set_shape(self, o: Obj, spec: tuple, kind: str = "") -> None:
        gtype, size, rgba, half_h = spec
        g = self.m.geom(f"obj{o.slot}").id
        self.m.geom_type[g] = gtype
        if gtype == G.mjGEOM_MESH:
            mesh = self.m.mesh(size).id
            self.m.geom_dataid[g] = mesh
            self.m.geom_size[g] = (0.03, 0.03, half_h)
            # the compiler stores mesh vertices re-centred on their inertia axes and folds that pose into geoms that
            # use the mesh; this geom got the mesh after compiling, so fold it in here
            self.m.geom_pos[g], self.m.geom_quat[g] = self.m.mesh_pos[mesh], self.m.mesh_quat[mesh]
        else:
            self.m.geom_dataid[g] = -1
            self.m.geom_size[g] = size
            self.m.geom_pos[g], self.m.geom_quat[g] = (0, 0, 0), (1, 0, 0, 0)
        self.m.geom_sameframe[g] = 0
        self.m.geom_rgba[g] = rgba
        self.m.geom_rbound[g] = 0.1  # culling radius: generous, since the shape was changed after compiling
        o.half_h, o.kind = half_h, kind

    def _new(self, kind: str | None = None) -> Obj | None:
        i = len(self.objs)
        if i >= N_SLOTS:
            return None
        o = Obj(slot=i, half_h=0.02, pos=np.array(HIDDEN, float))
        self._set_shape(o, KINDS[kind] if kind else self.kinds[min(i, len(self.kinds) - 1)], kind or "")
        self.objs.append(o)
        return o

    def _place_box(self) -> None:
        mid = self.m.body_mocapid[self.m.body("box").id]
        if not self.box:
            self.d.mocap_pos[mid] = HIDDEN
            return
        cx, cy = self.box["center"]
        s, h = self.box["size"] / 2, self.box["height"]
        self.d.mocap_pos[mid] = (cx, cy, self.desk)
        parts = {"floor": ((s, s, WALL / 2), (0, 0, WALL / 2)),
                 "n": ((s, WALL / 2, h / 2), (0, s, h / 2)), "s": ((s, WALL / 2, h / 2), (0, -s, h / 2)),
                 "e": ((WALL / 2, s, h / 2), (s, 0, h / 2)), "w": ((WALL / 2, s, h / 2), (-s, 0, h / 2))}
        for name, (size, pos) in parts.items():
            g = self.m.geom(f"box_{name}").id
            self.m.geom_size[g], self.m.geom_pos[g], self.m.geom_rbound[g] = size, pos, 0.3
            self.m.geom_sameframe[g] = 0  # compiled with pos 0: without this the offset is ignored

    def _place_rack(self) -> None:
        mid = self.m.body_mocapid[self.m.body("rack").id]
        if not self.rack:
            self.d.mocap_pos[mid] = HIDDEN
            return
        self.d.mocap_pos[mid] = (*self.rack["center"], self.desk)
        self.d.mocap_quat[mid] = _yaw_quat(self.rack["yaw"])

    def stations(self) -> list[tuple[str, np.ndarray]]:
        """(kind, world x, y) of each rack station."""
        if not self.rack:
            return []
        c, yaw = np.array(self.rack["center"]), self.rack["yaw"]
        axis = np.array([np.cos(yaw), np.sin(yaw)])
        return [(kind, c + off * axis) for (kind, _), off in zip(RACK_STATIONS, _station_offsets())]

    def _station_at(self, xy, radius=0.04):
        best = min(self.stations(), key=lambda s: np.linalg.norm(s[1] - xy), default=None)
        return best if best is not None and np.linalg.norm(best[1] - xy) < radius else None

    def _in_box(self, xy) -> bool:
        if not self.box:
            return False
        return bool(np.all(np.abs(np.asarray(xy) - self.box["center"]) < self.box["size"] / 2))

    def _support(self, o: Obj) -> float:
        """Height this object comes to rest at below its current x, y."""
        z = self.desk + (WALL if self._in_box(o.pos[:2]) else 0)
        for other in self.objs:
            if other is not o and other.status in ("resting", "table") and np.linalg.norm(other.pos[:2] - o.pos[:2]) < 0.025:
                z = max(z, other.pos[2] + other.half_h)
        return z + o.half_h

    # ---- per frame (after twin.set)
    def step(self, state, action, frame: int = 0) -> None:
        tip = self.d.site_xpos[self.tip].copy()
        R = self.d.site_xmat[self.tip].reshape(3, 3)
        g_meas = float(state[5])
        g_cmd = float(action[5]) if action is not None else g_meas
        gripping = 4.0 < g_meas < 40.0 and g_cmd < g_meas - 2.0  # jaws blocked by something
        if self.held is None:
            self.hold_n = self.hold_n + 1 if gripping and tip[2] < self.desk + 0.08 else 0
            if self.hold_n >= 3:
                self._grab(tip, R, frame)
        else:
            self.free_n = 0 if gripping else self.free_n + 1
            if self.free_n >= 2:
                self._release(tip, frame)
            else:
                self.held.pos = tip + R @ self.held.offset
        for o in self.objs:
            if o.status == "falling":
                o.pos[2] = max(o.rest_z, o.pos[2] - 0.015)  # ~0.45 m/s: readable, not physical
                if o.pos[2] <= o.rest_z:
                    o.status = "resting"
        self._write()

    def _release(self, tip, frame) -> None:
        o, self.held = self.held, None
        if frame - o.grab_frame < MIN_HOLD:  # not a real grasp: undo it
            self.events = [e for e in self.events if not (e["event"] == "grasp" and e["frame"] == o.grab_frame)]
            if o.spawned:
                o.status, o.pos = "gone", np.array(HIDDEN, float)
            else:
                o.status, o.pos = "resting", o.home.copy()
            return
        o.status = "falling"
        ev = {"event": "release", "frame": frame, "slot": o.slot, "pos": tip.tolist(), "in_box": self._in_box(tip[:2])}
        st = self._station_at(tip[:2]) if self.rack else None
        if st:  # on a rack station: slide down its pegs, and take its shape if we did not know it
            kind, xy = st
            if not o.kind:
                self._set_shape(o, KINDS[kind], kind)
            o.pos[:2] = xy
            o.rest_z = self.desk + 2 * RACK_BASE[2] + o.half_h
            ev["station"] = kind
            ev["correct"] = o.kind == kind
        else:
            o.rest_z = self._support(o)
        self.events.append(ev)

    def _grab(self, tip, R, frame) -> None:
        near = [o for o in self.objs if o.status in ("table", "resting") and np.linalg.norm(o.pos[:2] - tip[:2]) < GRAB_RADIUS]
        o = min(near, key=lambda o: np.linalg.norm(o.pos[:2] - tip[:2])) if near else self._new()
        if o is None:
            return
        o.spawned = not near
        if not near:  # live: we only learn where it was now
            o.pos = np.array([tip[0], tip[1], max(tip[2], self.desk + o.half_h)])
        o.home, o.grab_frame = o.pos.copy(), frame
        o.offset = R.T @ (o.pos - tip)
        o.status = "held"
        self.held = o
        self.events.append({"event": "grasp", "frame": frame, "slot": o.slot, "pos": o.pos.tolist()})

    def _write(self) -> None:
        yaw = self.rack["yaw"] if self.rack else 0.0
        for o in self.objs:
            self.d.mocap_pos[self.mocap[o.slot]] = o.pos
            self.d.mocap_quat[self.mocap[o.slot]] = _yaw_quat(yaw)  # pieces stay flat and lined up with the rack


# ---------------------------------------------------------------- learning the scene from data

def run_events(twin, ep: dict, fixtures: dict | None = None) -> SceneTracker:
    tr = SceneTracker(twin, ep["task"], fixtures)
    for k in range(len(ep["state"])):
        twin.set(ep["state"][k], ep["action"][k])
        tr.step(ep["state"][k], ep["action"][k], k)
    return tr


def analyse_episode(twin, ep: dict) -> tuple[list, dict]:
    """Dry run over an episode: where each object stood, and where the fixtures are."""
    fixtures = load_scene()
    mode = task_mode(ep["task"])
    tr = run_events(twin, ep, fixtures)
    if mode == "box":
        drops = [e["pos"] for e in tr.events if e["event"] == "release" and e["pos"][2] > tr.desk + 0.06]
        if drops:
            fixtures["box"] = box_from_drops(drops, tr.desk)
    if mode == "rack" and not (fixtures.get("rack") or {}).get("learned"):
        rel = [(e["pos"], _named_shape(ep["task"])) for e in tr.events if e["event"] == "release"]
        if rel:
            fixtures["rack"] = rack_from_releases(rel, tr.desk)
            tr = run_events(twin, ep, fixtures)  # again, so releases land on the stations just placed
    seen, preset = set(), []
    for e in tr.events:  # first grasp of each object = where it stood; its shape = where it went
        if e["event"] == "grasp" and e["slot"] not in seen:
            seen.add(e["slot"])
            kind = tr.objs[e["slot"]].kind or None
            preset.append((e["pos"][0], e["pos"][1], kind) if kind else tuple(e["pos"][:2]))
    return preset, fixtures


def _named_shape(task: str) -> str | None:
    named = [SHAPE_WORDS[w] for w in re.findall(r"[a-z]+", (task or "").lower()) if w in SHAPE_WORDS]
    return named[0] if len(named) == 1 else None


def box_from_drops(drops: list, desk: float) -> dict:
    d = np.array(drops)
    height = float(np.clip(np.median(d[:, 2]) - desk - 0.09, 0.06, 0.2))  # jaws open a few cm above the rim
    return {"center": d[:, :2].mean(0).tolist(), "size": 0.16, "height": round(height, 3)}


def rack_from_releases(releases: list, desk: float) -> dict:
    """Rack pose from where pieces were let go: [(xyz, shape name or None)].

    Direction: principal axis of the release points if they spread over more than one station, else the
    default. Known shapes (from the task sentence) fix which station each release belongs to; otherwise the
    stations are slid along the axis to fit the releases best."""
    releases = _rack_releases(releases, desk)
    if not releases:
        return dict(DEFAULT_RACK)
    xy = np.array([r[0][:2] for r in releases])
    yaw = DEFAULT_RACK["yaw"]
    # direction from the spread of station clusters (one cluster says nothing about it: keep the default)
    groups = {}
    for p, k in zip(xy, [r[1] for r in releases]):
        groups.setdefault(k, []).append(p)
    centres = np.array([np.median(g, axis=0) for g in groups.values()]) if None not in groups else xy
    if len(centres) >= 2 and np.ptp(centres, axis=0).max() > 0.6 * RACK_SPACING:
        u, s, vt = np.linalg.svd(centres - centres.mean(0))
        axis = vt[0]
        if np.dot(axis, [np.cos(yaw), np.sin(yaw)]) < 0:
            axis = -axis
        yaw = float(np.arctan2(axis[1], axis[0]))
    axis = np.array([np.cos(yaw), np.sin(yaw)])
    offs = _station_offsets()
    names = [k for k, _ in RACK_STATIONS]
    known = [(p, names.index(k)) for p, k in zip(xy, [r[1] for r in releases]) if k in names]
    if len(known) >= 2:  # two named shapes also tell the direction
        (p0, i0), (p1, i1) = known[0], known[-1]
        if i0 != i1 and np.dot(p1 - p0, axis) * (i1 - i0) < 0:
            axis, yaw = -axis, yaw + np.pi
    if known:
        center = np.mean([p - offs[i] * axis for p, i in known], axis=0)
    else:  # slide the 5 stations along the axis until the releases sit on them
        proj = (xy - xy.mean(0)) @ axis
        shifts = np.linspace(-2 * RACK_SPACING, 2 * RACK_SPACING, 81)
        cost = [np.sum(np.min(np.abs(proj[:, None] - (offs[None, :] + sh)), axis=1) ** 2) for sh in shifts]
        center = xy.mean(0) - shifts[int(np.argmin(cost))] * axis
        perp = np.array([-axis[1], axis[0]])
        center = center + perp * np.mean((xy - center) @ perp)
    stations = len(groups) if None not in groups else 0
    return {"center": center.tolist(), "yaw": float(yaw), "learned": len(xy) >= 3,
            "direction": "fitted" if len(centres) >= 2 and yaw != DEFAULT_RACK["yaw"] else "default (+y, from the camera view)",
            "releases": len(xy), "named_stations": stations}


def _rack_releases(releases: list, desk: float) -> list:
    """Keep insertions: above the table (pieces go onto pegs) and in a tight cluster per shape."""
    up = [(np.asarray(p, float), k) for p, k in releases if p[2] > desk + 0.03]
    keep = []
    for k in {k for _, k in up}:
        pts = np.array([p for p, kk in up if kk == k])
        med = np.median(pts[:, :2], axis=0)
        near = np.linalg.norm(pts[:, :2] - med, axis=1) < 0.03
        if k is None:  # unnamed: keep points with a few neighbours (a station), drop strays
            near = np.array([np.sum(np.linalg.norm(pts[:, :2] - q[:2], axis=1) < 0.03) >= 3 for q in pts])
        keep += [(p, k) for p, ok in zip(pts, near) if ok]
    return keep


def load_scene() -> dict:
    try:
        return json.loads(SCENE_FILE.read_text())
    except (OSError, ValueError):
        return {}
