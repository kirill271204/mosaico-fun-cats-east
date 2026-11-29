"""Decide when a policy has finished, from the pose it comes back to.

ACT has no notion of being done: given `--duration` it keeps emitting actions for
the whole of it, so a skill whose task takes 14 s and whose duration is 21 s spends
7 s waving around after the cube is placed. Chained three deep that is twenty
seconds of a demo spent watching a finished robot, and the operator asking for the
next thing lands mid-run.

Every one of these policies ends by returning the arm to the same rest posture, so
that posture is the "done" signal. Three things had to be measured before trusting
it, over the 349 demo episodes behind the eight trained skills:

1. **The naive check is wrong.** "Is the arm at the rest pose?" is true at the START
   of every episode as well as the end, because the operator resets to rest before
   recording. So the machine below waits to see the arm LEAVE the posture first.

2. **Rest alone still fires mid-task.** Replaying "left, then came back, held 1 s"
   over the demos fired early in 5/50 tree episodes and 3/50 push episodes, at
   63-79% of the run: the arm genuinely pauses near rest and then moves again.

3. **Adding the gripper fixes it.** Requiring the jaws to be shut on nothing -- the
   object released -- brought it to ZERO fires with anything left to grasp or
   release, across all 349 episodes. The gripper discriminates strongly here: it
   peaks at 36-55 while carrying and ends at 1.6-2.0.

Which joints: shoulder_lift and elbow_flex. Those two carry the arm's posture and
their end value is the tightest of the six -- a median absolute deviation of 0.8 and
0.2 degrees across every dataset, against 3.5 for shoulder_pan and 6.8 for
wrist_roll. Keying on the loose joints would mean a wide tolerance and an earlier,
less reliable fire.

This module is pure decision logic, fed samples by whoever has them. See runner.py
for the thread that reads them off the live control loop.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field


# The line runner.py logs when it stops a skill early, and executor.py watches the
# relayed output for. It lives here rather than in runner.py so the executor can
# import it without pulling in torch: runner.py imports lerobot, which costs about
# 2.4 seconds, and the CLI imports the executor for every single command.
SETTLED = "SETTLED"


@dataclass(frozen=True)
class SettleConfig:
    """When to call a policy finished. Measured values live in skills.toml."""
    enabled: bool = False
    # joint -> degrees, the posture the policy returns to. Only these are checked.
    pose: dict[str, float] = field(default_factory=dict)
    tolerance_deg: float = 4.0
    # how long the arm must stay there. 1.0 s is 30 samples: long enough that a pass
    # through the posture does not count, short enough to be worth stopping for.
    hold_s: float = 1.0
    # ignore everything before this fraction of the skill's duration. The arm starts
    # AT the rest posture, and a policy whose first move is small can look settled
    # before it has done anything.
    gate: float = 0.35
    # whether to require the object to have been released at all. Kept separate from
    # `empty_below` so skills.toml can ask for the condition without restating the
    # gripper numbers, which belong to [grasp].
    require_released: bool = True
    # gripper position that means "shut on nothing", i.e. the object is released.
    # None disables the condition -- only correct for a skill that grasps nothing.
    empty_below: float | None = None

    @classmethod
    def from_env(cls) -> SettleConfig:
        """Rebuild the config in the rollout process, which gets a plain CLI.

        The settle parameters travel as environment variables rather than flags
        because the rollout's argument parser owns the command line and rejects
        anything it does not know.
        """
        pose = json.loads(os.environ.get("SETTLE_POSE") or "{}")
        if not pose:
            return cls(enabled=False)
        empty = os.environ.get("SETTLE_EMPTY_BELOW", "")
        return cls(
            enabled=True,
            pose={str(k): float(v) for k, v in pose.items()},
            tolerance_deg=float(os.environ.get("SETTLE_TOLERANCE_DEG", 4.0)),
            hold_s=float(os.environ.get("SETTLE_HOLD_S", 1.0)),
            gate=0.0,  # the executor has already turned the gate into seconds
            empty_below=float(empty) if empty else None,
        )

    def env(self, gate_s: float) -> dict[str, str]:
        """The variables from_env() reads back, for the executor to pass down."""
        out = {
            "SETTLE_POSE": json.dumps(self.pose),
            "SETTLE_TOLERANCE_DEG": str(self.tolerance_deg),
            "SETTLE_HOLD_S": str(self.hold_s),
            "SETTLE_GATE_S": str(gate_s),
        }
        if self.empty_below is not None:
            out["SETTLE_EMPTY_BELOW"] = str(self.empty_below)
        return out


class Settler:
    """The state machine: fed joint positions, says when the skill is finished.

    Deliberately one-way. Once it reports finished it keeps reporting finished, so a
    caller that polls cannot un-decide, and the arm cannot be released and then
    re-claimed by a late sample.
    """

    def __init__(self, cfg: SettleConfig, gate_s: float = 0.0) -> None:
        self.cfg = cfg
        self.gate_s = gate_s
        self._left = False          # has the arm left the rest posture at all?
        self._since: float | None = None
        self._done_at: float | None = None
        self.reason = ""

    @property
    def finished(self) -> bool:
        return self._done_at is not None

    @property
    def finished_at(self) -> float | None:
        return self._done_at

    def feed(self, positions: dict[str, float], elapsed: float) -> bool:
        """Offer one sample. Returns True once the skill counts as finished.

        `positions` is keyed as the robot reports it, "shoulder_lift.pos"; `elapsed`
        is seconds since the control loop started.
        """
        if self.finished or not self.cfg.enabled or not positions:
            return self.finished

        wanted = {f"{j}.pos": v for j, v in self.cfg.pose.items()}
        have = {k: positions[k] for k in wanted if k in positions}
        if len(have) < len(wanted):
            # A pose naming a joint the robot does not report would otherwise be
            # silently satisfied by the joints that do match.
            self.reason = (f"settle pose names {sorted(set(wanted) - set(have))}, "
                           f"which this robot does not report")
            return False

        off = max(abs(have[k] - wanted[k]) for k in wanted)
        at_rest = off <= self.cfg.tolerance_deg
        if not at_rest:
            self._left, self._since = True, None
            return False

        released = True
        if self.cfg.empty_below is not None:
            grip = positions.get("gripper.pos")
            released = grip is not None and grip < self.cfg.empty_below

        if not (self._left and released and elapsed >= self.gate_s):
            self._since = None
            return False

        self._since = elapsed if self._since is None else self._since
        if elapsed - self._since >= self.cfg.hold_s:
            self._done_at = elapsed
            self.reason = (f"back at rest (within {off:.1f} of {self.cfg.tolerance_deg:.0f} deg) "
                           f"with the gripper empty, held {self.cfg.hold_s:.1f}s")
            return True
        return False
