"""Run exactly one sub-skill on the follower arm, bounded in time.

The command is built to match the `just rollout` recipe, which is the one path in
this repo known to work on the arm, so there is a single place to fix if LeRobot's
flags change. Each run is a fresh `lerobot-rollout` process: that costs a few
seconds of model load and camera open, but it means a wedged skill can be killed
and retried without taking the rest of the system down.

`--duration` bounds the control loop, so the rollout ends and tears itself down
instead of being killed mid-motion; the wall-clock stop in _stop() is only the
backstop now. Its output is relayed line by line rather than captured, because a
silent 30 seconds looks exactly like a wedged process.

A skill can also end BEFORE its duration, when the arm settles back at its rest
posture with the gripper empty -- see settle.py for what that means and runner.py for
the watchdog. The decision has to be made inside the rollout process: lerobot-rollout
owns the serial port for its whole life, so nothing out here can see the arm.

Each run is relayed with two timestamps taken from the rollout's own log: when the
control loop starts, and when it settles. Those land in the journal as `startup_s`
and `settled`, which is what makes the startup cost a number rather than a feeling.

Measured on this laptop, the startup a warm process could remove:
    uv run + python + torch + lerobot imports   2.8 s   (only a persistent process)
    policy weights -> mps                       1.0 s
    motor bus + two cameras                     see startup_s in the journal
`lerobot-rollout --interactive` keeps one policy and the hardware warm between
/start commands, which helps a repeated skill but not a tower: its three steps are
three different policies, and one process holds one.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass

from . import grasp, homing, journal, warmclient
from .config import LAPTOP_DIR, Registry, Skill, load_registry, rehearsal, setting
from .settle import SETTLED, SettleConfig


@dataclass
class Result:
    run_id: str
    skill: str
    object: str | None
    duration_s: float
    stopped_by: str          # finished | confirmed | timeout | aborted | error | not_homed
    returncode: int | None
    spoken: str
    detail: str = ""
    graded_by: str | None = None       # set when the gripper settled it
    gripper_pos: float | None = None

    @property
    def ok(self) -> bool:
        """The process ran to its time budget without crashing. NOT task success:
        only a human (or the judge) can say whether the toy ended up in the box."""
        return self.stopped_by in ("finished", "confirmed", "timeout")


def resolve_cameras() -> str:
    """The --robot.cameras value, looked up by name like scripts/resolve-cameras.sh."""
    if cams := setting("CAMERAS"):
        return cams
    script = LAPTOP_DIR / "scripts" / "resolve-cameras.sh"
    env = {**os.environ, "WRIST_CAM_NAME": setting("WRIST_CAM_NAME", "Innomaker"),
           "FRONT_CAM_NAME": setting("FRONT_CAM_NAME", "C270")}
    proc = subprocess.run([str(script)], capture_output=True, text=True, env=env, cwd=LAPTOP_DIR)
    if proc.returncode != 0:
        raise RuntimeError(f"camera lookup failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


def rename_map(skill: Skill) -> str:
    """The checkpoint's camera rename map, as `just rollout` reads it back.

    lerobot-rollout does not read the rename map saved at training time, so it has to
    be passed on the command line or the policy is fed camera keys it never saw. Our
    ACT runs have an empty map (they trained on `front`/`wrist` directly), but a
    SmolVLA fine-tune does not: smolvla_base names its cameras camera1/2/3, so its
    checkpoint carries a real map. Returning "" here means "pass no flag".
    """
    cfg = skill.policy_path / "train_config.json"
    if not cfg.is_file():
        return ""
    try:
        mapping = json.loads(cfg.read_text()).get("rename_map") or {}
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[executor] could not read {cfg}: {exc!r}", flush=True)
        return ""
    return json.dumps(mapping) if mapping else ""


# lerobot logs this the moment setup is done and the control loop is about to run,
# in both the plain and the interactive wording. Everything before it is overhead.
_LOOP_STARTS = "Rollout setup complete"


def _relay(proc: subprocess.Popen, sink: deque[str], marks: dict[str, float]) -> None:
    """Print the child's output as it arrives, keeping the tail for the journal.

    Also timestamps the line where the control loop starts. Until that line the arm
    has not moved: the difference between it and launch is the startup cost, and
    knowing it is the difference between "the demo drags" as a feeling and as a
    number you can act on.
    """
    if proc.stdout is None:
        return
    for line in proc.stdout:
        line = line.rstrip()
        if line:
            print(f"[rollout] {line}", flush=True)
            sink.append(line)
            if _LOOP_STARTS in line and "moving" not in marks:
                marks["moving"] = time.monotonic()
            elif SETTLED in line and "settled" not in marks:
                marks["settled"] = time.monotonic()


def build_command(skill: Skill, cameras: str, duration: float,
                  settle: SettleConfig | None = None) -> list[str]:
    if rehearsal():
        # Paced off the skill's MEASURED time, not `duration` -- which is 0 under
        # manual_stop, and a rehearsal of instant no-ops teaches nobody anything.
        return ["python3", "-c", f"import time; time.sleep({min(skill.timeout_s, 8.0)})"]
    # orchestrator.runner takes the same command line as lerobot-rollout and adds the
    # watchdog that stops the policy once the skill is finished; with no settle pose
    # configured it behaves identically. ROLLOUT_CMD overrides it -- set it to
    # "uv run lerobot-rollout" to take this wrapper out of the path entirely, or to a
    # stub script to test the voice stack with no arm attached.
    default = "uv run python -m orchestrator.runner" if settle else "uv run lerobot-rollout"
    cmd = [
        *setting("ROLLOUT_CMD", default).split(),
        "--strategy.type=base",
        "--robot.type=so101_follower",
        f"--robot.port={setting('FOLLOWER_PORT', '/dev/ttyACM0')}",
        f"--robot.id={setting('FOLLOWER_ID', 'follower')}",
        f"--robot.max_relative_target={setting('MAX_RELATIVE_TARGET', '10')}",
        f"--robot.cameras={cameras}",
        f"--policy.path={skill.policy_path}",
        f"--task={skill.task}",
        # Without this lerobot-rollout runs FOREVER (`duration: float = 0.0` means
        # "24/7 mode"), so the only way a skill ever ended was us killing it, which
        # leaves the arm wherever it happened to be mid-motion. Given a duration it
        # stops itself and runs its own teardown: motors parked, bus and cameras
        # released. The wall-clock kill in _stop() stays as the backstop.
        f"--duration={duration}",
    ]
    if mapping := rename_map(skill):
        cmd.append(f"--rename_map={mapping}")
    # Trained on the cloud GPU, so the checkpoint says device=cuda. LeRobot notices
    # CUDA is absent and auto-selects (mps on Apple silicon), which is what we want;
    # set ROLLOUT_DEVICE to pin it instead of relying on that fallback.
    if device := setting("ROLLOUT_DEVICE"):
        cmd.append(f"--policy.device={device}")
    return cmd


class SkillRunner:
    """One arm, one skill at a time, through one of two backends.

    `_launch_subprocess` is the default: a fresh `lerobot-rollout` per skill, which
    costs its startup every time but cannot leave anything behind. `_launch_warm`
    keeps one process connected to the arm for the whole session and only swaps the
    policy, which is most of that startup saved -- and is behind ROLLOUT_WARM=1
    because one process holding the serial port all session is a different risk.
    """

    """Serialises skill execution: one arm, so one skill at a time."""

    def __init__(self, registry: Registry | None = None) -> None:
        self.registry = registry or load_registry()
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._current: Skill | None = None
        self._abort = threading.Event()
        # "that one is done, move on" -- distinct from _abort, which drops the queue.
        self._advance = threading.Event()
        # The warm session, when ROLLOUT_WARM is on: one connected robot for the whole
        # run instead of one per skill. None means the subprocess path, which is both
        # the default and the fallback.
        self._warm: warmclient.Worker | None = None
        self.last_result: Result | None = None

    @property
    def busy(self) -> bool:
        return self._current is not None

    def state(self) -> dict:
        return {
            "busy": self.busy,
            "current_skill": self._current.key if self._current else None,
            "last_run": journal.last(),
        }

    def abort(self) -> bool:
        """Stop the running skill. Returns False if nothing was running."""
        self._abort.set()
        if self._current is None:
            return False
        if self._warm is not None and self._warm.alive:
            return self._warm.abort()
        if self._proc is None:
            return False
        self._stop(self._proc)
        return True

    def advance(self) -> Skill | None:
        """End the running skill as FINISHED, so the queue carries straight on.

        ACT cannot tell that it is done and keeps emitting actions for the whole
        duration, so a policy that has placed its cube at 14 seconds spends the next
        seven waving around -- and the next step of a tower cannot start until it
        stops. This is the person watching saying "that one is done": same clean
        teardown as a timeout, but the outcome is not an abort and the queue is not
        dropped.

        Returns the skill that was ended, or None if nothing was running.
        """
        cur = self._current
        if cur is None:
            return None
        self._advance.set()
        if self._warm is not None and self._warm.alive:
            return cur if self._warm.advance() else None
        if self._proc is None:
            return None
        self._stop(self._proc)
        return cur

    def shutdown(self) -> None:
        """Release the warm session's hardware. Safe to call when there is none."""
        if self._warm is not None:
            self._warm.close()
            self._warm = None

    def _launch_warm(self, skill: Skill, cameras: str, duration: float,
                     settle: SettleConfig | None, budget: float,
                     marks: dict[str, float]) -> tuple[str, int | None, str] | None:
        """Run the skill in the warm session. None means "fall back to a subprocess"."""
        try:
            if self._warm is None or not self._warm.alive:
                self._warm = warmclient.Worker(
                    warmclient.bootstrap_config(skill, cameras, duration))
            gate = settle.gate * duration if settle is not None else 0.0
            result = self._warm.run(skill, duration, settle, gate, budget)
        except Exception as exc:
            print(f"[warm] unusable ({exc!r}); falling back to a fresh rollout",
                  flush=True)
            self.shutdown()
            return None

        stopped_by = str(result.get("stopped_by") or "error")
        if stopped_by == "error":
            # A session that has failed mid-segment may have lost the bus, so it is
            # dropped rather than reused, and this skill is retried the old way.
            print(f"[warm] job failed, dropping the session: "
                  f"{str(result.get('detail'))[:200]}", flush=True)
            self.shutdown()
            return None

        if (startup := result.get("startup_s")) is not None:
            marks["warm_startup_s"] = float(startup)
        if stopped_by == "settled":
            marks["settled"] = time.monotonic()
            stopped_by = "finished"
        return stopped_by, 0, str(result.get("detail") or "")

    def run(self, skill: Skill, source: str = "voice", order: str = "",
            timeout_s: float | None = None) -> Result:
        if not skill.trained:
            return self._fail(skill, "error",
                              f"I do not have a trained policy for {skill.name} yet.",
                              f"missing {skill.policy_path}")
        if self._lock.locked():
            return self._fail(skill, "error",
                              f"I am still busy with {self._current.name if self._current else 'a skill'}. "
                              "Tell me to stop first.", "runner busy")
        with self._lock:
            try:
                cameras = "" if rehearsal() else resolve_cameras()
            except RuntimeError as exc:
                return self._fail(skill, "error",
                                  "I cannot see: one of my cameras is not connected.", str(exc))

            # Scripted move to a fixed pose, so this skill starts from the state
            # its demos were recorded from instead of wherever the last one stopped.
            if self.registry.homes_before(skill) and not rehearsal():
                home = homing.go_home(self.registry.home)
                print(f"[executor] home: reached={home.reached} steps={home.steps} "
                      f"{home.duration_s}s worst={home.worst_joint} {home.worst_error}"
                      + (f" -- {home.detail}" if home.detail else ""), flush=True)
                if not home.reached:
                    # Starting a policy from an unknown pose is how you get the arm
                    # swinging somewhere nobody expects: refuse instead.
                    return self._fail(skill, "not_homed", home.spoken,
                                      f"homing failed: {home.detail}")

            rec = journal.Rollout(
                skill=skill.name, object=skill.object, policy=skill.policy,
                dataset=skill.dataset, task=skill.task, order=order,
                source="rehearsal" if rehearsal() else source,
            )
            # `--duration` counts the CONTROL LOOP only; loading the policy and
            # opening the cameras happen before it starts and can take tens of
            # seconds on a laptop. The old wall-clock budget covered both, so most of
            # a 30 s skill was spent loading and the arm got only the remainder to
            # actually do the task. Allow for startup on top.
            # With [run] manual_stop on, `duration` is a backstop rather than the way
            # a step ends: a person says when. See RunConfig in config.py.
            duration = self.registry.run.duration_for(timeout_s or skill.timeout_s)
            budget = self.registry.run.budget_for(
                duration, float(setting("ROLLOUT_STARTUP_S", "45")))
            self._abort.clear()
            self._advance.clear()
            self._current = skill
            # The check lives inside the rollout process, because nothing outside it
            # can see the arm: lerobot-rollout holds the serial port for its whole
            # life. The settings travel as environment variables, since the rollout's
            # own argument parser owns the command line.
            settle = self.registry.settle_for(skill) if not rehearsal() else None
            warm = warmclient.enabled() and not rehearsal()
            how = (f"until you say it is done"
                   + (f" (safety ceiling {budget / 60:.0f} min)" if budget else "")
                   if self.registry.run.manual_stop else f"for {duration:.0f}s")
            print(f"[executor] {skill.key}: {skill.task!r} {how}"
                  + (" (warm session)" if warm else ""), flush=True)

            start = time.monotonic()
            marks: dict[str, float] = {}
            stopped_by, rc, detail = "finished", None, ""

            # The warm session first, when it is on. It returns None if it is not
            # usable, and then this falls through to a fresh rollout -- so a broken
            # worker costs one skill's startup, not the demo.
            warm_out = None
            if warm:
                warm_out = self._launch_warm(skill, cameras, duration, settle,
                                             budget, marks)
            if warm_out is not None:
                stopped_by, rc, detail = warm_out
                elapsed = round(time.monotonic() - start, 1)
                self._current = None
                return self._record(skill, rec, stopped_by, rc, detail, elapsed,
                                    marks, duration, start)

            cmd = build_command(skill, cameras, duration, settle)
            env = {**os.environ, "HF_HUB_OFFLINE": "1"}
            if settle is not None:
                env.update(settle.env(gate_s=round(settle.gate * duration, 1)))
            print(f"[executor] {' '.join(cmd)}", flush=True)
            try:
                self._proc = subprocess.Popen(
                    cmd, cwd=LAPTOP_DIR, env=env,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                    start_new_session=True,  # own process group, so we kill the whole uv tree
                )
                # Echo the rollout's own output instead of swallowing it. It prints
                # "Building rollout context", "Rollout setup complete", health lines
                # and any traceback -- capturing all of that made a perfectly healthy
                # 30 s run indistinguishable from a wedged one.
                tail: deque[str] = deque(maxlen=80)
                reader = threading.Thread(target=_relay, args=(self._proc, tail, marks),
                                          daemon=True)
                reader.start()
                try:
                    rc = self._proc.wait(timeout=budget)
                    if rc != 0:
                        # A confirmed finish goes through the same SIGINT as a stop, and
                        # the process tree can exit non-zero on the way out (uv run is a
                        # parent, not an exec), so the intent decides the outcome here
                        # rather than the exit code.
                        stopped_by = ("confirmed" if self._advance.is_set()
                                      else "aborted" if self._abort.is_set() else "error")
                except subprocess.TimeoutExpired:
                    stopped_by = "timeout"
                    self._stop(self._proc)
                    rc = self._proc.returncode
                reader.join(timeout=3)
                detail = "\n".join(tail)[-2000:]
            except FileNotFoundError as exc:
                stopped_by, detail = "error", str(exc)
            finally:
                elapsed = round(time.monotonic() - start, 1)
                self._proc, self._current = None, None

            return self._record(skill, rec, stopped_by, rc, detail, elapsed, marks,
                                duration, start)

    def _record(self, skill: Skill, rec, stopped_by: str, rc: int | None,
                detail: str, elapsed: float, marks: dict[str, float],
                duration: float, start: float) -> Result:
        """Journal, grade and narrate a finished run. Shared by both backends."""
        if self._advance.is_set():
            stopped_by = "confirmed"
        elif self._abort.is_set():
            stopped_by = "aborted"

        rec.duration_s = elapsed
        # The warm session reports its own load time; a fresh rollout is timed from
        # the line where its control loop starts.
        if "warm_startup_s" in marks:
            rec.startup_s = round(marks["warm_startup_s"], 1)
        elif "moving" in marks:
            rec.startup_s = round(marks["moving"] - start, 1)
        if rec.startup_s is not None:
            print(f"[executor] startup {rec.startup_s}s, then "
                  f"{elapsed - rec.startup_s:.1f}s moving", flush=True)
        if "settled" in marks:
            rec.settled = True
            if "moving" in marks:
                saved = duration - (marks["settled"] - marks["moving"])
                print(f"[executor] stopped early: the arm settled back, "
                      f"{max(0.0, saved):.1f}s before the duration ran out", flush=True)
        rec.outcome = {"finished": "unknown", "confirmed": "unknown",
                       "timeout": "unknown", "aborted": "aborted",
                       "error": "error"}[stopped_by]
        rec.notes = detail.splitlines()[-1][:200] if stopped_by == "error" and detail else ""

        spoken = {
            "finished": f"Done, I finished {skill.doing}.",
            "confirmed": f"Right, {skill.doing} is done.",
            "timeout": ("I have been going a long time with nobody stopping me, so I "
                        "have stopped myself to be safe."
                        if self.registry.run.manual_stop
                        else "That is as far as I got in the time I allow myself."),
            "aborted": "Stopped.",
            "error": "Something went wrong while I was moving.",
        }[stopped_by]

        # Ask the gripper what actually happened. Only a failure it can see gets
        # graded automatically -- see grasp.py for why "empty" is not proof of
        # success. A human `mark` later still overrides this.
        if stopped_by in ("finished", "confirmed", "timeout") and not rehearsal():
            g = grasp.check(self.registry.grasp)
            rec.gripper_pos = g.value
            print(f"[executor] grasp: {g.verdict} ({g.detail})", flush=True)
            auto_outcome, auto_spoken = grasp.grade(skill, g)
            if auto_outcome:
                rec.outcome, rec.graded_by = auto_outcome, "gripper"
                rec.notes = (rec.notes + " " + g.detail).strip()
            if auto_spoken:
                spoken += " " + auto_spoken

        journal.append(rec)
        self.last_result = Result(rec.run_id, skill.name, skill.object, elapsed,
                                  stopped_by, rc, spoken, detail,
                                  rec.graded_by, rec.gripper_pos)
        return self.last_result

    # ------------------------------------------------------------------ internals
    def _stop(self, proc: subprocess.Popen) -> None:
        """SIGINT first so LeRobot can release the motor bus and the cameras, then
        SIGKILL. Skipping the SIGINT leaves the serial port open and the next skill
        cannot connect to the arm."""
        for sig, grace in ((signal.SIGINT, 5.0), (signal.SIGTERM, 3.0)):
            if proc.poll() is not None:
                return
            try:
                os.killpg(os.getpgid(proc.pid), sig)
            except (ProcessLookupError, PermissionError):
                return
            try:
                proc.wait(timeout=grace)
                return
            except subprocess.TimeoutExpired:
                continue
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    def _fail(self, skill: Skill, stopped_by: str, spoken: str, detail: str) -> Result:
        rec = journal.Rollout(skill=skill.name, object=skill.object, policy=skill.policy,
                              dataset=skill.dataset, task=skill.task, outcome="error",
                              duration_s=0.0, notes=detail[:200])
        journal.append(rec)
        self.last_result = Result(rec.run_id, skill.name, skill.object, 0.0,
                                  stopped_by, None, spoken, detail)
        return self.last_result
