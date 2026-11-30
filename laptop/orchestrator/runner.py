"""`lerobot-rollout`, plus a watchdog that stops the policy once it has finished.

This takes the same command line as `lerobot-rollout` and does the same thing. The
one addition is a thread that watches the arm and ends the control loop early when
the skill is done -- see settle.py for what "done" means and how it was measured.

Why a wrapper rather than a flag on the orchestrator's side: nothing outside the
rollout process can see the arm. `lerobot-rollout` owns the serial port for its
whole life, and its health log reports cadence, latency and memory but no joint
positions, so an external watchdog has nothing to watch. Inside the process the
positions are already there: the control loop calls `robot.get_observation()` every
tick, and `ThreadSafeRobot` keeps the result. Reading that costs no extra traffic on
the motor bus and cannot disturb the loop's cadence.

Ending the loop sets the same shutdown event that Ctrl-C does, so the policy stops
through lerobot's own path: motors parked, bus and cameras released, teardown run.
That is the difference between this and killing the process from outside, which
leaves the arm wherever it happened to be mid-motion.

Everything here mirrors `lerobot.scripts.lerobot_rollout.rollout`; keep them in step
if LeRobot changes. With no settle pose configured it is that function exactly, so
the fallback is always `ROLLOUT_CMD="uv run lerobot-rollout"`.
"""
# NO `from __future__ import annotations` here: @parser.wrap() reads the annotation
# on rollout(cfg: RolloutConfig) as a real class, and PEP 563 would hand it the
# string "RolloutConfig" instead -- which fails as "must be called with a dataclass
# type or instance". lerobot's own entry point omits it for the same reason.

import logging
import os
import threading
import time
from typing import Callable, cast

from lerobot.configs import parser
from lerobot.rollout import RolloutConfig, build_rollout_context, create_strategy

# Importing lerobot's own entry point is what registers every robot, teleoperator and
# camera type with the argument parser -- it does so as an import side effect, and
# without it `--robot.type=so101_follower` is rejected with "choose from 'sim'".
# Importing the module rather than copying its import list keeps the two in step.
from lerobot.scripts import lerobot_rollout as _lerobot_rollout  # noqa: F401
from lerobot.utils import init_logging, register_third_party_plugins
from lerobot.utils.process import ProcessSignalHandler
from lerobot.utils.visualization_utils import init_visualization, shutdown_visualization

from .settle import SETTLED, SettleConfig, Settler

logger = logging.getLogger(__name__)

# The executor watches for this line to time the startup overhead, and lerobot's own
# entry point prints it too. Keep the wording.
SETUP_DONE = "Rollout setup complete, starting rollout..."
# SETTLED, imported from settle.py, is the other line the executor watches for: it
# records that a skill ended by finishing rather than by running out of time.

_SAMPLE_INTERVAL_S = 1 / 30


class _Watchdog(threading.Thread):
    """Poll the live control loop's last observation; end the segment when settled."""

    def __init__(self, ctx, settler: Settler, shutdown: threading.Event) -> None:
        super().__init__(daemon=True, name="settle-watchdog")
        self._ctx = ctx
        self._settler = settler
        self._shutdown = shutdown
        self._stop = threading.Event()
        self.fired_at: float | None = None

    def run(self) -> None:
        wrapper = self._ctx.hardware.robot_wrapper
        started: float | None = None
        while not self._stop.is_set() and not self._shutdown.is_set():
            # Replaced wholesale under the wrapper's lock on every observation, so
            # reading the attribute gets one consistent sample without taking the
            # lock -- and without asking the motor bus for anything.
            positions = getattr(wrapper, "_observed_positions", None)
            if not positions:
                # The loop has not read the robot yet; the clock starts when it does,
                # so startup does not eat into the gate.
                self._stop.wait(_SAMPLE_INTERVAL_S)
                continue
            now = time.monotonic()
            started = now if started is None else started
            if self._settler.feed(dict(positions), now - started):
                self.fired_at = now - started
                logger.info("%s after %.1fs: %s", SETTLED, self.fired_at,
                            self._settler.reason)
                self._shutdown.set()
                return
            self._stop.wait(_SAMPLE_INTERVAL_S)

    def cancel(self) -> None:
        self._stop.set()


@parser.wrap()
def rollout(cfg: RolloutConfig) -> None:
    init_logging(console_level=cfg.inference.log_level)

    if cfg.display_data:
        init_visualization(cfg.display_mode, session_name="rollout",
                           ip=cfg.display_ip, port=cfg.display_port)

    signal_handler = ProcessSignalHandler(use_threads=True, display_pid=False)
    shutdown_event = signal_handler.shutdown_event
    if not isinstance(shutdown_event, threading.Event):
        raise RuntimeError("ProcessSignalHandler(use_threads=True) must hand out a threading.Event")

    settle = SettleConfig.from_env()
    gate_s = float(os.environ.get("SETTLE_GATE_S", 0.0))
    if settle.enabled:
        logger.info("Settle check: %s within %.0f deg, held %.1fs, not before %.1fs%s",
                    ", ".join(f"{j}={v:g}" for j, v in settle.pose.items()),
                    settle.tolerance_deg, settle.hold_s, gate_s,
                    "" if settle.empty_below is None
                    else f", gripper below {settle.empty_below:g}")
    else:
        logger.info("Settle check off: running for the full duration")

    logger.info("Building rollout context...")
    ctx = build_rollout_context(cfg, shutdown_event)
    strategy = create_strategy(cfg.strategy)
    logger.info("Rollout strategy: %s", cfg.strategy.type)
    logger.info("Robot: %s | FPS: %.0f | Duration: %s",
                cfg.robot.type if cfg.robot else "?", cfg.fps,
                f"{cfg.duration}s" if cfg.duration > 0 else "infinite")

    watchdog: _Watchdog | None = None
    try:
        strategy.setup(ctx)
        if settle.enabled:
            settler = Settler(settle, gate_s=gate_s)
            watchdog = _Watchdog(ctx, settler, shutdown_event)
            watchdog.start()
            logger.info("Settle check armed")
        logger.info(SETUP_DONE)
        strategy.run(ctx)
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
    finally:
        if watchdog is not None:
            watchdog.cancel()
        strategy.teardown(ctx)
        if cfg.display_data:
            shutdown_visualization(cfg.display_mode)

    failure = ctx.policy.inference
    if failure.failed:
        logger.error("Rollout ended by a terminal fault: %s", failure.failure_traceback)
        raise SystemExit(1)
    logger.info("Rollout finished")


def main() -> None:
    register_third_party_plugins()
    cast(Callable[[], None], rollout)()


if __name__ == "__main__":
    main()
