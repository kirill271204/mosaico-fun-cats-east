"""Drive the orchestrator by typing, with no microphone and no API key.

    uv run python -m orchestrator.cli skills
    uv run python -m orchestrator.cli run pick_and_box bear
    uv run python -m orchestrator.cli run stack_cube purple_on_green
    uv run python -m orchestrator.cli sequence tower_from_left
    uv run python -m orchestrator.cli order "pack the bear, the snowman and the tree"
    uv run python -m orchestrator.cli mark success
    uv run python -m orchestrator.cli stats pick_and_box
    uv run python -m orchestrator.cli data
    uv run python -m orchestrator.cli store
    uv run python -m orchestrator.cli last [count]
    uv run python -m orchestrator.cli publish [--dry-run]
    uv run python -m orchestrator.cli agent-tools [--core] [--json]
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
import threading

from . import agent, bridge, grasp, homing, journal, publisher, vision
from .config import Registry, Skill, load_registry, setting
from .executor import SkillRunner
from .planner import plan
from .speech import said


KEYS = "Enter = this step is done   ·   s + Enter = stop everything"


def _watch_keys(runner: SkillRunner, stop_all: threading.Event) -> None:
    """The terminal's two controls, read on a background thread.

      Enter      this step is done, carry on to the next
      s + Enter  stop everything and drop the rest

    Nothing ends a step on its own -- see RunConfig -- so these are how a step ends.
    The person watching knows a success before the robot can, and ACT retries inside
    its own action chunks, so anything that fires on a timer risks cutting off a
    recovery that was about to work.

    A daemon thread blocked on stdin, so it costs nothing and dies with the process.
    Only started on a terminal: piped into a script, stdin returns EOF at once and a
    loop on it would spin.
    """
    if not sys.stdin.isatty():
        return

    def loop() -> None:
        while True:
            try:
                line = sys.stdin.readline()
            except (OSError, ValueError):
                return
            if line == "":
                return                          # EOF: stdin closed, nothing to watch
            key = line.strip().lower()
            if key in ("s", "stop", "q"):
                stop_all.set()
                if runner.abort():
                    print("[cli] stopped, and dropping the rest", flush=True)
                else:
                    print("[cli] nothing was running; stopping here", flush=True)
                return
            if (ended := runner.advance()) is not None:
                print(f"[cli] {ended.key}: done, moving on", flush=True)

    threading.Thread(target=loop, daemon=True, name="terminal-keys").start()


def _run_steps(steps: list[Skill], order: str = "") -> int:
    """Run a chain of skills, stopping at the first failure.

    Stopping matters more than finishing: step two of a tower placed on a base that
    step one failed to put down just knocks cubes across the table, and the recovery
    is slower than starting again.
    """
    runner = SkillRunner()
    stop_all = threading.Event()
    _watch_keys(runner, stop_all)
    if sys.stdin.isatty():
        print(KEYS)
    for i, skill in enumerate(steps, 1):
        if stop_all.is_set():
            print(f"stopped: {len(steps) - i + 1} step(s) not run")
            runner.shutdown()
            return 1
        print(f"\n--- step {i}/{len(steps)}: {skill.key} ---")
        result = runner.run(skill, source="cli", order=order)
        print(f"SPOKEN: {result.spoken}")
        if stop_all.is_set():
            print(f"stopped: {len(steps) - i} step(s) not run")
            runner.shutdown()
            return 1
        if not result.ok:
            print(f"stopping here: {len(steps) - i} step(s) not run")
            return 1
    runner.shutdown()
    print("\nGrade it:  uv run python -m orchestrator.cli mark success|failure")
    return 0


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
        for q in registry.sequences:
            steps = registry.steps_for(q)
            flag = "ready" if all(s.trained for s in steps) else "INCOMPLETE"
            total = sum(s.timeout_s for s in steps)
            print(f"\n{q.name:<28} {flag:<10} {total:>4.0f}s  ({len(steps)} steps)")
            for i, s in enumerate(steps, 1):
                print(f"  {i}. {s.key:<26} {s.timeout_s:>4.0f}s")
        return 0

    if cmd in ("sequence", "seq"):
        if not args:
            names = ", ".join(q.name for q in registry.sequences) or "none registered"
            print(f"usage: sequence <name>\nknown: {names}")
            return 2
        seq = registry.find_sequence(" ".join(args))
        if seq is None:
            names = ", ".join(q.name for q in registry.sequences)
            print(f"no such sequence: {' '.join(args)}; known: {names}")
            return 2
        steps = registry.steps_for(seq)
        if missing := [s.key for s in steps if not s.trained]:
            print(f"{seq.name}: no trained policy for {', '.join(missing)}")
            return 2
        print(f"{seq.name}: {' -> '.join(s.key for s in steps)}")
        print(f"SPOKEN: {seq.narration()}")
        return _run_steps(steps, order=said(seq.name))

    if cmd == "run":
        if not args:
            print("usage: run <skill> [object]")
            return 2
        skill = registry.find(args[0], args[1] if len(args) > 1 else None)
        if skill is None:
            print(f"no such skill: {' '.join(args)}; known: {', '.join(registry.names())}")
            return 2
        runner = SkillRunner()
        _watch_keys(runner, threading.Event())
        if sys.stdin.isatty():
            print(KEYS)
        result = runner.run(skill, source="cli")
        runner.shutdown()
        print(f"\n{result.stopped_by} in {result.duration_s}s  run_id={result.run_id}")
        print(f"SPOKEN: {result.spoken}")
        print("Grade it:  uv run python -m orchestrator.cli mark success|failure")
        return 0 if result.ok else 1

    if cmd == "sequences":
        for q in registry.sequences:
            steps = registry.steps_for(q)
            print(f"{q.name:<20} {' -> '.join(s.key for s in steps)}")
        return 0

    if cmd == "order":
        p = plan(" ".join(args), registry)
        print(f"SPOKEN: {p.spoken}")
        if not p.steps or p.unmatched:
            print(f"unmatched: {p.unmatched}")
            return 2
        if p.sequence is not None:
            print(f"sequence: {p.sequence.name}")
        return _run_steps(p.steps, order=" ".join(args))

    if cmd in ("agent-tools", "agent"):
        if "--json" in args:
            print(agent.schemas(registry))
            return 0
        if "--core" in args:
            tiers = (agent.CORE,)
        elif "--all" in args:
            # Includes the sensor tools, which this demo deliberately does not attach.
            tiers = (agent.CORE, agent.STRONG, agent.OPTIONAL)
        else:
            tiers = (agent.CORE, agent.STRONG)
        print(agent.render(registry, tiers=tiers))
        print()
        print("Paste each block into Agent settings -> Add Tool -> Webhook.")
        print("Re-run this after changing skills.toml: the object lists come from it.")
        return 0

    if cmd == "last":
        from .server import t_last_run      # the narration lives with the tools
        out = t_last_run({"count": args[0] if args else 1})
        for row in out.get("runs", []):
            print(f"  {row['started_at'][:19]}  {row['skill']}:{row['object']}  "
                  f"{row['outcome']:<8} {row['duration_s']}s"
                  + (f"  startup {row['startup_s']}s" if row.get('startup_s') else "")
                  + ("  settled" if row["settled"] else "")
                  + (f"  -> {row['sequence']}" if row.get("sequence") else ""))
        print(f"\nSPOKEN: {out['spoken']}")
        return 0

    if cmd == "publish":
        dry = "--dry-run" in args
        if not publisher.enabled() and not dry:
            print("MOSAICO_AUTOPUBLISH is not set in .env, so automatic publishing is")
            print("off. This command publishes anyway; set it to 1 to have the server")
            print("publish each run as it finishes.")
        runs = publisher.pending()
        if not runs:
            print("nothing to publish: every finished run is already in Mosaico")
            return 0
        print(f"{len(runs)} run(s) to publish: "
              f"{', '.join(r['run_id'] for r in runs)}")
        done, err = publisher.publish(runs, dry_run=dry)
        for rid, name in done.items():
            print(f"  {rid} -> {name}")
        if err:
            print(f"  {err}")
        if dry:
            print("dry run only: nothing was written to Mosaico or recorded locally")
        return 1 if err else 0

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

    if cmd in ("data", "store"):
        # The snapshot is fetched in the background for the voice path; a typed
        # command can afford to wait for it, so block on the first fetch here.
        ok, err = bridge.load()
        if not ok:
            print(f"cannot reach Mosaico: {err}")
            return 1
        team = setting("TEAM", "")
        if cmd == "store":
            r = bridge.store_report(team)
            for t, n in (r.get("teams") or {}).items():
                print(f"  {t:<22} {n:>5} episodes" + ("   <- us" if t.lower() == team.lower() else ""))
            print(f"\n{r['live_sequences']} sequences in the store, "
                  f"{r['datasets']} datasets, {r['hours']} hours")
            print(f"SPOKEN: {r['spoken']}")
            return 0
        datasets = sorted({s.dataset for s in registry.skills if s.dataset and s.trained})
        r = bridge.our_report(datasets, team)
        for ds, row in (r.get("skills") or {}).items():
            if row is None:
                print(f"  {ds:<24} not in Mosaico under this name")
            else:
                print(f"  {ds:<24} {row['episodes']:>3} episodes  "
                      f"{row['minutes']:>6.1f} min  {row['tasks'][:1]}")
        print(f"\nSPOKEN: {r['spoken']}")
        return 0

    print(f"unknown command {cmd!r}")
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
