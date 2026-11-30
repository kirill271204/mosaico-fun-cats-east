"""Build the judges' screen layers from the scene images, in orchestrator/ui/assets/.

1. Twinkle masks: the fairy-light bulbs of scenes 1 and 2, as three alpha masks per scene
   (split round-robin so the page can make them twinkle out of phase).
2. Talking jaw from Nano Banana (preferred): ui/nano_banana/nano_clean_tN.png is the scene with
   the magenta-marked jaw of input_tN.png painted out. Only the marked zone is taken from it,
   so the rest stays the original; the jaw is cut from the ORIGINAL pixels that differ from it.
   Writes scene_taskN_clean.jpg and claw_jaw_tN.png; see ui/nano_banana/PROMPTS.md.
3. Talking jaw from a green screen (fallback): claw_jaw_tN_green.png (the jaw alone on flat
   #00FF00) becomes claw_jaw_tN.png. The page uses the jaw as soon as both files exist.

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

NANO = ASSETS.parent / "nano_banana"
# Hinge of the lower jaw in px, the same points as SCENES in ui/index.html. The round hub around
# it never moves, so it always comes from the original, never from the clean plate or the jaw.
HUBS = {1: (510, 385), 2: (504, 394), 3: (518, 292)}
HUB_R = 26
yy, xx = np.mgrid[0:896, 0:1200]
for n in (1, 2, 3):
    clean = next(iter(sorted(NANO.glob(f"nano_clean_t{n}.*"))), None)
    if clean is None:
        continue
    orig = Image.open(ASSETS / f"scene_task{n}.jpg").convert("RGB")
    marked = np.asarray(Image.open(NANO / f"input_t{n}.png").convert("RGB")).astype(int)
    zone = (marked[..., 0] > 230) & (marked[..., 1] < 40) & (marked[..., 2] > 230)
    hx, hy = HUBS[n]
    off_hub = (xx - hx) ** 2 + (yy - hy) ** 2 > HUB_R ** 2
    zone &= off_hub
    zone_img = Image.fromarray((zone * 255).astype("uint8"))
    nano = Image.open(clean).convert("RGB").resize(orig.size, Image.LANCZOS)
    # the clean plate: the original everywhere, Nano Banana only inside the (feathered) zone
    soft = zone_img.filter(ImageFilter.MaxFilter(7)).filter(ImageFilter.GaussianBlur(3))
    soft = Image.fromarray((np.asarray(soft) * off_hub).astype("uint8"))  # feathering must not reach the hub
    plate = Image.composite(nano, orig, soft)
    plate.save(ASSETS / f"scene_task{n}_clean.jpg", quality=92)
    # the jaw: original pixels inside the zone that Nano Banana painted differently
    diff = np.abs(np.asarray(orig).astype(int) - np.asarray(plate).astype(int)).sum(2) > 60
    jaw = ndimage.binary_closing(diff & zone, iterations=3)
    jaw = ndimage.binary_fill_holes(jaw)
    lab, count = ndimage.label(jaw)
    if count:
        sizes = ndimage.sum(jaw, lab, range(1, count + 1))
        jaw = lab == (int(np.argmax(sizes)) + 1)
    alpha = Image.fromarray((jaw * 255).astype("uint8")).filter(ImageFilter.GaussianBlur(0.7))
    sprite = orig.convert("RGBA")
    sprite.putalpha(alpha)
    sprite.save(ASSETS / f"claw_jaw_t{n}.png")
    print(f"{clean.name} -> scene_task{n}_clean.jpg + claw_jaw_t{n}.png ({int(jaw.sum())} px of jaw)")
