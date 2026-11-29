"""Build the judges' screen layers from the scene images, in orchestrator/ui/assets/.

1. Twinkle masks: the fairy-light bulbs of scenes 1 and 2, as three alpha masks per scene
   (split round-robin so the page can make them twinkle out of phase).
2. Talking jaw: every claw_jaw_tN_green.png (the jaw alone on flat #00FF00) becomes
   claw_jaw_tN.png with a transparent background. The page uses it, with
   scene_taskN_clean.jpg, as soon as both files exist.

Re-run after replacing any image:  python scripts/make_ui_assets.py  (pillow, numpy, scipy)
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage

ASSETS = Path(__file__).resolve().parent.parent / "orchestrator" / "ui" / "assets"
# (scene, band top, band bottom, band right edge in px where the lights hang, min sat, min value)
# Scene 3 has none: its tree lights cannot be told apart from the arm and gifts by colour.
SCENES = [(1, 120, 200, 1010, 110, 170), (2, 40, 110, 1030, 110, 170)]

for n, y0, y1, x1, smin, vmin in SCENES:
    hsv = np.asarray(Image.open(ASSETS / f"scene_task{n}.jpg").convert("HSV")).astype(int)
    m = (hsv[..., 1] > smin) & (hsv[..., 2] > vmin)
    m[:y0], m[y1:], m[:, x1:] = False, False, False
    lab, count = ndimage.label(m)
    sizes = ndimage.sum(m, lab, range(1, count + 1))
    xs = [c[1] for c in ndimage.center_of_mass(m, lab, range(1, count + 1))]
    keep = [i + 1 for i, z in enumerate(sizes) if 6 <= z <= 500]
    order = sorted(keep, key=lambda k: xs[k - 1])
    for g in range(3):
        mask = np.isin(lab, order[g::3])
        img = Image.fromarray((mask * 255).astype("uint8")).filter(ImageFilter.MaxFilter(9))
        alpha = img.filter(ImageFilter.GaussianBlur(4))
        rgba = Image.new("RGBA", alpha.size, (255, 255, 255, 0))
        rgba.putalpha(alpha)  # CSS masks read the alpha channel
        rgba.save(ASSETS / f"lights_t{n}_{g}.png")
    print(f"scene {n}: {len(keep)} lights")

for green in sorted(ASSETS.glob("claw_jaw_t*_green.png")):
    rgb = np.asarray(Image.open(green).convert("RGB")).astype(int)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    keyed = (g > 140) & (g > r + 60) & (g > b + 60)
    alpha = Image.fromarray(np.where(keyed, 0, 255).astype("uint8")).filter(ImageFilter.MinFilter(3))
    alpha = alpha.filter(ImageFilter.GaussianBlur(0.8))
    rgb[..., 1] = np.minimum(g, np.maximum(r, b) + 10)  # remove the green fringe on the edges
    out = Image.fromarray(rgb.astype("uint8")).convert("RGBA")
    out.putalpha(alpha)
    target = green.with_name(green.name.replace("_green", ""))
    out.save(target)
    print(f"{green.name} -> {target.name}")
