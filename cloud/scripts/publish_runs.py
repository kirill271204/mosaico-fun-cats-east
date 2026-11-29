"""Publish this robot's demo runs to Mosaico, as one sequence per demo session.

Mosaico holds what every team's policies were TRAINED on. This puts back what one
of those policies actually DID: every rollout the orchestrator ran, with the spoken
instruction that triggered it, which policy served it, how long it took, whether it
stopped because it finished or because it ran out of time, and how it was graded.

The pairing is the point. `Fun-Cats-East_stack_purple_on_green` is 50 demonstrations
of a cube being stacked; `Fun-Cats-East_demo_20261129T143000` is the record of the
policy trained on them being asked to do it in front of a judge, and what happened.
Both are queryable from the same store, by the same metadata.

    uv run python scripts/publish_runs.py outputs/journal/rollouts.jsonl --dry-run
    uv run python scripts/publish_runs.py outputs/journal/rollouts.jsonl
    uv run python scripts/publish_runs.py ... --per-run --only a1b2c3d4,e5f6a7b8

Two shapes, for two jobs:

  * the default bundles every run into one session sequence, which is what you want
    to publish a finished demo by hand;
  * `--per-run` gives each run its own sequence, carrying ITS outcome, skill and
    policy as sequence metadata. That is what the orchestrator's automatic publisher
    uses, and it is what makes `mosaico sequence ls -m kind=demo_run -m
    outcome=failure` a question you can ask the store.

Runs on the CLOUD machine, because that is where the `mosaico` CLI and the `mcap`
writer live; the laptop rsyncs the journal over and calls it.

Read-only with respect to the journal, and it never deletes anything in Mosaico.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from mcap.well_known import MessageEncoding, SchemaEncoding
from mcap.writer import Writer

# Every field the orchestrator's journal records, so the schema describes the run
# rather than summarising it lossily. `order` is the sentence a person said.
#
# EVERY TYPE HERE IS A SINGLE SCALAR, deliberately. Mosaico's mcap loader fails
# SILENTLY -- exit 1, no message, not even with --log debug -- on a JSON-schema
# union type like {"type": ["string", "null"]}. A null VALUE is accepted fine, so
# nullable fields are declared by their type and noted in the description. Bisected
# against the loader: nested topic names, null values and old timestamps are all
# fine; only the union type breaks it.
RUN_SCHEMA = {
    "type": "object",
    "title": "rollout",
    "properties": {
        "run_id": {"type": "string", "description": "unique per rollout"},
        "skill": {"type": "string", "description": "e.g. stack_cube"},
        "object": {"type": "string", "description": "e.g. purple_on_green; may be null"},
        "policy": {"type": "string", "description": "the checkpoint that ran"},
        "dataset": {"type": "string",
                    "description": "the Mosaico dataset it was trained on; may be null"},
        "task": {"type": "string", "description": "the task string of the demos"},
        "order": {"type": "string", "description": "what the person actually said"},
        "source": {"type": "string", "description": "voice | cli | script"},
        "started_at": {"type": "string", "description": "ISO 8601"},
        "ended_at": {"type": "string", "description": "ISO 8601; may be null"},
        "duration_s": {"type": "number", "description": "wall clock, may be null"},
        "startup_s": {"type": "number",
                      "description": "seconds loading before the arm moved; may be null"},
        "settled": {"type": "boolean",
                    "description": "true if it stopped by finishing, not by timing out"},
        "outcome": {"type": "string", "description": "success | failure | unknown | error"},
        "graded_by": {"type": "string",
                      "description": "human | gripper | camera; null if ungraded"},
        "gripper_pos": {"type": "number", "description": "may be null"},
        "notes": {"type": "string"},
    },
}

TOPIC = "/demo/run"


def read_journal(path: Path) -> list[dict]:
    """Rollouts, oldest first, de-duplicated by run_id with the last line winning.

    Same rule as the orchestrator's own reader: a grade is appended as a new line
    for an existing run_id, so the last line for a run is its current state.
    """
    runs: dict[str, dict] = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if rec.get("run_id"):
            runs[rec["run_id"]] = rec
    out = [r for r in runs.values() if r.get("source") != "rehearsal"]
    return sorted(out, key=lambda r: r.get("started_at") or "")


def epoch_ns(stamp: str | None, fallback: int) -> int:
    if not stamp:
        return fallback
    try:
        dt = datetime.fromisoformat(stamp)
    except ValueError:
        return fallback
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1_000_000_000)


def write_mcap(runs: list[dict], path: Path) -> tuple[int, int]:
    """One JSON message per run, in time order. Returns the time range in epoch ns."""
    base = int(datetime.now(timezone.utc).timestamp() * 1_000_000_000)
    stamps = [epoch_ns(r.get("started_at"), base + i) for i, r in enumerate(runs)]
    # MCAP indexes per channel in increasing log_time, and two runs can share a
    # second, so nudge any repeat forward rather than writing an unordered file.
    for i in range(1, len(stamps)):
        if stamps[i] <= stamps[i - 1]:
            stamps[i] = stamps[i - 1] + 1
    with path.open("wb") as fh:
        writer = Writer(fh)
        writer.start()
        schema_id = writer.register_schema(
            name="rollout", encoding=SchemaEncoding.JSONSchema,
            data=json.dumps(RUN_SCHEMA).encode())
        channel_id = writer.register_channel(
            topic=TOPIC, message_encoding=MessageEncoding.JSON, schema_id=schema_id)
        for run, when in zip(runs, stamps):
            writer.add_message(channel_id=channel_id, log_time=when,
                               publish_time=when, data=json.dumps(run).encode())
        writer.finish()
    return (stamps[0], stamps[-1]) if stamps else (base, base)


def run_metadata(run: dict, team: str) -> dict[str, str]:
    """Metadata for ONE run's sequence, so the store can be asked about outcomes.

    Flat strings only: Mosaico filters are `-m KEY=VALUE`, so anything you want to
    filter on has to be its own key at the top level.
    """
    skill = run.get("skill") or ""
    obj = run.get("object") or ""
    meta = {
        "team": team,
        "kind": "demo_run",
        "source": "voice-skill-orchestrator",
        "run_id": run.get("run_id", ""),
        "skill": f"{skill}:{obj}" if obj else skill,
        "skill_name": skill,
        "outcome": run.get("outcome") or "unknown",
        "asked_by": run.get("source") or "",
        "policy": run.get("policy") or "",
        "started_at": run.get("started_at") or "",
        "settled": "true" if run.get("settled") else "false",
    }
    if obj:
        meta["object"] = obj
    if run.get("dataset"):
        meta["lerobot_dataset"] = run["dataset"]
    if run.get("graded_by"):
        meta["graded_by"] = run["graded_by"]
    if run.get("duration_s") is not None:
        meta["duration_s"] = f"{run['duration_s']:.1f}"
    if run.get("order"):
        # The sentence a person said. Worth having on the sequence itself and not
        # only in the message, because this is the one field a human browsing the
        # store will actually want to read.
        meta["spoken_order"] = run["order"][:300]
    return meta


def summarise(runs: list[dict], team: str) -> dict[str, str]:
    """Sequence metadata, so these runs are findable the same way the demos are."""
    graded = [r for r in runs if r.get("outcome") in ("success", "failure")]
    wins = sum(1 for r in graded if r["outcome"] == "success")
    skills = sorted({f"{r['skill']}:{r['object']}" if r.get("object") else r["skill"]
                     for r in runs if r.get("skill")})
    datasets = sorted({r["dataset"] for r in runs if r.get("dataset")})
    meta = {
        "team": team,
        "kind": "demo_runs",
        "source": "voice-skill-orchestrator",
        "runs": str(len(runs)),
        "graded": str(len(graded)),
        "successes": str(wins),
        "failures": str(len(graded) - wins),
        "skills": ",".join(skills),
        "lerobot_datasets": ",".join(datasets),
        "window_start": runs[0].get("started_at", "") if runs else "",
        "window_end": runs[-1].get("ended_at") or runs[-1].get("started_at", "") if runs else "",
    }
    if graded:
        meta["success_rate"] = f"{wins / len(graded):.2f}"
    return meta


def team_from_env(cwd: Path) -> str:
    """The cloud machine's .env is authoritative: it is what `just push` used, so a
    sequence published here sorts next to the datasets it was trained on."""
    env = cwd / ".env"
    if env.is_file():
        for line in env.read_text().splitlines():
            key, _, value = line.strip().partition("=")
            if key.strip() == "TEAM":
                return value.strip().strip('"').strip("'")
    return ""


def inject(mcap_path: Path, name: str, meta: dict[str, str], args) -> int:
    cmd = ["mosaico", "inject", "mcap", str(mcap_path), "--name", name,
           "--metadata", json.dumps(meta)]
    if args.host:
        cmd += ["--host", args.host]
    if args.port:
        cmd += ["--port", str(args.port)]
    if args.api_key:
        cmd += ["--api-key", args.api_key]
    if args.dry_run:
        cmd.append("--dry-run")
    return subprocess.run(cmd, text=True).returncode


def publish_each(runs: list[dict], team: str, args) -> int:
    """One sequence per run. Prints a PUBLISHED line per success, so the caller can
    record exactly which runs made it and never publish them twice."""
    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        for run in runs:
            rid = run.get("run_id") or "unknown"
            name = f"{team}_demorun_{rid}"
            path = Path(tmp) / f"{name}.mcap"
            write_mcap([run], path)
            rc = inject(path, name, run_metadata(run, team), args)
            if rc == 0:
                # Parsed by the laptop's publisher; keep the format stable.
                print(f"PUBLISHED {rid} {name}", flush=True)
            else:
                failures += 1
                print(f"FAILED {rid} (mosaico inject exit {rc})", file=sys.stderr,
                      flush=True)
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("journal", type=Path, help="the orchestrator's rollouts.jsonl")
    ap.add_argument("--team", default="", help="defaults to TEAM in ./.env")
    ap.add_argument("--name", default="", help="sequence name; defaults to <TEAM>_demo_<when>")
    ap.add_argument("--since", default="", help="only runs started at or after this ISO time")
    ap.add_argument("--only", default="",
                    help="comma-separated run_ids; publish just these")
    ap.add_argument("--per-run", action="store_true",
                    help="one sequence per run, named <TEAM>_demorun_<run_id>, with "
                         "that run's outcome as sequence metadata")
    ap.add_argument("--host", default="", help="Mosaico host (else the saved profile)")
    ap.add_argument("--port", default="", help="Mosaico port")
    ap.add_argument("--api-key", default="")
    ap.add_argument("--keep", type=Path, default=None, help="also write the .mcap here")
    ap.add_argument("--dry-run", action="store_true",
                    help="build the file and ask Mosaico what it would ingest")
    args = ap.parse_args(argv)

    if not args.journal.is_file():
        print(f"no journal at {args.journal}", file=sys.stderr)
        return 1
    team = args.team or team_from_env(Path.cwd())
    if not team:
        print("no team: pass --team or set TEAM in .env", file=sys.stderr)
        return 1

    runs = read_journal(args.journal)
    if args.since:
        runs = [r for r in runs if (r.get("started_at") or "") >= args.since]
    if args.only:
        wanted = {r.strip() for r in args.only.split(",") if r.strip()}
        runs = [r for r in runs if r.get("run_id") in wanted]
        if missing := wanted - {r.get("run_id") for r in runs}:
            print(f"not in the journal: {', '.join(sorted(missing))}", file=sys.stderr)
    if not runs:
        print("no runs to publish (rehearsal runs are never published)")
        return 0

    if args.per_run:
        return publish_each(runs, team, args)

    meta = summarise(runs, team)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    name = args.name or f"{team}_demo_{stamp}"

    graded = int(meta["graded"])
    print(f"{len(runs)} runs -> sequence {name!r}")
    print(f"  graded {graded}"
          + (f" ({meta['successes']} success, {meta['failures']} failure, "
             f"rate {meta['success_rate']})" if graded else " (nothing graded yet)"))
    print(f"  skills {meta['skills']}")
    print(f"  window {meta['window_start']} .. {meta['window_end']}")

    with tempfile.TemporaryDirectory() as tmp:
        mcap_path = Path(tmp) / f"{name}.mcap"
        lo, hi = write_mcap(runs, mcap_path)
        size = mcap_path.stat().st_size
        print(f"  mcap   {size} bytes, {(hi - lo) / 1e9:.1f}s of wall-clock span")
        if args.keep:
            args.keep.write_bytes(mcap_path.read_bytes())
            print(f"  kept   {args.keep}")
        rc = inject(mcap_path, name, meta, args)
    if rc != 0:
        print(f"mosaico inject failed ({rc})", file=sys.stderr)
        return rc
    if args.dry_run:
        print("\ndry run only: nothing was written to Mosaico")
    else:
        print(f"\npublished: mosaico sequence ls --locator '{name}*'")
    return 0


if __name__ == "__main__":
    sys.exit(main())
