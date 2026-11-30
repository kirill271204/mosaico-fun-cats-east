"""What is in Mosaico, and putting this robot's demo runs back into it.

Mosaico is the shared store every team at this hackathon pushes its recordings to.
It is only reachable from the cloud machine and the arm is only reachable from the
laptop, so this crosses that gap over the ssh host already configured for
`just upload` / `just pull`.

Two directions:

  * **Reading**, for context the robot can state out loud: how many episodes we have
    shared, per skill, and how that sits against the whole store. Two sources are
    fetched together -- `mosaico sequence ls` for what is in the store right now,
    and `cloud/outputs/pool_index.json`, written by `scripts/harvest.py`, for the
    per-dataset detail the sequence list does not carry (task string, frame count,
    frame rate).

  * **Writing**, which is the more interesting half: every demo run this robot
    performs is published back as a Mosaico sequence. The store then holds not just
    the demonstrations a policy was trained on but what the policy actually did with
    them, graded, with the spoken instruction that triggered it. See
    `cloud/scripts/publish_runs.py` and `just publish-runs`.

NOTHING HERE BLOCKS A VOICE TURN. `mosaico sequence ls` takes about ten seconds for
the ~1700 sequences in the store, and ten seconds of ssh inside a tool call is a
dead conversation. So the snapshot is fetched in a background thread and every
question is answered from memory; a tool called before the first fetch lands says so
rather than waiting. That is the whole reason this module is shaped the way it is.

The harvester's index lags the store by at most one poll, so `Store.age_s` is
reported and nothing spoken claims to be live.

Requires `just connect` to have been run once on the cloud machine, which saves the
default `mosaico` profile; otherwise the CLI does not know the server address when
it is invoked over ssh rather than through the cloud justfile.
"""
from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field

from .config import setting
from .speech import listing

# Two payloads in one ssh round trip; the CSV cannot contain this line.
_SPLIT = "=====POOL====="
# `mosaico sequence ls` alone is ~10 s, so this is a background budget, not a turn one.
FETCH_TIMEOUT_S = 60.0
# How old a snapshot may get before the background thread refetches it.
REFRESH_S = 180.0

_EPISODE_RE = re.compile(r"^(?P<prefix>.+)_episode_(?P<idx>\d+)$")


@dataclass(frozen=True)
class Dataset:
    """One dataset in Mosaico, as the harvester summarised it."""
    prefix: str              # "<team>_<name>", the sequence-name prefix
    team: str
    name: str
    episodes: int
    frames: int
    fps: int
    tasks: tuple[str, ...]
    folder: str = ""

    @property
    def minutes(self) -> float:
        return (self.frames / self.fps / 60.0) if self.fps else 0.0


@dataclass(frozen=True)
class Store:
    """A snapshot of the shared store. Immutable; replaced wholesale on refresh."""
    datasets: tuple[Dataset, ...] = ()
    live_sequences: int = 0                      # from `mosaico sequence ls`
    live_by_team: dict[str, int] = field(default_factory=dict)
    fetched_at: float = 0.0
    note: str = ""                               # why something is missing, if it is

    @property
    def age_s(self) -> float:
        return time.monotonic() - self.fetched_at if self.fetched_at else float("inf")

    @property
    def episodes(self) -> int:
        return sum(d.episodes for d in self.datasets)

    @property
    def hours(self) -> float:
        return sum(d.minutes for d in self.datasets) / 60.0

    @property
    def teams(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for d in self.datasets:
            out[d.team] = out.get(d.team, 0) + d.episodes
        return dict(sorted(out.items(), key=lambda kv: -kv[1]))

    def ours(self, team: str) -> tuple[Dataset, ...]:
        return tuple(d for d in self.datasets if d.team.lower() == team.lower())

    def by_name(self, name: str, team: str | None = None) -> Dataset | None:
        """Our dataset `stack_purple_first` is `<team>_stack_purple_first` in Mosaico."""
        for d in self.datasets:
            if d.name == name and (team is None or d.team.lower() == team.lower()):
                return d
        return None


# --------------------------------------------------------------------- transport
def _ssh(command: str, timeout_s: float) -> tuple[bool, str]:
    """Run a command on the cloud machine through a login shell.

    `bash -lc` matters: `mosaico`, `just` and `uv` live in ~/.local/bin, which is not
    on the PATH of a non-interactive ssh command.
    """
    host = setting("CLOUD_HOST", "hackathon")
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", host,
           f"bash -lc {json.dumps(command)}"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return False, "the cloud machine did not answer in time"
    except FileNotFoundError:
        return False, "ssh is not available on this machine"
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout).strip()[:400]
    return True, proc.stdout


def _parse_pool(raw: str) -> tuple[Dataset, ...]:
    """Turn harvest.py's index into Datasets, skipping entries it has not built yet."""
    try:
        index = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return ()
    out: list[Dataset] = []
    for prefix, entry in (index or {}).items():
        summary = (entry or {}).get("summary") or {}
        episodes = int(summary.get("episodes") or 0)
        if not episodes:
            continue       # extraction pending or failed; counting it would be a lie
        team = str(entry.get("team") or "")
        name = prefix[len(team) + 1:] if team and prefix.startswith(team + "_") else prefix
        out.append(Dataset(
            prefix=prefix, team=team, name=name, episodes=episodes,
            frames=int(summary.get("frames") or 0),
            fps=int(summary.get("fps") or 0),
            tasks=tuple(t for t in (summary.get("tasks") or []) if t),
            folder=str(entry.get("folder") or ""),
        ))
    return tuple(sorted(out, key=lambda d: (d.team, d.name)))


def _parse_live(raw: str) -> tuple[int, dict[str, int]]:
    """Count sequences per name prefix from `mosaico sequence ls -o csv`.

    The CSV has NO header row. An earlier version of this dropped one anyway, so
    every count it reported was one short.
    """
    per_prefix: dict[str, int] = {}
    total = 0
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("No sequences found"):
            continue
        m = _EPISODE_RE.match(line.split(",", 1)[0])
        if not m:
            continue
        total += 1
        prefix = m.group("prefix")
        per_prefix[prefix] = per_prefix.get(prefix, 0) + 1
    return total, per_prefix


def fetch(timeout_s: float = FETCH_TIMEOUT_S, live: bool = True) -> tuple[bool, Store | str]:
    """One ssh round trip for both sources. Slow on purpose: call it off-turn."""
    cloud_dir = setting("CLOUD_DIR", "hackathon-physical-education-vol1/cloud")
    seq = "mosaico sequence ls -o csv" if live else "true"
    ok, out = _ssh(
        f"cd {cloud_dir} && {{ {seq}; }} 2>/dev/null; echo '{_SPLIT}'; "
        f"cat outputs/pool_index.json 2>/dev/null || echo '{{}}'",
        timeout_s=timeout_s)
    if not ok:
        return False, out
    head, _, tail = out.partition(_SPLIT)
    datasets = _parse_pool(tail)
    total, per_prefix = _parse_live(head)
    by_team: dict[str, int] = {}
    known = {d.prefix: d.team for d in datasets}
    for prefix, n in per_prefix.items():
        team = known.get(prefix) or prefix.split("_", 1)[0]
        by_team[team] = by_team.get(team, 0) + n
    note = "" if datasets else (
        "the harvester's index is not on the cloud machine yet, so I only have "
        "sequence counts")
    return True, Store(datasets=datasets, live_sequences=total,
                       live_by_team=dict(sorted(by_team.items(), key=lambda kv: -kv[1])),
                       fetched_at=time.monotonic(), note=note)


# ------------------------------------------------------------------- the snapshot
_lock = threading.Lock()
_store: Store | None = None
_error: str = ""
_thread: threading.Thread | None = None


def snapshot() -> tuple[Store | None, str]:
    """The current snapshot, plus why it is missing if it is. Never blocks."""
    with _lock:
        if _store is None or _store.age_s > REFRESH_S:
            _ensure_thread()
        return _store, _error


def _ensure_thread() -> None:
    """Caller holds the lock."""
    global _thread
    if _thread is None or not _thread.is_alive():
        _thread = threading.Thread(target=_refresh_once, daemon=True,
                                   name="mosaico-refresh")
        _thread.start()


def _refresh_once() -> None:
    global _store, _error
    ok, result = fetch()
    with _lock:
        if ok and isinstance(result, Store):
            _store, _error = result, ""
            print(f"[mosaico] {result.live_sequences} sequences in the store, "
                  f"{result.episodes} episodes summarised across "
                  f"{len(result.teams)} teams", flush=True)
        else:
            _error = str(result)
            print(f"[mosaico] could not reach the store: {_error}", flush=True)


def prefetch() -> None:
    """Start the first fetch now, so the first question does not come back empty."""
    with _lock:
        _ensure_thread()


def load(timeout_s: float = FETCH_TIMEOUT_S) -> tuple[bool, str]:
    """Fetch synchronously and install the result as the snapshot.

    For the typed path: `just data` can afford to wait ten seconds for an answer,
    where a voice turn cannot, and the answer functions all read the snapshot.
    """
    global _store, _error
    ok, result = fetch(timeout_s=timeout_s)
    with _lock:
        if ok and isinstance(result, Store):
            _store, _error = result, ""
            return True, ""
        _error = str(result)
        return False, _error


# -------------------------------------------------------------------- the answers
def _unavailable(err: str) -> str:
    if err:
        return f"I cannot reach the shared data store right now: {err}."
    return "I am still reading the shared data store. Ask me again in a few seconds."


def our_report(datasets: list[str], team: str) -> dict:
    """Per-skill episode counts for our own skills, and our share of the store."""
    store, err = snapshot()
    if store is None:
        return {"ok": False, "spoken": _unavailable(err)}
    rows: dict[str, dict | None] = {}
    missing: list[str] = []
    for name in datasets:
        d = store.by_name(name, team=team)
        if d is None:
            missing.append(name)
            rows[name] = None
            continue
        rows[name] = {"episodes": d.episodes, "frames": d.frames,
                      "minutes": round(d.minutes, 1), "tasks": list(d.tasks)}
    ours = store.ours(team)
    mine = sum(d.episodes for d in ours)
    total = store.live_sequences or store.episodes
    share = round(100 * mine / total) if total else 0
    best = max(ours, key=lambda d: d.episodes, default=None)
    spoken = (f"I have {mine} demonstration episodes in Mosaico across "
              f"{len(ours)} datasets, about {share} percent of everything the "
              f"{len(store.teams)} teams here have shared.")
    if best is not None:
        spoken += (f" My largest is {best.name.replace('_', ' ')}, with "
                   f"{best.episodes} episodes.")
    if missing:
        one = len(missing) == 1
        spoken += (f" {listing([m.replace('_', ' ') for m in missing])} "
                   f"{'was' if one else 'were'} put together on this machine rather "
                   f"than pushed, so {'it is' if one else 'they are'} not in the "
                   f"store under that name.")
    return {"ok": True, "team": team, "skills": rows, "ours": mine,
            "store_episodes": total, "share_pct": share,
            "age_s": round(store.age_s), "spoken": spoken}


def store_report(team: str) -> dict:
    """Context on the shared store itself: how big it is and who is in it."""
    store, err = snapshot()
    if store is None:
        return {"ok": False, "spoken": _unavailable(err)}
    teams = store.teams
    mine = sum(d.episodes for d in store.ours(team))
    spoken = (f"Mosaico is the shared store this hackathon runs on: "
              f"{store.live_sequences} recorded episodes from {len(teams)} teams, "
              f"around {store.hours:.0f} hours of robot data. "
              f"{mine} of those episodes are mine, and my demo runs go back into it "
              f"too, so the store has what I was trained on and what I did with it.")
    return {"ok": True, "teams": teams, "episodes": store.episodes,
            "live_sequences": store.live_sequences, "hours": round(store.hours, 1),
            "datasets": len(store.datasets), "ours": mine,
            "age_s": round(store.age_s), "note": store.note, "spoken": spoken}


# ------------------------------------------------- compatibility with the old API
def dataset_report(datasets: list[str], team: str | None = None) -> dict:
    """Kept for `just data-report`: per-dataset episode counts."""
    team = team or setting("TEAM", "")
    store, err = snapshot()
    if store is None:
        return {ds: {"ours": None, "all_teams": None,
                     "error": err or "the snapshot has not arrived yet"}
                for ds in datasets}
    out = {}
    for ds in datasets:
        mine = store.by_name(ds, team=team)
        out[ds] = {"ours": mine.episodes if mine else 0,
                   "all_teams": sum(d.episodes for d in store.datasets if d.name == ds),
                   "error": None}
    return out


def spoken_report(report: dict) -> str:
    """Kept for callers of the old dataset_report shape."""
    usable = {k: v for k, v in report.items() if v.get("ours") is not None}
    if not usable:
        first = next(iter(report.values()), {}).get("error") or "unknown reason"
        return f"I cannot reach my data store right now: {first}."
    ours = sum(v["ours"] for v in usable.values())
    return (f"I have {ours} demonstration episodes of my own in Mosaico across "
            f"{len(usable)} skills.")
