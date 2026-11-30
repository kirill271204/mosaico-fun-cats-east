"""Look at the finished cube tower and say what was actually built.

The cube task is the one task with a visually checkable goal state: the cubes are
different colours, so the result is machine-readable in a way "did the toy land in
the box" is not. That makes the camera a better sensor here than the gripper, and it
makes "match" real evidence of success rather than merely the expected end state --
the opposite of the one-directional trust in grasp.py.

What it does: grab one frame from the front camera, threshold each configured colour
in HSV, take the largest blob per colour, and sort them by height in the image. That
gives the stack bottom-to-top. It also checks the blobs line up vertically, so three
cubes in a row on the table are not reported as a tower.

Tuning is expected, not optional: HSV ranges depend on the venue's lighting. Run
`just colours` under the judging-station lights, read the areas it reports, and adjust
`[stack.colours]` in skills.toml. It writes an annotated frame to outputs/vision/ so
you can see what it saw.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field

from .config import LAPTOP_DIR, StackConfig, setting

STACKED, NOT_STACKED, TOO_FEW, NO_FRAME, DISABLED = (
    "stacked", "not_stacked", "too_few", "no_frame", "disabled")


@dataclass
class Blob:
    colour: str
    cx: int
    cy: int
    area: int


@dataclass
class StackReading:
    verdict: str
    order: list[str] = field(default_factory=list)   # bottom to top
    blobs: list[Blob] = field(default_factory=list)
    detail: str = ""
    debug_image: str | None = None


# ----------------------------------------------------------------- camera access
def front_camera_index(name: str = "front") -> tuple[int, int, int] | None:
    """(index, width, height) for one camera in scripts/resolve-cameras.sh's output.

    Reuses that script rather than reimplementing it, because it encodes the macOS
    camera-ordering rule and the frame sizes the datasets were recorded at.
    """
    script = LAPTOP_DIR / "scripts" / "resolve-cameras.sh"
    env = {"WRIST_CAM_NAME": setting("WRIST_CAM_NAME", "Innomaker"),
           "FRONT_CAM_NAME": setting("FRONT_CAM_NAME", "C270"),
           "WRIST_CAM_SIZE": setting("WRIST_CAM_SIZE", "640x360"),
           "FRONT_CAM_SIZE": setting("FRONT_CAM_SIZE", "320x240"),
           "PATH": setting("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")}
    if cams := setting("CAMERAS"):
        env["CAMERAS"] = cams
    try:
        proc = subprocess.run([str(script)], capture_output=True, text=True,
                              env=env, cwd=LAPTOP_DIR, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None
    if proc.returncode != 0:
        return None
    m = re.search(
        rf"{re.escape(name)}:\s*\{{[^}}]*index_or_path:\s*(\d+)[^}}]*width:\s*(\d+)"
        rf"[^}}]*height:\s*(\d+)", proc.stdout)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def grab_frame(cfg: StackConfig):
    """One RGB frame from the configured camera, or (None, reason).

    Opens and closes the camera for this single read: the rollout process owns it
    during a skill, so holding it open here would make the next skill fail to start.
    """
    from lerobot.cameras.opencv import OpenCVCamera, OpenCVCameraConfig

    found = front_camera_index(cfg.camera)
    if found is None:
        return None, f"could not resolve the {cfg.camera!r} camera"
    index, width, height = found
    cam = None
    try:
        cam = OpenCVCamera(OpenCVCameraConfig(
            index_or_path=index, width=width, height=height, fps=30))
        cam.connect(warmup=True)
        return cam.read(), ""
    except Exception as exc:
        return None, f"could not read the {cfg.camera!r} camera: {exc!r}"
    finally:
        if cam is not None:
            try:
                cam.disconnect()
            except Exception:  # nosec B110
                pass


# ----------------------------------------------------------------- detection
def find_blobs(frame_rgb, cfg: StackConfig) -> list[Blob]:
    """Largest blob per configured colour, as image coordinates."""
    import cv2
    import numpy as np

    hsv = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2HSV)
    kernel = np.ones((5, 5), np.uint8)
    blobs: list[Blob] = []
    for colour, ranges in cfg.colours.items():
        mask = np.zeros(hsv.shape[:2], np.uint8)
        for h_lo, s_lo, v_lo, h_hi, s_hi, v_hi in ranges:
            mask |= cv2.inRange(hsv, np.array([h_lo, s_lo, v_lo], np.uint8),
                                np.array([h_hi, s_hi, v_hi], np.uint8))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            continue
        biggest = max(contours, key=cv2.contourArea)
        area = int(cv2.contourArea(biggest))
        if area < cfg.min_blob_px:
            continue
        m = cv2.moments(biggest)
        if m["m00"] == 0:
            continue
        blobs.append(Blob(colour, int(m["m10"] / m["m00"]), int(m["m01"] / m["m00"]), area))
    return blobs


def read_stack(cfg: StackConfig, frame_rgb=None, save_debug: bool = False) -> StackReading:
    """What is on the table, bottom to top."""
    if not cfg.enabled:
        return StackReading(DISABLED, detail=(
            "stack checking is off: set enabled = true under [stack] in skills.toml "
            "and tune the colours with `just colours`"))
    if frame_rgb is None:
        frame_rgb, err = grab_frame(cfg)
        if frame_rgb is None:
            return StackReading(NO_FRAME, detail=err)

    blobs = find_blobs(frame_rgb, cfg)
    debug = _save_debug(frame_rgb, blobs) if save_debug else None

    if len(blobs) < cfg.expected_cubes:
        return StackReading(TOO_FEW, [], blobs, debug_image=debug, detail=(
            f"found {len(blobs)} of {cfg.expected_cubes} cubes "
            f"({', '.join(b.colour for b in blobs) or 'none'})"))

    # image y grows downward, so the largest cy is the lowest cube
    ordered = sorted(blobs, key=lambda b: -b.cy)
    xs = sorted(b.cx for b in ordered)
    median_x = xs[len(xs) // 2]
    strays = [b.colour for b in ordered if abs(b.cx - median_x) > cfg.align_tolerance_px]
    if strays:
        return StackReading(NOT_STACKED, [b.colour for b in ordered], ordered,
                            debug_image=debug, detail=(
            f"{', '.join(strays)} not lined up with the others "
            f"(more than {cfg.align_tolerance_px}px off centre): a row, not a tower"))

    return StackReading(STACKED, [b.colour for b in ordered], ordered, debug_image=debug,
                        detail=", ".join(f"{b.colour}@y{b.cy}" for b in ordered))


def _save_debug(frame_rgb, blobs: list[Blob]) -> str | None:
    """Annotated frame, so tuning HSV ranges is looking rather than guessing."""
    import cv2

    try:
        out = LAPTOP_DIR / "outputs" / "vision"
        out.mkdir(parents=True, exist_ok=True)
        img = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2BGR)
        for i, b in enumerate(sorted(blobs, key=lambda b: -b.cy), 1):
            cv2.circle(img, (b.cx, b.cy), 8, (255, 255, 255), 2)
            cv2.putText(img, f"{i} {b.colour} {b.area}px", (b.cx + 12, b.cy),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1)
        path = out / "last_stack.png"
        cv2.imwrite(str(path), img)
        return str(path)
    except Exception:
        return None


# ----------------------------------------------------------------- grading
def compare(reading: StackReading, expected: list[str] | None) -> tuple[str | None, str]:
    """(journal outcome, spoken line).

    Unlike the gripper, a visual match here IS proof the task was done: the right
    colours, stacked, in the right order is the goal state. So this grades successes
    as well as failures -- but only when an expected order was actually given.
    """
    def listing(colours: list[str]) -> str:
        return ", then ".join(colours)

    if reading.verdict == DISABLED:
        return None, ""
    if reading.verdict == NO_FRAME:
        return None, "I cannot see the table right now, so I cannot check my work."
    if reading.verdict == TOO_FEW:
        return None, (f"I can only make out {len(reading.blobs)} cubes, so I cannot "
                      "tell you what I built.")
    if reading.verdict == NOT_STACKED:
        # The bottom-to-top order is meaningless for cubes side by side, so name the
        # colours without implying an order they do not have.
        seen = sorted(b.colour for b in reading.blobs)
        names = (", ".join(seen[:-1]) + " and " + seen[-1]) if len(seen) > 1 else seen[0]
        return ("failure" if expected else None), (
            f"I can see {names} on the table, but they are not stacked in a tower.")

    built = listing(reading.order)
    if not expected:
        return None, f"I built {built}, bottom to top."

    want = [c.strip().lower() for c in expected if c.strip()]
    if want == reading.order:
        return "success", f"I built {built}, exactly as you asked."

    if sorted(want) != sorted(reading.order):
        return "failure", (f"I built {built}, but you asked for {listing(want)}, "
                           "which is not the same set of cubes.")
    wrong = next(i for i, (a, b) in enumerate(zip(want, reading.order)) if a != b)
    place = ["bottom", "second", "third", "fourth", "fifth"][min(wrong, 4)]
    return "failure", (f"I built {built}. You asked for {listing(want)}, so the {place} "
                       f"cube should be {want[wrong]} but it is {reading.order[wrong]}.")
