"""Copy a single-task LeRobot dataset under a new task sentence, so every dataset of one figurine says the
same thing to SmolVLA (e.g. both bear sentences become "Put the bear in the box").

Data files are hard-linked, not copied (they don't hold the task text, only task_index), so this is instant
and takes no disk. Only meta/tasks.parquet and the per-episode `tasks` column are rewritten; every other
column and the files' schema metadata stay exactly as they were.

    uv run python scripts/retask_dataset.py outputs/pool_Fun-Cats-East_pick_polar_bear outputs/rt_pick_polar_bear \
        "Put the bear in the box"
"""

import os
import shutil
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

src, dst, task = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
if dst.exists():
    raise SystemExit(f"{dst} already exists")


def replace(t: pa.Table, name: str, values: list) -> pa.Table:
    i = t.schema.get_field_index(name)
    return t.set_column(i, t.schema.field(i), pa.array(values, type=t.schema.field(i).type))


tasks = pq.read_table(src / "meta/tasks.parquet")
if tasks.num_rows != 1:
    raise SystemExit(f"{src} has {tasks.num_rows} tasks; this script only handles single-task datasets")
old = tasks.column("task")[0].as_py()

shutil.copytree(src / "meta", dst / "meta")
shutil.copytree(src / "data", dst / "data", copy_function=os.link)

pq.write_table(replace(tasks, "task", [task]), dst / "meta/tasks.parquet")
for f in (dst / "meta/episodes").rglob("*.parquet"):
    ep = pq.read_table(f)
    pq.write_table(replace(ep, "tasks", [[task]] * ep.num_rows), f)

print(f"{src.name} -> {dst}: '{old}' -> '{task}'")
