"""Drive the orchestrator by typing, with no microphone and no API key.

    uv run python -m orchestrator.cli skills
    uv run python -m orchestrator.cli run pick_and_box reindeer
    uv run python -m orchestrator.cli order "pack the reindeer, the snowman and Santa"
    uv run python -m orchestrator.cli mark success
    uv run python -m orchestrator.cli stats pick_and_box
    uv run python -m orchestrator.cli data
    uv run python -m orchestrator.cli home
    uv run python -m orchestrator.cli capture-home
    uv run python -m orchestrator.cli capture-grasp
    uv run python -m orchestrator.cli grasp
    uv run python -m orchestrator.cli colours
    uv run python -m orchestrator.cli verify red green blue

Use this to prove the robot half works before the voice half exists. Everything it
prints under "SPOKEN" is exactly what the voice agent would say.
"""
from __future__ import annotations

import json
import sys

from . import bridge, grasp, homing, journal, vision
from .config import load_registry
from .executor import SkillRunner
from .planner import plan


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    cmd, args = argv[0], argv[1:]
    registry = load_registry()

    if cmd == "skills":
        for s in registry.skills:
            flag = "trained" if s.trained else "NO POLICY"
            print(f"{s.key:<28} {flag:<10} {s.timeout_s:>4.0f}s  {s.policy}")
        return 0

    if cmd == "run":
        if not args:
            print("usage: run <skill> [object]")
            return 2
        skill = registry.find(args[0], args[1] if len(args) > 1 else None)
        if skill is None:
            print(f"no such skill: {' '.join(args)}; known: {', '.join(registry.names())}")
            return 2
        result = SkillRunner().run(skill, source="cli")
        print(f"\n{result.stopped_by} in {result.duration_s}s  run_id={result.run_id}")
        print(f"SPOKEN: {result.spoken}")
        print("Grade it:  uv run python -m orchestrator.cli mark success|failure")
        return 0 if result.ok else 1

    if cmd == "order":
        p = plan(" ".join(args), registry)
        print(f"SPOKEN: {p.spoken}")
        if not p.steps or p.unmatched:
            print(f"unmatched: {p.unmatched}")
            return 2
        runner = SkillRunner()
        for i, skill in enumerate(p.steps, 1):
            print(f"\n--- step {i}/{len(p.steps)}: {skill.key} ---")
            result = runner.run(skill, source="cli", order=" ".join(args))
            print(f"SPOKEN: {result.spoken}")
            if not result.ok:
                print("stopping the plan here")
                return 1
        return 0

    if cmd == "mark":
        if not args:
            print("usage: mark success|failure [notes...]")
            return 2
        last = journal.last()
        if last is None:
            print("nothing to grade")
            return 1
        rec = journal.mark(last["run_id"], args[0], " ".join(args[1:]))
        print(f"{rec['run_id']} {rec['skill']} -> {rec['outcome']}")
        return 0

    if cmd == "stats":
        s = journal.stats(skill=args[0] if args else None,
                          obj=args[1] if len(args) > 1 else None)
        print(json.dumps(s, indent=2))
        print(f"SPOKEN: {journal.spoken_stats(s)}")
        return 0

    if cmd == "capture-home":
        pose = homing.read_pose()
        print("Paste this into laptop/skills.toml, and set enabled = true under [home]:\n")
        print(homing.as_toml(pose))
        return 0

    if cmd == "capture-grasp":
        print("Close the gripper on NOTHING (just teleop, squeeze the leader's trigger")
        print("fully, Ctrl-C), then press Enter here.")
        input()
        empty, err = grasp.read_gripper()
        if empty is None:
            print(f"could not read the gripper: {err}")
            return 1
        print(f"\n  empty: {empty:.1f}")
        print("\nNow close the gripper on the OBJECT the same way, then press Enter.")
        input()
        held, err = grasp.read_gripper()
        if held is None:
            print(f"could not read the gripper: {err}")
            return 1
        gap = held - empty
        print(f"  holding: {held:.1f}   gap: {gap:+.1f}")
        if gap <= 0:
            print("\nThe held reading is not above the empty one, so the gripper cannot")
            print("tell these apart on this object. Verify this task by camera instead.")
            return 1
        print(f"\nPaste into laptop/skills.toml under [grasp]:\n")
        print(f"enabled = true\nempty_pos = {round(empty, 1)}\n"
              f"margin = {max(2.0, round(gap / 2, 1))}")
        print(f"\n(margin is half the {gap:.1f} gap, so either state is unambiguous.)")
        return 0

    if cmd == "grasp":
        r = grasp.check(registry.grasp)
        print(f"verdict={r.verdict} value={r.value}")
        print(f"detail: {r.detail}")
        return 0

    if cmd == "colours":
        r = vision.read_stack(registry.stack, save_debug=True)
        print(f"verdict={r.verdict}")
        for i, b in enumerate(sorted(r.blobs, key=lambda b: -b.cy), 1):
            print(f"  {i}. {b.colour:<8} at x={b.cx:<4} y={b.cy:<4} area={b.area}px")
        if not r.blobs:
            print("  no colour blobs found: widen the ranges in [stack.colours], or")
            print("  lower min_blob_px, then look at the debug image")
        print(f"detail: {r.detail}")
        if r.debug_image:
            print(f"annotated frame: {r.debug_image}")
        return 0 if r.verdict == vision.STACKED else 1

    if cmd == "verify":
        r = vision.read_stack(registry.stack, save_debug=True)
        outcome, spoken = vision.compare(r, args or None)
        print(f"verdict={r.verdict} order={r.order}")
        print(f"SPOKEN: {spoken}")
        if r.debug_image:
            print(f"annotated frame: {r.debug_image}")
        if outcome and (last := journal.last()):
            journal.mark(last["run_id"], outcome, f"camera: {spoken}", graded_by="camera")
            print(f"graded the last run ({last['skill']}) as {outcome} from the camera")
        return 0 if outcome != "failure" else 1

    if cmd == "home":
        if not registry.home.pose:
            print("No [home.pose] in skills.toml. Capture one with: just capture-home")
            return 2
        r = homing.go_home(registry.home)
        print(f"reached={r.reached} steps={r.steps} in {r.duration_s}s  "
              f"worst={r.worst_joint} off by {r.worst_error}")
        if r.detail:
            print(f"detail: {r.detail}")
        print(f"SPOKEN: {r.spoken}")
        return 0 if r.reached else 1

    if cmd == "data":
        datasets = sorted({s.dataset for s in registry.skills if s.dataset})
        report = bridge.dataset_report(datasets)
        for ds, row in report.items():
            print(f"{ds:<20} ours={row['ours']}  all_teams={row['all_teams']}"
                  + (f"  error={row['error']}" if row["error"] else ""))
        print(f"SPOKEN: {bridge.spoken_report(report)}")
        return 0

    print(f"unknown command {cmd!r}")
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
