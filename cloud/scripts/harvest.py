"""Pull every team's LeRobot datasets out of Mosaico as they appear. Read only.

Sequences pushed with `just push` are named <prefix>_episode_NNNNNN, where <prefix> is
<TEAM>_<dataset>. Each prefix becomes one LeRobot dataset in outputs/pool_<prefix>, ready
for `just train pool_<prefix> ...`. A dataset is (re)extracted only once its episode list
has stayed the same for two polls in a row, so half-pushed datasets are skipped. The new
copy is built in a temporary folder and swapped in at the end, so training never reads a
half-written dataset.

    uv run python scripts/harvest.py            # poll forever (every 300 s)
    uv run python scripts/harvest.py --once     # one pass
    uv run python scripts/harvest.py --skip-team Fun-Cats-East

Never deletes or writes anything on the Mosaico server.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from mosaicolabs import MosaicoClient

EPISODE_RE = re.compile(r"^(?P<prefix>.+)_episode_(?P<idx>\d+)$")
MAX_TRIES = 3


def log(msg: str) -> None:
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", flush=True)


def group_sequences(names: list[str]) -> tuple[dict[str, list[str]], list[str]]:
    """Map prefix -> sequence names sorted by episode index; also return names that don't fit."""
    groups: dict[str, list[tuple[int, str]]] = {}
    other: list[str] = []
    for n in names:
        m = EPISODE_RE.match(n)
        if m:
            groups.setdefault(m["prefix"], []).append((int(m["idx"]), n))
        else:
            other.append(n)
    return {p: [n for _, n in sorted(eps)] for p, eps in groups.items()}, sorted(other)


def safe_name(prefix: str) -> str:
    return "pool_" + re.sub(r"[^A-Za-z0-9_.-]", "_", prefix)


def summarise(ds: Path) -> dict:
    """Shape of an extracted dataset, from its meta/ folder: what you need to decide if it fits our setup."""
    info = json.loads((ds / "meta/info.json").read_text())
    feats = info.get("features", {})
    cams = {k.removeprefix("observation.images."): v.get("shape") for k, v in feats.items() if k.startswith("observation.images.")}
    tasks: list[str] = []
    tj = ds / "meta/tasks.jsonl"
    tp = ds / "meta/tasks.parquet"
    try:
        if tj.exists():
            tasks = [json.loads(line)["task"] for line in tj.read_text().splitlines() if line.strip()]
        elif tp.exists():
            import pyarrow.parquet as pq

            t = pq.read_table(tp).to_pandas()
            tasks = list(t["task"]) if "task" in t.columns else [str(i) for i in t.index]
    except Exception as e:  # tasks are informative only
        tasks = [f"<unreadable: {e}>"]
    return {
        "episodes": info.get("total_episodes"),
        "frames": info.get("total_frames"),
        "fps": info.get("fps"),
        "robot_type": info.get("robot_type"),
        "cameras": cams,
        "state_dim": (feats.get("observation.state") or {}).get("shape"),
        "action_dim": (feats.get("action") or {}).get("shape"),
        "tasks": tasks,
    }


def extract(prefix: str, seqs: list[str], out_root: Path, host: str, port: str) -> Path:
    final = out_root / safe_name(prefix)
    tmp_name = "." + final.name + ".tmp"
    tmp = out_root / tmp_name
    shutil.rmtree(tmp, ignore_errors=True)
    cmd = ["mosaicolabs.lerobot_extractor", *seqs, "--lerobot-path", str(out_root), "--name", tmp_name,
           "--host", host, "--port", port, "--log", "WARNING"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not (tmp / "meta/info.json").exists():
        shutil.rmtree(tmp, ignore_errors=True)
        raise RuntimeError(f"extractor exit {r.returncode}: {(r.stderr or r.stdout).strip()[-800:]}")
    old = out_root / ("." + final.name + ".old")
    shutil.rmtree(old, ignore_errors=True)
    if final.exists():
        final.rename(old)
    tmp.rename(final)
    shutil.rmtree(old, ignore_errors=True)
    return final


def write_index(out_root: Path, state: dict) -> None:
    rows = sorted(state["datasets"].items())
    (out_root / "pool_index.json").write_text(json.dumps(state["datasets"], indent=2))
    lines = ["# Pooled Mosaico datasets", "", f"Updated {dt.datetime.now():%Y-%m-%d %H:%M:%S}", "",
             "| dataset | team | episodes | frames | fps | cameras | state/action | tasks |",
             "|---|---|---|---|---|---|---|---|"]
    for prefix, d in rows:
        s = d.get("summary") or {}
        cams = ", ".join(f"{k} {v}" for k, v in (s.get("cameras") or {}).items())
        tasks = "; ".join(sorted(set(s.get("tasks") or [])))[:120]
        lines.append(f"| {d.get('folder', '-')} | {d.get('team') or '?'} | {s.get('episodes', '-')} | {s.get('frames', '-')} "
                     f"| {s.get('fps', '-')} | {cams or '-'} | {s.get('state_dim')}/{s.get('action_dim')} | {tasks} |")
    (out_root / "pool_index.md").write_text("\n".join(lines) + "\n")


def team_of(client: MosaicoClient, seq: str) -> str | None:
    try:
        h = client.sequence_handler(seq)
        return (h.user_metadata or {}).get("team") if h else None
    except Exception:
        return None


def poll(client: MosaicoClient, args, state: dict, last_seen: dict[str, list[str]]) -> dict[str, list[str]]:
    groups, other = group_sequences(client.list_sequences())
    log(f"{sum(map(len, groups.values()))} episodes in {len(groups)} datasets on Mosaico"
        + (f", {len(other)} sequences without _episode_ suffix (ignored)" if other else ""))
    changed = False
    for prefix, seqs in sorted(groups.items()):
        d = state["datasets"].setdefault(prefix, {})
        if d.get("team") is None:
            d["team"] = team_of(client, seqs[0]) or ""  # "" = no team metadata, don't ask again
        if any(prefix.startswith(t + "_") or d.get("team") == t for t in args.skip_team):
            continue
        if d.get("sequences") == seqs:
            continue  # already have exactly this
        if last_seen.get(prefix) != seqs:
            log(f"  {prefix}: {len(seqs)} episodes, waiting one poll for it to settle")
            continue
        if d.get("failed_for") == seqs and d.get("tries", 0) >= MAX_TRIES:
            continue
        log(f"  {prefix}: extracting {len(seqs)} episodes (had {len(d.get('sequences') or [])})")
        t0 = time.time()
        try:
            folder = extract(prefix, seqs, args.out, args.host, args.port)
            d.update(sequences=seqs, folder=folder.name, summary=summarise(folder),
                     extracted_at=dt.datetime.now().isoformat(timespec="seconds"), tries=0, failed_for=None)
            s = d["summary"]
            log(f"  {prefix}: done in {time.time() - t0:.0f} s -> outputs/{folder.name} "
                f"({s['episodes']} ep, {s['frames']} frames, cams {s['cameras']})")
        except Exception as e:
            d["tries"] = d.get("tries", 0) + 1 if d.get("failed_for") == seqs else 1
            d["failed_for"] = seqs
            log(f"  {prefix}: FAILED (try {d['tries']}/{MAX_TRIES}): {e}")
        changed = True
        state_path(args.out).write_text(json.dumps(state, indent=2))
    if changed or not (args.out / "pool_index.md").exists():
        write_index(args.out, state)
    return groups


def state_path(out: Path) -> Path:
    return out / ".harvest_state.json"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--interval", type=int, default=300, help="seconds between polls")
    ap.add_argument("--once", action="store_true", help="one pass; extracts settled-looking datasets immediately")
    ap.add_argument("--out", type=Path, default=Path("outputs"))
    ap.add_argument("--skip-team", action="append", default=[], help="team prefix to skip (repeatable)")
    ap.add_argument("--host", default=os.environ.get("MOSAICO_HOST", "172.31.37.219"))
    ap.add_argument("--port", default=os.environ.get("MOSAICO_PORT", "6726"))
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    sp = state_path(args.out)
    state = json.loads(sp.read_text()) if sp.exists() else {"datasets": {}}

    last_seen: dict[str, list[str]] = {}
    while True:
        try:
            with MosaicoClient.connect(args.host, int(args.port)) as client:
                if args.once:
                    # no second poll to wait for: treat what is there now as settled
                    last_seen = group_sequences(client.list_sequences())[0]
                last_seen = poll(client, args, state, last_seen)
        except Exception as e:
            log(f"poll failed: {e}")
        if args.once:
            return
        time.sleep(args.interval)


if __name__ == "__main__":
    sys.exit(main())
