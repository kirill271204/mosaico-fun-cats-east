"""Put every finished run into Mosaico by itself, in the background.

`just publish-runs` bundles a whole session by hand. This is the other half: while
the demo is going on, each run is published as its own Mosaico sequence,
`<TEAM>_demorun_<run_id>`, carrying that run's outcome, skill, policy and the
sentence a person said as sequence METADATA. So the store can be asked questions a
bundle cannot answer:

    mosaico sequence ls -m kind=demo_run -m outcome=failure
    mosaico sequence ls -m kind=demo_run -m skill=stack_cube:purple_on_green

Three rules, each of which exists because of how a demo actually goes:

1. **A run is published once it is FINAL, not once it is finished.** A grade arrives
   seconds or minutes after the motion stops -- the judge says "no, that went in
   crooked" and `mark` rewrites the record. Publishing at the end of the motion would
   put `outcome: unknown` in the store for a run that is about to be graded, so a run
   waits until it is graded or until it is clearly not going to be.

2. **Never while the arm is moving.** The control loop runs at 30 Hz and a rollout
   is the one thing in this system with a real-time constraint; an ssh and an upload
   can wait the twenty seconds.

3. **It can never break the demo.** Every failure is logged and swallowed. A robot
   that stops moving because an upload failed would be a worse robot.

Off unless `MOSAICO_AUTOPUBLISH=1` is set, because it writes to the store the whole
hackathon shares and that should be somebody's decision rather than a default.
Rehearsal runs are never published, by anything, ever.
"""
from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from . import journal
from .config import LAPTOP_DIR, rehearsal, setting

STATE = LAPTOP_DIR / "outputs" / "journal" / "published.json"
POLL_S = 45.0
# How long an ungraded run waits for a grade before it is published as unknown.
# Long enough for "that one failed" to arrive, short enough that a judge asking
# about the store mid-demo sees the run they just watched.
SETTLE_S = 150.0
SSH_TIMEOUT_S = 120.0

_PUBLISHED_RE = re.compile(r"^PUBLISHED (?P<run>\S+) (?P<name>\S+)$", re.M)
_lock = threading.Lock()
_thread: threading.Thread | None = None


def enabled() -> bool:
    return setting("MOSAICO_AUTOPUBLISH", "").strip().lower() in ("1", "true", "yes", "on")


# ------------------------------------------------------------------ what is where
def _state() -> dict[str, str]:
    """run_id -> the Mosaico sequence it was published as."""
    try:
        return json.loads(STATE.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def _remember(mapping: dict[str, str]) -> None:
    with _lock:
        current = _state()
        current.update(mapping)
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(current, indent=1, sort_keys=True))


def sequence_for(run_id: str) -> str | None:
    """The Mosaico sequence holding this run, if it has been published."""
    return _state().get(run_id)


def _age_s(run: dict) -> float:
    stamp = run.get("ended_at") or run.get("started_at")
    if not stamp:
        return float("inf")
    try:
        when = datetime.fromisoformat(stamp)
    except ValueError:
        return float("inf")
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - when).total_seconds()


def pending() -> list[dict]:
    """Runs that are final and not yet in Mosaico, oldest first."""
    done = _state()
    out = []
    for run in journal.read_all():
        rid = run.get("run_id")
        if not rid or rid in done or run.get("source") == "rehearsal":
            continue
        final = run.get("outcome") in ("success", "failure") or _age_s(run) >= SETTLE_S
        if final:
            out.append(run)
    return out


# -------------------------------------------------------------------- the publish
def publish(runs: list[dict], dry_run: bool = False) -> tuple[dict[str, str], str]:
    """Send these runs to Mosaico, one sequence each. Returns (published, error)."""
    if not runs:
        return {}, ""
    host = setting("CLOUD_HOST", "hackathon")
    cloud_dir = setting("CLOUD_DIR", "hackathon-physical-education-vol1/cloud")
    ids = ",".join(r["run_id"] for r in runs)
    try:
        subprocess.run(
            ["rsync", "-az", str(journal.JOURNAL),
             f"{host}:{cloud_dir}/outputs/journal/"],
            capture_output=True, text=True, timeout=SSH_TIMEOUT_S, check=True)
    except subprocess.CalledProcessError as exc:
        return {}, f"could not send the journal: {(exc.stderr or '').strip()[:200]}"
    except (subprocess.TimeoutExpired, FileNotFoundError) as exc:
        return {}, f"could not send the journal: {exc!r}"

    remote = (f"cd {cloud_dir} && uv run python scripts/publish_runs.py "
              f"outputs/journal/{journal.JOURNAL.name} --per-run --only {ids}"
              + (" --dry-run" if dry_run else ""))
    try:
        proc = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", host,
             f"bash -lc {json.dumps(remote)}"],
            capture_output=True, text=True, timeout=SSH_TIMEOUT_S)
    except (subprocess.TimeoutExpired, FileNotFoundError) as exc:
        return {}, f"could not reach the cloud machine: {exc!r}"

    found = {m.group("run"): m.group("name")
             for m in _PUBLISHED_RE.finditer(proc.stdout)}
    if not found:
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        return {}, f"nothing was published: {detail[-1] if detail else 'no output'}"[:300]
    if not dry_run:
        _remember(found)
    return found, "" if len(found) == len(runs) else f"{len(runs) - len(found)} run(s) failed"


def once(is_busy: Callable[[], bool] | None = None) -> tuple[dict[str, str], str]:
    """One publish cycle. Safe to call from anywhere; never raises."""
    if rehearsal() or not enabled():
        return {}, ""
    if is_busy is not None and is_busy():
        return {}, ""        # the arm is moving; the upload can wait
    try:
        runs = pending()
        if not runs:
            return {}, ""
        published, err = publish(runs)
        for rid, name in published.items():
            print(f"[mosaico] published run {rid} as {name}", flush=True)
        if err:
            print(f"[mosaico] publish: {err}", flush=True)
        return published, err
    except Exception as exc:      # an upload must never take the demo down with it
        print(f"[mosaico] publisher error (ignored): {exc!r}", flush=True)
        return {}, repr(exc)


def start(is_busy: Callable[[], bool] | None = None) -> bool:
    """Run a publish cycle every POLL_S seconds in the background."""
    global _thread
    if rehearsal() or not enabled():
        return False
    if _thread is not None and _thread.is_alive():
        return True

    def loop() -> None:
        while True:
            time.sleep(POLL_S)
            once(is_busy)

    _thread = threading.Thread(target=loop, daemon=True, name="mosaico-publisher")
    _thread.start()
    return True
