"""Merge LeRobot datasets (same features, fps and robot_type) into one, for training on all of them.

Datasets from other teams must first be made identical to ours with scripts/conform_dataset.py.

    uv run python scripts/merge_datasets.py outputs/pick_all outputs/pick_bear outputs/pick_snowman outputs/cf_revived_t1_box
"""

import sys
from pathlib import Path

from lerobot.datasets.dataset_tools import aggregate_datasets
from lerobot.datasets.lerobot_dataset import LeRobotDatasetMetadata

out, *srcs = map(Path, sys.argv[1:])
if out.exists():
    raise SystemExit(f"{out} already exists")
aggregate_datasets(repo_ids=[f"local/{s.name}" for s in srcs], roots=srcs,
                   aggr_repo_id=f"local/{out.name}", aggr_root=out)
m = LeRobotDatasetMetadata(f"local/{out.name}", root=out)
print(f"{out}: {m.total_episodes} episodes, {m.total_frames} frames, tasks {sorted(m.tasks.index)}")
