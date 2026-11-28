"""Query Mosaico from the laptop by running the `mosaico` CLI on the cloud machine.

Mosaico is only reachable from the cloud machine, and the arm is only reachable from
the laptop, so the robot's spoken self-assessment has to cross that gap. It crosses
it over the ssh host already configured for `just upload` / `just pull`.

Requires `just connect` to have been run once on the cloud machine: that saves the
default `mosaico` profile, which is how the CLI knows the server address when it is
invoked over ssh instead of through the cloud justfile.

Every call has a short timeout and degrades to an honest "I cannot reach my data
store" rather than hanging a voice turn.
"""
from __future__ import annotations

import subprocess

from .config import setting

TIMEOUT_S = 12.0


def _ssh(mosaico_args: str, timeout_s: float = TIMEOUT_S) -> tuple[bool, str]:
    host = setting("CLOUD_HOST", "hackathon")
    cloud_dir = setting("CLOUD_DIR", "hackathon-physical-education-vol1/cloud")
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={int(timeout_s / 2)}",
           host, f"cd {cloud_dir} && {mosaico_args}"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return False, "the cloud machine did not answer in time"
    except FileNotFoundError:
        return False, "ssh is not available on this machine"
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout).strip()[:300]
    return True, proc.stdout


def count_sequences(locator: str | None = None, metadata: dict[str, str] | None = None) -> tuple[bool, int | str]:
    """How many sequences in Mosaico match a filter -- the same filters as
    `mosaico sequence ls`."""
    args = ["mosaico", "sequence", "ls", "-o", "csv"]
    if locator:
        args += ["--locator", f"'{locator}'"]
    for k, v in (metadata or {}).items():
        args += ["-m", f"{k}={v}"]
    ok, out = _ssh(" ".join(args))
    if not ok:
        return False, out
    lines = [ln for ln in out.splitlines() if ln.strip() and not ln.startswith("No sequences found")]
    return True, max(0, len(lines) - 1)  # drop the CSV header


def dataset_report(datasets: list[str], team: str | None = None) -> dict:
    """Per-skill episode counts in Mosaico: ours, and everyone's.

    Everyone's count is the point of the shared store -- it is how you find out
    whether another team has already recorded the skill you are about to record.
    """
    team = team or setting("TEAM", "")
    report: dict[str, dict] = {}
    for ds in datasets:
        ok_mine, mine = count_sequences(metadata={"team": team, "dataset": ds}) if team else (False, "TEAM not set")
        ok_all, every = count_sequences(metadata={"dataset": ds})
        report[ds] = {
            "ours": mine if ok_mine else None,
            "all_teams": every if ok_all else None,
            "error": None if (ok_mine and ok_all) else str(mine if not ok_mine else every),
        }
    return report


def spoken_report(report: dict) -> str:
    """One or two sentences for the voice agent."""
    usable = {k: v for k, v in report.items() if v["ours"] is not None}
    if not usable:
        first = next(iter(report.values()), {}).get("error") or "unknown reason"
        return f"I cannot reach my data store right now: {first}."
    ours = sum(v["ours"] for v in usable.values())
    shared = sum(v["all_teams"] or 0 for v in usable.values())
    best = max(usable.items(), key=lambda kv: kv[1]["ours"])
    return (f"I have {ours} demonstration episodes of my own in Mosaico across "
            f"{len(usable)} skills, and there are {shared} in total from every team. "
            f"My best covered skill is {best[0].replace('_', ' ')}, with {best[1]['ours']} episodes.")
