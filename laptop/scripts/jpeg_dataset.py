"""Copy a LeRobot image dataset with its PNG frames re-encoded as JPEG, ~4.5x smaller to upload.

`just record` stores every camera frame as a PNG inside the parquet files (Mosaico can't read MP4),
which makes the venue-wifi upload very slow. JPEG at quality 95 is visually lossless for training.
LeRobot and the Mosaico injector decode frames with PIL, which reads JPEG and PNG alike, so the
copy is a drop-in replacement: same schema, same rows, same meta/.

    python scripts/jpeg_dataset.py ~/mosaico-data/pick_bear ~/mosaico-data-jpg/pick_bear
"""

from __future__ import annotations

import io
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from PIL import Image

QUALITY = 95


def to_jpeg(cell: dict | None) -> dict | None:
    if not cell or not cell.get("bytes"):
        return cell
    im = Image.open(io.BytesIO(cell["bytes"]))
    if im.format == "JPEG":
        return cell
    out = io.BytesIO()
    im.convert("RGB").save(out, "JPEG", quality=QUALITY)
    return {"bytes": out.getvalue(), "path": cell.get("path")}


def convert_file(src: Path, dst: Path) -> tuple[str, int, int]:
    t = pq.read_table(src)
    cols = []
    for name in t.column_names:
        col = t.column(name)
        if pa.types.is_struct(col.type) and {f.name for f in col.type} >= {"bytes", "path"}:
            col = pa.array([to_jpeg(c) for c in col.to_pylist()], type=col.type)
        cols.append(col)
    dst.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_arrays(cols, schema=t.schema), dst)
    return src.name, src.stat().st_size, dst.stat().st_size


def main() -> None:
    src, dst = Path(sys.argv[1]).expanduser(), Path(sys.argv[2]).expanduser()
    if dst.exists():
        sys.exit(f"{dst} already exists")
    shutil.copytree(src / "meta", dst / "meta")
    files = sorted((src / "data").rglob("*.parquet"))
    total_in = total_out = 0
    with ProcessPoolExecutor() as ex:
        for name, a, b in ex.map(convert_file, files, [dst / f.relative_to(src) for f in files]):
            total_in += a
            total_out += b
            print(f"{name}: {a / 1e6:.0f} MB -> {b / 1e6:.0f} MB", flush=True)
    print(f"{src.name}: {total_in / 1e9:.2f} GB -> {total_out / 1e9:.2f} GB")


if __name__ == "__main__":
    main()
