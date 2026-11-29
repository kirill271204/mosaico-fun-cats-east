"""Talk to the warm rollout worker: one connected robot, many policies.

The worker (warm.py) holds the motor bus and the cameras open for a whole session
and only swaps the policy between skills, which takes roughly ten seconds of
startup per skill down to about one. This is the half that lives in the
orchestrator: it starts the worker, sends it a job per skill, relays its output,
and reads the single result line back.

It exists behind `ROLLOUT_WARM=1` and the executor falls back to a fresh
`lerobot-rollout` whenever it is not available, because one process holding the
serial port for a whole session is a different risk profile from one process per
skill: if it dies mid-segment, the bus is reclaimed by the next start rather than
by its own teardown. So every failure here is reported, the worker is dropped, and
the next skill goes the old way.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
from collections import deque
from pathlib import Path

from .config import LAPTOP_DIR, Skill, setting
from .settle import SettleConfig

# The worker's two output markers. Defined here, on the side that has no heavy
# imports, because warm.py pulls in lerobot and torch and the CLI imports this
# module for every single command.
RESULT = "__WARM__"       # one JSON result line per job
READY = "__WARM_READY__"  # printed once, when the worker is listening


def enabled() -> bool:
    return setting("ROLLOUT_WARM", "").strip().lower() in ("1", "true", "yes", "on")


def _policy_type(skill: Skill) -> str:
    """The policy's registry key, which draccus needs to decode the config.

    `{"policy": {"path": ...}}` is rejected: the choice registry wants
    `{"type": "act", "pretrained_path": ...}`, and the type is in the checkpoint.
    """
    cfg = skill.policy_path / "config.json"
    return str(json.loads(cfg.read_text()).get("type") or "act")


def bootstrap_config(skill: Skill, cameras: str, duration: float) -> dict:
    """The RolloutConfig the worker starts with.

    It must carry a policy, because RolloutConfig.__post_init__ refuses to build
    without one, so the worker is bootstrapped with whichever skill runs first and
    swaps from there.
    """
    raw: dict = {
        "robot": {
            "type": "so101_follower",
            "port": setting("FOLLOWER_PORT", "/dev/ttyACM0"),
            "id": setting("FOLLOWER_ID", "follower"),
            "max_relative_target": int(setting("MAX_RELATIVE_TARGET", "10")),
            "cameras": json.loads(cameras) if cameras.strip().startswith("{") else {},
        },
        "strategy": {"type": "base"},
        "inference": {"type": "sync"},
        "policy": {"type": _policy_type(skill),
                   "pretrained_path": str(skill.policy_path)},
        "fps": float(setting("ROLLOUT_FPS", "30")),
        "duration": float(duration),
        "task": skill.task,
    }
    if device := setting("ROLLOUT_DEVICE"):
        raw["device"] = device
    return raw


class Worker:
    """A running warm worker. One per session; replaced if it ever fails."""

    def __init__(self, config: dict) -> None:
        self.proc: subprocess.Popen | None = None
        self.tail: deque[str] = deque(maxlen=80)
        self._lock = threading.Lock()
        self._result: dict | None = None
        self._result_ready = threading.Event()
        self._marks: dict[str, float] = {}
        self._start(config)

    # ------------------------------------------------------------------ startup
    def _start(self, config: dict) -> None:
        cmd = [*setting("WARM_CMD", "uv run python -m orchestrator.warm").split(),
               json.dumps(config)]
        print(f"[warm] starting the session worker", flush=True)
        self.proc = subprocess.Popen(
            cmd, cwd=LAPTOP_DIR, env={**os.environ, "HF_HUB_OFFLINE": "1"},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, bufsize=1,
            start_new_session=True,
        )
        threading.Thread(target=self._relay, daemon=True, name="warm-relay").start()

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _relay(self) -> None:
        """Print the worker's output, pick the result line out of it."""
        if self.proc is None or self.proc.stdout is None:
            return
        for line in self.proc.stdout:
            line = line.rstrip()
            if not line:
                continue
            if line.startswith(RESULT):
                try:
                    self._result = json.loads(line[len(RESULT):].strip())
                except json.JSONDecodeError:
                    self._result = {"stopped_by": "error",
                                    "detail": f"unparseable result: {line[:200]}"}
                self._result_ready.set()
                continue
            if line == READY:
                print("[warm] worker ready", flush=True)
                continue
            print(f"[rollout] {line}", flush=True)
            self.tail.append(line)
        # stdout closed: the worker is gone. Unblock anyone waiting on a result.
        if not self._result_ready.is_set():
            self._result = {"stopped_by": "error",
                            "detail": "the warm worker exited before answering"}
            self._result_ready.set()

    # ---------------------------------------------------------------------- job
    def _send(self, message: dict) -> bool:
        with self._lock:
            if not self.alive or self.proc is None or self.proc.stdin is None:
                return False
            try:
                self.proc.stdin.write(json.dumps(message) + "\n")
                self.proc.stdin.flush()
                return True
            except (BrokenPipeError, ValueError, OSError):
                return False

    def run(self, skill: Skill, duration: float, settle: SettleConfig | None,
            gate_s: float, budget: float) -> dict:
        """Send one job and wait for its result. Never raises."""
        self._result = None
        self._result_ready.clear()
        self.tail.clear()
        job = {"policy": str(skill.policy_path), "task": skill.task,
               "duration": float(duration), "gate_s": float(gate_s)}
        if settle is not None:
            job["settle"] = {"pose": settle.pose,
                             "tolerance_deg": settle.tolerance_deg,
                             "hold_s": settle.hold_s,
                             "empty_below": settle.empty_below}
        if not self._send(job):
            return {"stopped_by": "error", "detail": "could not reach the warm worker"}
        if not self._result_ready.wait(timeout=budget):
            # The worker is wedged rather than slow: it has its own duration and
            # should always have answered by now.
            self.close()
            return {"stopped_by": "timeout",
                    "detail": "the warm worker did not answer within the budget"}
        return self._result or {"stopped_by": "error", "detail": "no result"}

    def advance(self) -> bool:
        return self._send({"cmd": "advance"})

    def abort(self) -> bool:
        return self._send({"cmd": "abort"})

    # -------------------------------------------------------------------- close
    def close(self) -> None:
        """Ask the worker to release the hardware, then make sure it is gone."""
        if self.proc is None:
            return
        self._send({"cmd": "quit"})
        try:
            self.proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGKILL):
                if self.proc.poll() is not None:
                    break
                try:
                    os.killpg(os.getpgid(self.proc.pid), sig)
                    self.proc.wait(timeout=5)
                except (ProcessLookupError, PermissionError, subprocess.TimeoutExpired):
                    continue
        print("[warm] worker stopped, hardware released", flush=True)
        self.proc = None
