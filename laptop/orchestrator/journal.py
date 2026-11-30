"""Local record of every rollout: what ran, how long, and whether it worked.

This is the evidence behind "evaluate, debug, improve" and behind the robot's
spoken self-assessment. It lives on the laptop because the laptop is what drives
the arm; Mosaico (reachable only from the cloud machine) is the shared copy.

One JSON object per line, appended -- safe to tail during a demo:
    laptop/outputs/journal/rollouts.jsonl
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .config import LAPTOP_DIR, rehearsal

# Rehearsal runs go to their own file. Mixing invented runs into the real success
# rates would make the robot's spoken self-assessment a lie, which is the one thing
# this whole design is built not to do.
_NAME = "rollouts-rehearsal.jsonl" if rehearsal() else "rollouts.jsonl"
JOURNAL = Path(os.environ.get("JOURNAL_PATH") or LAPTOP_DIR / "outputs" / "journal" / _NAME)
OUTCOMES = ("success", "failure", "aborted", "timeout", "error", "unknown")
SENSORS = ("gripper", "camera")   # graded_by values that mean "measured, not asserted"
_lock = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Rollout:
    run_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    skill: str = ""
    object: str | None = None
    policy: str = ""
    dataset: str | None = None
    task: str = ""
    started_at: str = field(default_factory=_now)
    ended_at: str | None = None
    duration_s: float | None = None
    outcome: str = "unknown"
    source: str = "voice"          # voice | cli | script
    notes: str = ""
    order: str = ""                # the sentence that triggered the plan, if any
    # which sensor settled it: "gripper", "camera", or "human" when someone said so
    graded_by: str | None = None
    gripper_pos: float | None = None
    # Seconds from launching the rollout to its control loop starting: torch and
    # lerobot imports, the policy, the motor bus and the cameras. Pure overhead, paid
    # on every skill, and the number that says whether a warm worker is worth it.
    startup_s: float | None = None
    # True when the skill stopped because the arm settled back at its rest posture,
    # i.e. it finished rather than ran out of duration. See orchestrator/settle.py.
    settled: bool = False


def append(rollout: Rollout) -> None:
    """Write (or rewrite) a rollout. Later lines for the same run_id win."""
    rollout.ended_at = rollout.ended_at or _now()
    with _lock:
        JOURNAL.parent.mkdir(parents=True, exist_ok=True)
        with JOURNAL.open("a") as fh:
            fh.write(json.dumps(asdict(rollout)) + "\n")


def read_all() -> list[dict]:
    """Every rollout, oldest first, de-duplicated by run_id (last line wins)."""
    if not JOURNAL.is_file():
        return []
    by_id: dict[str, dict] = {}
    for line in JOURNAL.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue  # a half-written line from a killed process: skip it
        by_id[rec.get("run_id", uuid.uuid4().hex)] = rec
    return list(by_id.values())


def mark(run_id: str, outcome: str, notes: str = "", graded_by: str = "human") -> dict | None:
    """Tag a finished rollout success/failure. This is what the judge's 'good' or
    'no, wrong one' turns into, and what makes the success rates meaningful."""
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome must be one of {OUTCOMES}, got {outcome!r}")
    for rec in reversed(read_all()):
        if rec["run_id"] == run_id:
            rec["outcome"] = outcome
            rec["graded_by"] = graded_by
            rec["notes"] = (rec.get("notes", "") + " " + notes).strip()
            append(Rollout(**rec))
            return rec
    return None


def last(skill: str | None = None) -> dict | None:
    for rec in reversed(read_all()):
        if skill is None or rec.get("skill") == skill:
            return rec
    return None


def stats(skill: str | None = None, obj: str | None = None, last_n: int = 10) -> dict:
    """Success rate over the most recent graded rollouts of a skill.

    Ungraded ('unknown') rollouts are counted separately rather than guessed at:
    claiming a success rate that includes them would be making numbers up.
    """
    recs = [
        r for r in read_all()
        if (skill is None or r.get("skill") == skill)
        and (obj is None or (r.get("object") or None) == obj)
    ]
    recent = recs[-last_n:] if last_n else recs
    graded = [r for r in recent if r.get("outcome") in ("success", "failure")]
    wins = sum(1 for r in graded if r["outcome"] == "success")
    return {
        "skill": skill or "all skills",
        "object": obj,
        "considered": len(recent),
        "graded": len(graded),
        "successes": wins,
        "failures": len(graded) - wins,
        "ungraded": len(recent) - len(graded),
        "graded_by_measurement": sum(1 for r in graded if r.get("graded_by") in SENSORS),
        "graded_by_hand": sum(1 for r in graded if r.get("graded_by") == "human"),
        "graded_by_gripper": sum(1 for r in graded if r.get("graded_by") == "gripper"),
        "graded_by_camera": sum(1 for r in graded if r.get("graded_by") == "camera"),
        "success_rate": (wins / len(graded)) if graded else None,
        # How runs ENDED, which is not how they were graded: finishing is evidence
        # the policy knew it was done, timing out is evidence it did not. See
        # settle.py -- neither is proof the object went where it was meant to.
        "finished_early": sum(1 for r in recent if r.get("settled")),
        "ran_full_duration": sum(1 for r in recent
                                 if not r.get("settled") and r.get("duration_s")),
        "mean_duration_s": (
            round(sum(r["duration_s"] for r in recent if r.get("duration_s")) /
                  max(1, sum(1 for r in recent if r.get("duration_s"))), 1)
        ) if recent else None,
    }


def spoken_stats(s: dict) -> str:
    """One sentence the voice agent can read out verbatim."""
    what = s["skill"].replace("_", " ") + (f" with the {s['object']}" if s.get("object") else "")
    def times(n: int) -> str:
        return "once" if n == 1 else f"{n} times"

    if not s["graded"]:
        if not s["considered"]:
            return f"I have not run {what} yet, so I have nothing to go on."
        return (f"I ran {what} {times(s['considered'])}, but none of those runs were "
                "graded, so I cannot give you a success rate.")
    pct = round(100 * s["success_rate"])
    attempts = ("my last graded attempt" if s["graded"] == 1
                else f"my last {s['graded']} graded attempts")
    line = (f"On {attempts} at {what} I succeeded {times(s['successes'])}, "
            f"so about {pct} percent.")
    if s["mean_duration_s"]:
        secs = int(s["mean_duration_s"])
        line += f" Each attempt takes me around {secs} second{'' if secs == 1 else 's'}."
    if n := s.get("graded_by_measurement"):
        sensors = [name for name, key in (("gripper", "graded_by_gripper"),
                                          ("camera", "graded_by_camera")) if s.get(key)]
        how = " and ".join(f"my own {name}" for name in sensors) or "my own sensors"
        line += f" {n} of those {'was' if n == 1 else 'were'} graded by {how}, not by hand."
    if s["ungraded"]:
        n = s["ungraded"]
        line += f" {n} further run{'' if n == 1 else 's'} went ungraded."
    if n := s.get("finished_early"):
        line += (f" {n} of {'them' if n > 1 else 'them'} stopped because I could tell "
                 f"I had finished, rather than because the time ran out.")
    return line
