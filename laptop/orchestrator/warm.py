"""A rollout process that stays connected to the arm and swaps policies.

Every `lerobot-rollout` connects the motor bus, opens two cameras, loads torch and
loads the policy, then disconnects all of it again. On this laptop that is most of
the time a skill takes, and a tower pays it three times. This worker pays it once:
the hardware is connected when it starts and stays connected until it is told to
stop, and each job only swaps the policy.

    uv run python -m orchestrator.warm        # reads jobs on stdin, one JSON per line

What makes it possible, from reading lerobot:

  * `RolloutContext` holds `hardware` and `policy` as separate dataclasses, so
    replacing `ctx.policy` leaves the connection alone.
  * `strategy.setup(ctx)` only binds and starts the inference engine -- the hardware
    was connected earlier, by `build_rollout_context`. So it can be called again
    after a policy swap.
  * `strategy.teardown(ctx)` is the thing that DISCONNECTS, so it runs once, at exit.
  * the base strategy declares `supports_interactive`, which is lerobot's own word
    for "run() may be called in restartable segments".

Protocol, one JSON object per line on stdin:

    {"policy": "<dir>", "task": "...", "duration": 21.0, "gate_s": 7.3,
     "settle": {...}}            run one skill
    {"cmd": "advance"}           end the running skill as finished
    {"cmd": "abort"}             end the running skill as aborted
    {"cmd": "quit"}              teardown and exit

and one result line per job on stdout, prefixed so the caller can find it among the
rollout's own logging:

    __WARM__ {"stopped_by": "finished", "startup_s": 0.0, "moving_s": 13.7, ...}

Control lines are read by a separate thread, so `advance` arrives while a segment is
running rather than after it.

INCOMPLETE -- NOTHING USES THIS YET. The worker itself is written and imports
cleanly, but two pieces are missing, so `ROLLOUT_WARM` is not wired to anything and
the executor still always spawns a fresh `lerobot-rollout`. Nothing here can affect
a demo until that changes.

What is left, with the findings that cost the time:

 1. **Bootstrapping the config.** `RolloutConfig.__post_init__` raises
    "--policy.path is required for rollout", so the worker cannot start policy-less;
    it has to be bootstrapped with the FIRST skill's policy and swap from there
    (`ensure()` already handles that shape). But draccus will not decode
    `{"policy": {"path": "..."}}` -- it wants the choice key:
    `{"policy": {"type": "act", "pretrained_path": "<dir>"}}`. Read the type out of
    the checkpoint's `config.json` and pass both. `__post_init__` also resolves the
    device by dereferencing `self.policy.device`, which is why `device` is filled in
    from `auto_select_torch_device()` before decoding.
 2. **The executor backend.** Factor the "launch, relay, wait" middle of
    `SkillRunner.run()` into two implementations: the current subprocess one and a
    warm one that writes a job line, relays output until the `__WARM__` result, and
    sends `{"cmd": "advance"}` / `{"cmd": "abort"}` for advance()/abort(). Everything
    around it -- homing, the journal, grading, the spoken line -- is unchanged. Fall
    back to a fresh subprocess if the worker has died, and recycle the worker on any
    `stopped_by: error`, because a session that has lost the bus cannot be trusted.

Expected payoff, from the measurements in executor.py: about 10 s of startup per
step down to roughly 1 s, so ~27 s off a three-step tower.

THE HAZARD, stated plainly: one process now holds the serial port for the whole
session, so a crash mid-segment leaves the bus to be reclaimed by the next start
rather than by this process's own teardown. That is why the subprocess path is still
the default and this is behind ROLLOUT_WARM=1 -- see executor.py.
"""

import json
import sys
import threading
import time
import traceback
from pathlib import Path
from queue import Queue

import draccus

from lerobot.configs.policies import PreTrainedConfig
from lerobot.inference import create_inference_engine
from lerobot.policies import make_pre_post_processors
from lerobot.processor import bind_relative_anchor
from lerobot.rollout import LinkedEvent, RolloutConfig, build_rollout_context, create_strategy
from lerobot.rollout.context import PolicyContext, _load_pretrained_policy
from lerobot.utils import init_logging, register_third_party_plugins
from lerobot.utils.device_utils import auto_select_torch_device
from lerobot.utils.process import ProcessSignalHandler

# Importing lerobot's own entry point registers every robot, teleoperator and camera
# type with the argument parser and the config system.
from lerobot.scripts import lerobot_rollout as _lerobot_rollout  # noqa: F401

from .settle import SETTLED, SettleConfig, Settler

RESULT = "__WARM__"
READY = "__WARM_READY__"
SAMPLE_INTERVAL_S = 1 / 30


def emit(line: str) -> None:
    print(line, flush=True)


def log(msg: str) -> None:
    emit(f"[warm] {msg}")


class Session:
    """One connected robot, many policies."""

    def __init__(self, cfg: RolloutConfig) -> None:
        self.cfg = cfg
        handler = ProcessSignalHandler(use_threads=True, display_pid=False)
        # The segment stop is the local flag; the process stop is its parent, so
        # ending a skill never looks like a shutdown and Ctrl-C still works.
        self.process_stop = handler.shutdown_event
        self.segment_stop = LinkedEvent(self.process_stop)
        self.ctx = None
        self.strategy = None
        self.policy_path: str | None = None
        self.advance = threading.Event()
        self.abort = threading.Event()

    # ---------------------------------------------------------------- lifecycle
    def ensure(self, policy_path: str, task: str) -> float:
        """Connect on the first job; afterwards only swap the policy. Returns seconds."""
        t0 = time.monotonic()
        if self.ctx is None:
            self.cfg.policy = PreTrainedConfig.from_pretrained(policy_path)
            self.cfg.policy.pretrained_path = policy_path
            self.cfg.task = task
            log(f"connecting the robot and loading {Path(policy_path).parent.parent.parent.name}")
            self.ctx = build_rollout_context(self.cfg, self.segment_stop)
            self.strategy = create_strategy(self.cfg.strategy)
            self.strategy.setup(self.ctx)
            self.policy_path = policy_path
            log(f"connected; hardware stays up until I am told to quit "
                f"({time.monotonic() - t0:.1f}s)")
            return time.monotonic() - t0

        if policy_path != self.policy_path:
            self.swap(policy_path, task)
            return time.monotonic() - t0

        # Same policy as last time: nothing to load at all.
        self.ctx.policy.inference.set_task(task)
        log("same policy as the last job, nothing to load")
        return time.monotonic() - t0

    def swap(self, policy_path: str, task: str) -> None:
        """Replace ctx.policy, keeping the robot connected."""
        old = self.ctx.policy.inference
        try:
            old.stop()
        except Exception:
            log(f"the previous engine did not stop cleanly: {traceback.format_exc(limit=1)}")

        cfg = self.cfg
        policy_config = PreTrainedConfig.from_pretrained(policy_path)
        policy_config.pretrained_path = policy_path
        policy_config.device = cfg.device
        if hasattr(policy_config, "compile_model"):
            policy_config.compile_model = False

        # The features were derived from the robot AND the first policy's action
        # order. Reusing them for a policy with a different action order would feed
        # it joints in the wrong places, silently, so refuse instead.
        names = getattr(policy_config, "action_feature_names", None)
        if names and list(names) != list(self.ctx.data.ordered_action_keys):
            raise RuntimeError(
                f"{Path(policy_path).name} expects actions in a different order than "
                f"the policy this session started with "
                f"({list(names)} vs {list(self.ctx.data.ordered_action_keys)}). "
                f"Restart the worker for this policy.")

        policy = _load_pretrained_policy(policy_config).to(cfg.device)
        policy.eval()
        pre, post = make_pre_post_processors(
            policy_cfg=policy_config,
            pretrained_path=policy_path,
            preprocessor_overrides={
                "device_processor": {"device": cfg.device},
                "rename_observations_processor": {"rename_map": cfg.rename_map},
            },
        )
        # Keeps relative-action anchors fixed while a queued chunk drains, the same
        # way build_rollout_context does for the policy it loads itself.
        bind_relative_anchor(policy, pre)
        engine = create_inference_engine(
            cfg.inference, policy=policy, preprocessor=pre, postprocessor=post,
            robot_wrapper=self.ctx.hardware.robot_wrapper,
            dataset_features=self.ctx.data.dataset_features,
            ordered_action_keys=self.ctx.data.ordered_action_keys,
            task=task, fps=cfg.fps, device=cfg.device, use_torch_compile=False,
            compile_warmup_inferences=cfg.compile_warmup_inferences,
            shutdown_event=self.segment_stop,
        )
        self.ctx.policy = PolicyContext(policy=policy, preprocessor=pre,
                                        postprocessor=post, inference=engine)
        # Rebinds the strategy to the new engine and starts it. Hardware untouched.
        self.strategy.setup(self.ctx)
        self.policy_path = policy_path

    # ------------------------------------------------------------------- a job
    def run_job(self, job: dict) -> dict:
        policy_path = job["policy"]
        task = str(job.get("task") or "")
        duration = float(job.get("duration") or 0.0)

        self.advance.clear()
        self.abort.clear()
        self.segment_stop.clear()

        t0 = time.monotonic()
        load_s = self.ensure(policy_path, task)
        self.cfg.duration = duration
        self.ctx.runtime.cfg.duration = duration
        self.ctx.policy.inference.set_task(task)

        watchdog = self._arm_settle(job)
        emit("INFO Rollout setup complete, starting rollout...")
        moving_t0 = time.monotonic()
        stopped_by, detail = "finished", ""
        try:
            self.strategy.reset_control_state()
            self.strategy.run(self.ctx)
        except Exception:
            stopped_by, detail = "error", traceback.format_exc(limit=6)
        finally:
            moving_s = time.monotonic() - moving_t0
            if watchdog is not None:
                watchdog.cancel()
            try:
                self.ctx.policy.inference.pause()
                self.strategy.hold_control_state(self.ctx.hardware)
            except Exception:
                detail = detail or traceback.format_exc(limit=3)

        if self.abort.is_set():
            stopped_by = "aborted"
        elif self.advance.is_set():
            stopped_by = "confirmed"
        elif watchdog is not None and watchdog.fired_at is not None:
            stopped_by = "settled"
        elif self.ctx.policy.inference.failed:
            stopped_by = "error"
            detail = str(self.ctx.policy.inference.failure_traceback)[:2000]

        return {"stopped_by": stopped_by, "startup_s": round(load_s, 1),
                "moving_s": round(moving_s, 1),
                "total_s": round(time.monotonic() - t0, 1),
                "detail": detail[:2000]}

    def _arm_settle(self, job: dict):
        raw = job.get("settle")
        if not raw:
            return None
        cfg = SettleConfig(enabled=True, pose={str(k): float(v) for k, v in raw["pose"].items()},
                           tolerance_deg=float(raw.get("tolerance_deg", 4.0)),
                           hold_s=float(raw.get("hold_s", 1.0)),
                           empty_below=(float(raw["empty_below"])
                                        if raw.get("empty_below") is not None else None))
        settler = Settler(cfg, gate_s=float(job.get("gate_s") or 0.0))
        wd = _Watchdog(self.ctx, settler, self.segment_stop)
        wd.start()
        return wd

    def close(self) -> None:
        if self.strategy is not None and self.ctx is not None:
            try:
                self.strategy.teardown(self.ctx)   # this is what disconnects
                log("hardware released")
            except Exception:
                log(f"teardown failed: {traceback.format_exc(limit=2)}")


class _Watchdog(threading.Thread):
    """Same settle check as runner.py, reading the live control loop's observations."""

    def __init__(self, ctx, settler: Settler, stop_event: threading.Event) -> None:
        super().__init__(daemon=True, name="settle-watchdog")
        self._ctx, self._settler, self._stop_event = ctx, settler, stop_event
        self._cancel = threading.Event()
        self.fired_at = None

    def run(self) -> None:
        wrapper = self._ctx.hardware.robot_wrapper
        started = None
        while not self._cancel.is_set() and not self._stop_event.is_set():
            positions = getattr(wrapper, "_observed_positions", None)
            if not positions:
                self._cancel.wait(SAMPLE_INTERVAL_S)
                continue
            now = time.monotonic()
            started = now if started is None else started
            if self._settler.feed(dict(positions), now - started):
                self.fired_at = now - started
                emit(f"INFO {SETTLED} after {self.fired_at:.1f}s: {self._settler.reason}")
                self._stop_event.set()
                return
            self._cancel.wait(SAMPLE_INTERVAL_S)

    def cancel(self) -> None:
        self._cancel.set()


def _reader(jobs: Queue, session: Session) -> None:
    """All of stdin, on its own thread, so a control line lands mid-segment."""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            log(f"ignoring unparseable line: {line[:80]}")
            continue
        cmd = msg.get("cmd")
        if cmd == "advance":
            session.advance.set()
            session.segment_stop.set()
        elif cmd == "abort":
            session.abort.set()
            session.segment_stop.set()
        elif cmd == "quit":
            jobs.put(None)
            return
        else:
            jobs.put(msg)
    jobs.put(None)          # stdin closed: the parent is gone


def main() -> int:
    register_third_party_plugins()
    init_logging()
    if len(sys.argv) < 2:
        print("usage: python -m orchestrator.warm '<RolloutConfig json>'", file=sys.stderr)
        return 2
    raw = json.loads(sys.argv[1])
    # RolloutConfig.__post_init__ resolves the device by reading `self.policy.device`,
    # and this worker starts with no policy at all -- it loads the first one when the
    # first job arrives. So the device has to be decided here, the same way lerobot
    # would decide it, or __post_init__ dereferences None.
    if not raw.get("device"):
        raw["device"] = auto_select_torch_device().type
    # draccus decodes the same dataclass tree the CLI builds, so the worker takes
    # exactly the configuration `lerobot-rollout` would have been given.
    cfg = draccus.decode(RolloutConfig, raw)
    log(f"device {cfg.device}")
    session = Session(cfg)
    jobs: Queue = Queue()
    threading.Thread(target=_reader, args=(jobs, session), daemon=True,
                     name="warm-stdin").start()
    emit(READY)
    try:
        while True:
            job = jobs.get()
            if job is None:
                return 0
            try:
                result = session.run_job(job)
            except Exception:
                result = {"stopped_by": "error", "startup_s": None, "moving_s": 0.0,
                          "detail": traceback.format_exc(limit=8)[:2000]}
            emit(f"{RESULT} {json.dumps(result)}")
            if result["stopped_by"] == "error":
                # A broken session must not pretend to be usable: the caller sees the
                # error, falls back to a fresh subprocess, and this worker exits.
                return 1
    finally:
        session.close()


if __name__ == "__main__":
    sys.exit(main())
