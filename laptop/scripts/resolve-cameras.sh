#!/usr/bin/env bash
# Print the LeRobot CAMERAS dict with OpenCV indices looked up by camera NAME.
#
# Why: macOS renumbers cameras whenever USB re-enumerates (hub swap, cable glitch), so fixed indices break.
# OpenCV's AVFoundation backend numbers cameras by sorting them on their uniqueID (for USB cameras the ID
# encodes the USB location, so moving a cable reorders them). We reproduce that order from system_profiler.
# Note: ffmpeg's avfoundation list uses a DIFFERENT order, don't use it for indices.
#
# Override: set CAMERAS in .env to skip the lookup.
# Names (substring match, as shown by `system_profiler SPCameraDataType`):
#   WRIST_CAM_NAME (default Innomaker), FRONT_CAM_NAME (default C270)
# Frame sizes: WRIST_CAM_SIZE (default 640x360), FRONT_CAM_SIZE (default 320x240), as WIDTHxHEIGHT.
set -uo pipefail

if [[ -n "${CAMERAS:-}" ]]; then
    printf '%s' "$CAMERAS"
    exit 0
fi

system_profiler SPCameraDataType -json 2>/dev/null | /usr/bin/python3 -I -c '
import json, os, sys

cams = json.load(sys.stdin).get("SPCameraDataType", [])
ordered = sorted(cams, key=lambda c: c.get("spcamera_unique-id", ""))
names = [c.get("_name", "?") for c in ordered]

def index_of(sub):
    hits = [i for i, n in enumerate(names) if sub.lower() in n.lower()]
    return hits[0] if hits else None

wrist_name = os.environ.get("WRIST_CAM_NAME", "Innomaker")
front_name = os.environ.get("FRONT_CAM_NAME", "C270")
wrist, front = index_of(wrist_name), index_of(front_name)

if wrist is None or front is None:
    sys.stderr.write(
        f"resolve-cameras: camera not found (wrist {wrist_name!r} -> {wrist}, front {front_name!r} -> {front})\n"
        f"cameras in OpenCV order: {names}\n"
    )
    sys.exit(1)

# Small frames keep datasets light (PNG frames upload slowly over venue wifi). Tested 28 Nov:
# the Innomaker wrist cam only delivers its native modes (smallest 640x360; 320x240 is refused),
# the C270 front cam does 320x240 at 30 fps. Together: half the data of 640x480 on both.
# Recording and rollout MUST use the same sizes: never change them between a dataset and its policy.
def size(var, default):
    w, h = os.environ.get(var, default).lower().split("x")
    # warmup_s: LeRobot waits this long for the first frame of a camera (default 1 s); the Innomaker sometimes
    # needs longer right after another program released it, and then recording aborts before it starts.
    return f"width: {int(w)}, height: {int(h)}, fps: 30, warmup_s: 3"

wrist_fmt = size("WRIST_CAM_SIZE", "640x360")
front_fmt = size("FRONT_CAM_SIZE", "320x240")
print(
    f"{{ wrist: {{type: opencv, index_or_path: {wrist}, {wrist_fmt}}}, "
    f"front: {{type: opencv, index_or_path: {front}, {front_fmt}}} }}",
    end="",
)
'
