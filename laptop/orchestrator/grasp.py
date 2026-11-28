"""Did the arm actually end up holding something? Read the gripper and find out.

The point: grading rollouts by hand means your success rates are only as good as
whoever remembered to say "good". A physical measurement does not forget, and when a
judge asks how you know a run worked, "the gripper is empty, so the toy went in the
box" is a better answer than "we marked it".

How: the gripper is a normalised 0-100 joint like any other, so `get_observation()`
reports where the jaws actually are. Commanded shut on nothing it reaches its closed
value; shut on an object the jaws are held apart and it reads higher. The gap is the
signal. Both reference values have to be measured on your arm with your objects --
`just capture-grasp` -- because they depend on calibration and on object size.

HONEST LIMIT, read before trusting this
---------------------------------------
`lerobot-rollout` disconnects with torque disabled, so by the time we can open the
serial port the gripper is no longer powered. An irregular object (the figurines)
usually stays wedged between the jaws and still reads as held. A smooth cube may slip
out, and then a failed run reads as empty -- a false success.

So this verifies the state it can verify and says `inconclusive` otherwise. It never
upgrades a run to "success": `empty` only means the jaws are empty, which is the
*expected* end state for a put-it-in-the-box skill, not proof the box is where it went.
It only ever reports a failure it can actually see, which is the direction that matters:
a robot overstating its reliability is worse than one that admits it does not know.

For the cube tower, the gripper is the weaker signal and the cubes' colours are the
stronger one -- verify that task by looking at the stack, not at the jaws.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from .config import GraspConfig, Skill, setting

HOLDING, EMPTY, INCONCLUSIVE = "holding", "empty", "inconclusive"


@dataclass
class GraspCheck:
    verdict: str                 # holding | empty | inconclusive
    value: float | None = None   # measured gripper position, 0-100
    detail: str = ""

    @property
    def holding(self) -> bool | None:
        return {HOLDING: True, EMPTY: False}.get(self.verdict)


def read_gripper(retries: int = 3, delay: float = 0.6) -> tuple[float | None, str]:
    """Gripper position, retrying while the rollout process releases the motor bus.

    A killed rollout can still own the serial port for a moment, and that is exactly
    when we want to read, so a first failure is expected rather than fatal.
    """
    from .homing import _make_robot

    last = ""
    for attempt in range(retries):
        robot = None
        try:
            robot = _make_robot(
                setting("FOLLOWER_PORT", "/dev/ttyACM0"),
                setting("FOLLOWER_ID", "follower"),
                float(setting("MAX_RELATIVE_TARGET", "10")),
            )
            robot.connect(calibrate=False)
            obs = robot.get_observation()
            if "gripper.pos" not in obs:
                return None, "this arm does not report a gripper position"
            return float(obs["gripper.pos"]), ""
        except Exception as exc:
            last = repr(exc)
            if attempt < retries - 1:
                time.sleep(delay)
        finally:
            if robot is not None:
                try:
                    robot.disconnect()
                except Exception:  # nosec B110
                    pass
    return None, f"could not read the gripper: {last}"


def check(cfg: GraspConfig) -> GraspCheck:
    if not cfg.enabled or cfg.empty_pos is None:
        return GraspCheck(INCONCLUSIVE, None,
                          "grasp checking is off: run `just capture-grasp` and set "
                          "enabled = true under [grasp] in skills.toml")
    value, err = read_gripper()
    if value is None:
        return GraspCheck(INCONCLUSIVE, None, err)
    gap = value - cfg.empty_pos
    if abs(gap) <= cfg.margin:
        return GraspCheck(EMPTY, value,
                          f"gripper at {value:.1f}, within {cfg.margin} of its empty "
                          f"value {cfg.empty_pos}")
    if gap > cfg.margin:
        return GraspCheck(HOLDING, value,
                          f"gripper at {value:.1f}, {gap:.1f} beyond its empty value "
                          f"{cfg.empty_pos}: the jaws are held apart by something")
    # Below the empty value: over-closed, or the reference was captured wrong. Either
    # way it is not evidence of holding anything, so do not guess.
    return GraspCheck(INCONCLUSIVE, value,
                      f"gripper at {value:.1f}, below its empty value {cfg.empty_pos}: "
                      "re-capture the reference with `just capture-grasp`")


def grade(skill: Skill, result: GraspCheck) -> tuple[str | None, str]:
    """Translate the measurement into a journal outcome and a spoken line.

    Returns (outcome, spoken). outcome None means "say nothing, leave it ungraded" --
    only a failure we can actually see gets graded automatically.
    """
    if result.verdict == INCONCLUSIVE:
        return None, ""

    if skill.ends_holding:
        if result.verdict == EMPTY:
            return "failure", ("My gripper is empty, so I did not come away with it. "
                               "I am logging that as a failure.")
        return None, "I can feel it in my gripper."

    if result.verdict == HOLDING:
        return "failure", ("I am still holding it, so it did not get where it was "
                           "meant to go. I am logging that as a failure.")
    # EMPTY and the skill should end empty: expected, but not proof of success.
    return None, "My gripper is empty, which is what I expect when that goes right."
