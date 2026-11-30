"""Find where the front camera is, in the twin's coordinates, from a recording. No markers, no extra setup.

The gripper's fixed jaw has a dark green tip that is easy to find in the front image. For frames where the
gripper is still and touching the table, its pixel is paired with its table position from forward kinematics,
and a homography (RANSAC) maps image pixels to the table plane. Saved to sim/front_camera.json, which twin.py
uses to put the objects the camera sees onto the twin's table. (A full camera pose was tried: the points are
too flat and too close together to pin down the camera's distance.)

    python sim/camera_cal.py ~/mosaico-data/bear_horizontal

Re-run it whenever the front camera is moved.
"""

from __future__ import annotations

import argparse
import glob
import io
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pyarrow.parquet as pq
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import twin  # noqa: E402

OUT = Path(__file__).resolve().parent / "front_camera.json"
JAW_TIP = np.array([-0.0095, -0.0002, -0.100])  # fixed jaw tip (green tape) in the gripper body frame


def find_tip(bgr: np.ndarray) -> tuple[float, float] | None:
    """Pixel of the green jaw tip, or None. Dark cables also read as 'green' in HSV, so brightness is bounded."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    m = ((hsv[..., 0] > 35) & (hsv[..., 0] < 90) & (hsv[..., 1] > 100) & (hsv[..., 1] < 210)
         & (hsv[..., 2] > 45) & (hsv[..., 2] < 140)).astype(np.uint8)
    n, _, stats, cent = cv2.connectedComponentsWithStats(m)
    blobs = [(stats[i, 4], cent[i]) for i in range(1, n) if 15 <= stats[i, 4] <= 400]
    if not blobs:
        return None
    area, c = max(blobs, key=lambda b: b[0])
    return float(c[0]), float(c[1])


def jaw_tip_world(t: twin.Twin, state) -> np.ndarray:
    import mujoco

    d = t.data
    d.qpos[t.q_real] = twin.lerobot_to_qpos(state)
    mujoco.mj_kinematics(t.model, d)
    b = t.model.body("gripper").id
    return d.xpos[b] + d.xmat[b].reshape(3, 3) @ JAW_TIP


def collect(ds: Path, t: twin.Twin, max_height: float, max_speed: float):
    """(table x, y, pixel u, v) for frames where the jaw tip is close to the table and nearly still.

    Still frames only: the camera image lags the joint reading a little, which smears moving frames."""
    rows = []
    for f in sorted(glob.glob(str(ds / "data" / "*" / "*.parquet"))):
        try:
            tab = pq.read_table(f, columns=["observation.state", "observation.images.front", "episode_index"])
        except Exception:  # file still being written by `just record`
            continue
        states = np.array(tab["observation.state"].to_pylist())
        ep = np.array(tab["episode_index"])
        tips = np.array([jaw_tip_world(t, s) for s in states])
        for k in range(2, len(states) - 2):
            if ep[k - 2] != ep[k + 2] or tips[k, 2] > twin.DESK_Z + max_height:
                continue
            if np.linalg.norm(tips[k + 2] - tips[k - 2]) / (4 / 30) > max_speed:
                continue
            img = cv2.cvtColor(np.array(Image.open(io.BytesIO(tab["observation.images.front"][k].as_py()["bytes"])).convert("RGB")),
                               cv2.COLOR_RGB2BGR)
            px = find_tip(img)
            if px is not None and px[0] < img.shape[1] - 25:  # a green object sits at the right edge of our view
                rows.append((tips[k, 0], tips[k, 1], px[0], px[1]))
    return np.array(rows), img.shape[:2]


def fit(rows: np.ndarray, shape) -> dict:
    """Homography from image pixels to table (x, y) in metres; objects lie on the table, so that is enough."""
    if len(rows) < 30:
        sys.exit(f"only {len(rows)} usable frames: need the gripper near the table in view of the front camera")
    H, inl = cv2.findHomography(rows[:, 2:4], rows[:, 0:2], cv2.RANSAC, 0.008)
    inl = inl.ravel().astype(bool)
    pred = cv2.perspectiveTransform(rows[:, 2:4].reshape(-1, 1, 2), H)[:, 0]
    err = np.linalg.norm(pred - rows[:, 0:2], axis=1)
    return {"width": int(shape[1]), "height": int(shape[0]), "pixel_to_table": H.tolist(),
            "median_error_mm": round(1000 * float(np.median(err[inl])), 1), "inliers": int(inl.sum()), "pairs": len(rows)}


def pixel_to_table(cam: dict, uv) -> np.ndarray:
    H = np.array(cam["pixel_to_table"])
    return cv2.perspectiveTransform(np.asarray(uv, np.float64).reshape(-1, 1, 2), H)[:, 0]


def table_to_pixel(cam: dict, xy) -> np.ndarray:
    H = np.linalg.inv(np.array(cam["pixel_to_table"]))
    return cv2.perspectiveTransform(np.asarray(xy, np.float64).reshape(-1, 1, 2), H)[:, 0]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("dataset", type=Path)
    p.add_argument("--max-height", type=float, default=0.03, help="jaw tip at most this far above the table (m)")
    p.add_argument("--max-speed", type=float, default=0.03, help="jaw tip at most this fast (m/s)")
    a = p.parse_args()
    t = twin.Twin(ghost=False)
    rows, shape = collect(a.dataset.expanduser(), t, a.max_height, a.max_speed)
    cam = fit(rows, shape)
    cam["source"] = str(a.dataset)
    OUT.write_text(json.dumps(cam, indent=2))
    print(f"{cam['pairs']} jaw-tip frames, {cam['inliers']} agree; table error median {cam['median_error_mm']} mm -> {OUT}")


if __name__ == "__main__":
    main()
