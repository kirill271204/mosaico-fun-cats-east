"""Copy another team's LeRobot dataset so it matches ours exactly, so the two can be merged for training.

Other teams name their cameras differently (e.g. `top` for the static one), record at other frame sizes,
and may mount the wrist camera the other way up. LeRobot only merges datasets whose features, fps and
robot_type are identical, so this rewrites a copy of <src> to match <template> (one of our datasets):

  * renames image features (--rename top=front)
  * rotates frames of a camera (--rotate wrist=180)
  * resizes every frame to the template's size for that camera, stored as JPEG (q95)
  * takes the template's features, column order, parquet schema and robot_type
  * renames the per-episode and global stats to match (image stats are not used by SmolVLA)

Episodes, frames, actions, states and tasks are untouched.

    uv run python scripts/conform_dataset.py outputs/pool_revived_t1_box outputs/cf_revived_t1_box \
        --template outputs/pick_bear --rename top=front --rotate wrist=180
"""

from __future__ import annotations

import argparse
import io
import json
import shutil
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from PIL import Image

IMG = "observation.images."
QUALITY = 95
BATCH = 256  # frames converted at a time


def kv(pairs: list[str]) -> dict[str, str]:
    return dict(p.split("=", 1) for p in pairs)


def convert_image(cell: dict, size_wh: tuple[int, int], rotate: int) -> dict:
    im = Image.open(io.BytesIO(cell["bytes"])).convert("RGB")
    if rotate:
        im = im.rotate(rotate, expand=True)
    if im.size != size_wh:
        im = im.resize(size_wh, Image.Resampling.BILINEAR)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=QUALITY)
    return {"bytes": out.getvalue(), "path": None}


def convert_file(src: Path, dst: Path, schema: pa.Schema, rename: dict[str, str], rotate: dict[str, int],
                 sizes: dict[str, tuple[int, int]]) -> int:
    # Stream in batches: other teams' parquet files can be several GB (lost-in-actuation: 7.7 GB in one
    # file), and loading one whole would run the cloud box out of RAM next to a training run.
    dst.parent.mkdir(parents=True, exist_ok=True)
    rows = 0
    with pq.ParquetWriter(dst, schema) as writer:
        for batch in pq.ParquetFile(src).iter_batches(batch_size=BATCH):
            t = pa.Table.from_batches([batch])
            t = t.rename_columns([IMG + rename.get(c[len(IMG):], c[len(IMG):]) if c.startswith(IMG) else c
                                  for c in t.column_names])
            cols = []
            for field in schema:
                col = t.column(field.name)
                if field.name.startswith(IMG):
                    cam = field.name[len(IMG):]
                    col = pa.array([convert_image(c, sizes[cam], rotate.get(cam, 0)) for c in col.to_pylist()],
                                   type=field.type)
                cols.append(col.cast(field.type) if col.type != field.type else col)
            writer.write_table(pa.Table.from_arrays(cols, schema=schema))
            rows += t.num_rows
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", type=Path)
    ap.add_argument("dst", type=Path)
    ap.add_argument("--template", type=Path, required=True, help="one of our datasets: the target format")
    ap.add_argument("--rename", nargs="*", default=[], help="camera renames, e.g. top=front")
    ap.add_argument("--rotate", nargs="*", default=[], help="camera rotations in degrees CCW, e.g. wrist=180")
    a = ap.parse_args()
    rename = kv(a.rename)
    rotate = {k: int(v) for k, v in kv(a.rotate).items()}
    if a.dst.exists():
        raise SystemExit(f"{a.dst} already exists")

    tinfo = json.loads((a.template / "meta/info.json").read_text())
    sinfo = json.loads((a.src / "meta/info.json").read_text())
    tfeat = tinfo["features"]
    renamed = {(IMG + rename.get(k[len(IMG):], k[len(IMG):]) if k.startswith(IMG) else k) for k in sinfo["features"]}
    if renamed != set(tfeat):
        raise SystemExit(f"features don't match the template after renaming: {sorted(renamed ^ set(tfeat))}")
    if sinfo["fps"] != tinfo["fps"]:
        raise SystemExit(f"fps {sinfo['fps']} != template {tinfo['fps']}")
    sizes = {k[len(IMG):]: (v["shape"][1], v["shape"][0]) for k, v in tfeat.items() if k.startswith(IMG)}
    schema = pq.read_schema(next((a.template / "data").rglob("*.parquet")))

    # meta: same files, with the template's features and the stats keys renamed
    shutil.copytree(a.src / "meta", a.dst / "meta")
    sinfo.update(features=tfeat, robot_type=tinfo["robot_type"])
    (a.dst / "meta/info.json").write_text(json.dumps(sinfo, indent=4))

    def new_key(k: str) -> str:
        for old, new in rename.items():
            k = k.replace(IMG + old + "/", IMG + new + "/")
            if k == IMG + old:
                k = IMG + new
        return k

    stats = json.loads((a.dst / "meta/stats.json").read_text())
    (a.dst / "meta/stats.json").write_text(json.dumps({new_key(k): v for k, v in stats.items()}, indent=4))
    for f in (a.dst / "meta/episodes").rglob("*.parquet"):
        t = pq.read_table(f)
        pq.write_table(t.rename_columns([new_key(c) for c in t.column_names]), f)

    files = sorted((a.src / "data").rglob("*.parquet"))
    job = partial(convert_file, schema=schema, rename=rename, rotate=rotate, sizes=sizes)
    with ProcessPoolExecutor() as ex:
        frames = sum(ex.map(job, files, [a.dst / f.relative_to(a.src) for f in files]))
    if frames != sinfo["total_frames"]:
        raise SystemExit(f"wrote {frames} frames, info.json says {sinfo['total_frames']}")
    print(f"{a.src.name} -> {a.dst}: {sinfo['total_episodes']} episodes, {frames} frames, cams {sizes}")


if __name__ == "__main__":
    main()
