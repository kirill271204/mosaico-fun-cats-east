"""Run a LeRobot command and stream the arm to the digital twin (sim/twin.py live) while it runs.

    python sim/tap.py lerobot-teleoperate <args...>
    python sim/tap.py lerobot-rollout <args...>

Wraps the SO-101 follower's get_observation / send_action, and the policy's action-chunk prediction (ACT and
SmolVLA), and sends each over UDP to 127.0.0.1:$TWIN_PORT (default 9876) as small JSON packets:
    {"state": [6]}   {"action": [6]}   {"chunk": [[6], ...]}  (joint vectors in LeRobot units)
    {"state": ..., "task": "..."} once a second: the task sentence (--task / --dataset.single_task), for the objects
Fire and forget: if no twin is listening nothing happens, and an error here never reaches the robot loop.
"""

from __future__ import annotations

import functools
import json
import os
import socket
import sys
from importlib.metadata import entry_points
from pathlib import Path

JOINT_KEYS = [f"{j}.pos" for j in ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper")]
ADDR = ("127.0.0.1", int(os.environ.get("TWIN_PORT", "9876")))
_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
_sock.setblocking(False)


def _send(msg: dict) -> None:
    try:
        _sock.sendto(json.dumps(msg).encode(), ADDR)
    except OSError:
        pass


def _vec(d) -> list[float] | None:
    try:
        return [float(d[k]) for k in JOINT_KEYS]
    except (KeyError, TypeError, ValueError):
        return None


def _task() -> str:
    """The task sentence of the run (rollout --task, record --dataset.single_task), or TWIN_TASK for teleop."""
    if os.environ.get("TWIN_TASK"):
        return os.environ["TWIN_TASK"]
    for a in sys.argv:
        for flag in ("--task=", "--dataset.single_task="):
            if a.startswith(flag):
                return a[len(flag):].strip("'\"")
    return ""


def _patch_follower() -> None:
    from lerobot.robots.so_follower.so_follower import SOFollower

    get_obs, send_act = SOFollower.get_observation, SOFollower.send_action
    task, count = _task(), [0]

    @functools.wraps(get_obs)
    def get_observation(self, *a, **k):
        obs = get_obs(self, *a, **k)
        v = _vec(obs)
        if v:
            count[0] += 1
            _send({"state": v, "task": task} if count[0] % 30 == 1 else {"state": v})  # task repeated for late twins
        return obs

    @functools.wraps(send_act)
    def send_action(self, action, *a, **k):
        sent = send_act(self, action, *a, **k)
        v = _vec(sent)
        if v:
            _send({"action": v})
        return sent

    SOFollower.get_observation, SOFollower.send_action = get_observation, send_action


def _action_unnormalizer():
    """mean/std of the action, from the checkpoint given as --policy.path (ACT and SmolVLA use MEAN_STD)."""
    path = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--policy.path=")), None)
    if not path:
        return None
    files = sorted(Path(path).glob("policy_postprocessor_step_*_unnormalizer_processor.safetensors"))
    if not files:
        return None
    from safetensors.numpy import load_file

    st = load_file(str(files[0]))
    if "action.mean" not in st:
        return None
    return st["action.mean"], st["action.std"]


def _patch_policies() -> None:
    norm = _action_unnormalizer()
    if norm is None:
        return
    mean, std = norm

    def publish(chunk) -> None:
        try:
            c = chunk.detach().float().cpu().numpy()
            c = c[0] if c.ndim == 3 else c
            _send({"chunk": (c * std + mean)[::2].round(2).tolist()})  # every 2nd step keeps the packet small
        except Exception:
            pass

    def wrap(cls, name: str) -> None:
        orig = getattr(cls, name)

        @functools.wraps(orig)
        def wrapper(self, *a, **k):
            out = orig(self, *a, **k)
            publish(out)
            return out

        setattr(cls, name, wrapper)

    try:
        from lerobot.policies.act.modeling_act import ACTPolicy

        wrap(ACTPolicy, "predict_action_chunk")
    except Exception:
        pass
    try:
        from lerobot.policies.smolvla.modeling_smolvla import SmolVLAPolicy

        wrap(SmolVLAPolicy, "_get_action_chunk")  # both select_action and predict_action_chunk go through it
    except Exception:
        pass


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd = sys.argv[1]
    ep = next((e for e in entry_points(group="console_scripts") if e.name == cmd), None)
    if ep is None:
        sys.exit(f"unknown LeRobot command {cmd}")
    sys.argv = [cmd, *sys.argv[2:]]
    _patch_follower()
    _patch_policies()
    print(f"[tap] streaming {cmd} to the twin on udp {ADDR[0]}:{ADDR[1]}", flush=True)
    sys.exit(ep.load()())


if __name__ == "__main__":
    main()
