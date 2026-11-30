"""Export the joint trajectory of one Mosaico episode for the laptop's digital twin (laptop/sim/twin.py). Read only.

Reads only the /timeseries topic (state, action, task), not the camera images, so it takes a second.

    uv run python scripts/sim_export.py Fun-Cats-East_push_tower_episode_000036 -o /tmp/ep.npz
    uv run python scripts/sim_export.py "Fun-Cats-East_push_tower_*" --pick last -o /tmp/ep.npz
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import random

import numpy as np
from mosaicolabs import MosaicoClient


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("sequence", help="sequence name, or a glob over sequence names")
    p.add_argument("--pick", choices=["first", "last", "random"], default="last", help="which match of a glob")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--host", default=os.environ.get("MOSAICO_HOST", "localhost"))
    p.add_argument("--port", type=int, default=int(os.environ.get("MOSAICO_PORT", "6726")))
    a = p.parse_args()

    with MosaicoClient.connect(a.host, a.port) as client:
        name = a.sequence
        if any(c in name for c in "*?["):
            hits = sorted(n for n in client.list_sequences() if fnmatch.fnmatch(n, name))
            if not hits:
                raise SystemExit(f"no sequence matches {name}")
            name = {"first": hits[0], "last": hits[-1], "random": random.choice(hits)}[a.pick]
        h = client.sequence_handler(name)
        if h is None:
            raise SystemExit(f"no sequence {name}")
        md = h.user_metadata or {}
        info = (md.get("_lerobot_") or {}).get("info") or {}
        state, action, ts, task = [], [], [], ""
        for _topic, msg in h.get_data_streamer(topics=["/timeseries"]):
            raw = msg.data.raw_data
            state.append(raw["observation"]["state"])
            action.append(raw["action"])
            ts.append(msg.timestamp_ns)
            task = raw.get("task", task)
        h.close()

    meta = {"sequence": name, "team": md.get("team", ""), "dataset": md.get("dataset", ""), "task": task,
            "fps": info.get("fps", 30), "frames": len(state)}
    np.savez(a.out, state=np.asarray(state, np.float32), action=np.asarray(action, np.float32),
             timestamp_ns=np.asarray(ts, np.int64), meta=json.dumps(meta))
    print(json.dumps(meta))


if __name__ == "__main__":
    main()
