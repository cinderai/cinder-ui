import json
import math
import random
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HOOD_TOP = 700
BLEND_FROM = 770
BLEND_TO = 815
DARK_LIMIT = 0.40
PANEL_V = 0.52

OUTFITS = {
    "hoodie": None,
    "midnight": dict(hood=((2, 2, 4), (24, 24, 30), (78, 78, 90)), panel=((70, 70, 82), (214, 214, 224))),
    "wine": dict(hood=((18, 2, 6), (96, 20, 38), (190, 70, 92)), panel=((120, 96, 104), (240, 232, 234))),
    "forest": dict(hood=((2, 10, 6), (28, 70, 48), (110, 164, 124)), panel=((112, 130, 120), (238, 240, 232))),
    "pajamas": dict(hood=((46, 34, 74), (150, 124, 204), (238, 214, 255)), panel=((176, 160, 214), (252, 246, 255)), stars=True),
    "sweater": dict(hood=((40, 30, 22), (176, 140, 104), (250, 232, 202)), panel=((190, 168, 140), (255, 248, 232)), knit=True),
}

TITLES = {
    "hoodie": "her usual dark hoodie",
    "midnight": "black hoodie",
    "wine": "wine red hoodie",
    "forest": "forest green hoodie",
    "pajamas": "lavender pajamas with stars",
    "sweater": "cream knit sweater",
}


def hsv_v(rgb):
    return rgb.max(axis=2) / 255.0


SEEDS = [(120, 950), (780, 950), (230, 785), (250, 790), (650, 790), (620, 800), (450, 860), (360, 830), (300, 800), (560, 840), (450, 850), (410, 1000), (492, 1000), (330, 1000), (560, 1000)]
HAIR_SEEDS = [(250, 690), (700, 690)]


def fill(free, seeds):
    layer = Image.fromarray((free * 255).astype(np.uint8))
    out = np.zeros(free.shape, bool)
    for seed in seeds:
        if layer.getpixel(seed) != 255:
            continue
        t = layer.copy()
        ImageDraw.floodfill(t, seed, 128)
        out |= np.asarray(t) == 128
    return out


def grow(mask, size):
    return np.asarray(Image.fromarray((mask * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(size))) > 0


def cloth_masks(im, atlas):
    arr = np.asarray(im).astype(np.float32)
    rgb = arr[..., :3]
    alpha = arr[..., 3] / 255.0
    v = hsv_v(rgb)
    ys = np.arange(v.shape[0])[:, None] * np.ones((1, v.shape[1]))
    solid = alpha > 0.5
    wall = grow((v < 0.16) & solid, 3)
    free = solid & ~wall
    cloth = fill(free, SEEDS)
    hair = fill(free, HAIR_SEEDS)
    cloth = grow(cloth, 5) & ~hair & (ys >= HOOD_TOP)
    soft = np.asarray(Image.fromarray((cloth * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.8))).astype(np.float32) / 255.0
    soft *= alpha
    panel_w = np.clip((v - PANEL_V) / 0.08, 0, 1)
    return soft * (1 - panel_w), soft * panel_w, v, ys


def ramp(t, stops):
    a, b, c = (np.array(s, np.float32) for s in stops)
    t = np.clip(t, 0, 1)[..., None]
    lo = a + (b - a) * np.clip(t * 2, 0, 1)
    hi = b + (c - b) * np.clip(t * 2 - 1, 0, 1)
    return np.where(t < 0.5, lo, hi)


def knit(w, h):
    x = np.arange(w)[None, :]
    y = np.arange(h)[:, None]
    ribs = 0.5 + 0.5 * np.sin(x * 2 * math.pi / 8.0)
    rows = 0.5 + 0.5 * np.sin(y * 2 * math.pi / 6.0 + x * 0.35)
    return 0.9 + 0.1 * ribs * 0.6 + 0.1 * rows * 0.4


def star_layer(w, h, seed):
    rnd = random.Random(seed)
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(170):
        x, y = rnd.randrange(30, w - 30), rnd.randrange(HOOD_TOP, h)
        r = rnd.choice([4, 5, 6, 8])
        pts = []
        for i in range(10):
            rad = r if i % 2 == 0 else r * 0.42
            ang = -math.pi / 2 + i * math.pi / 5
            pts.append((x + rad * math.cos(ang), y + rad * math.sin(ang)))
        d.polygon(pts, fill=(255, 244, 196, 235))
    for _ in range(26):
        x, y = rnd.randrange(30, w - 30), rnd.randrange(HOOD_TOP, h)
        d.ellipse((x - 7, y - 7, x + 7, y + 7), fill=(255, 250, 225, 230))
        d.ellipse((x - 2, y - 8, x + 11, y + 6), fill=(0, 0, 0, 0))
    return layer


def make(im, atlas, name):
    spec = OUTFITS[name]
    if spec is None:
        return im.copy()
    hood, panel, v, ys = cloth_masks(im, atlas)
    arr = np.asarray(im).astype(np.float32)
    h, w = v.shape
    light = np.ones_like(v)
    if spec.get("knit"):
        light = knit(w, h)
    t_hood = np.clip(v / 0.42, 0, 1) * light
    t_panel = np.clip((v - 0.35) / 0.62, 0, 1) * light
    new_hood = ramp(t_hood, spec["hood"])
    new_panel = (np.array(spec["panel"][0], np.float32) + (np.array(spec["panel"][1], np.float32) - np.array(spec["panel"][0], np.float32)) * np.clip(t_panel, 0, 1)[..., None])
    out = arr.copy()
    out[..., :3] = out[..., :3] * (1 - hood[..., None]) + new_hood * hood[..., None]
    out[..., :3] = out[..., :3] * (1 - panel[..., None]) + new_panel * panel[..., None]
    result = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGBA")
    if spec.get("stars"):
        stars = star_layer(w, h, 7)
        sa = np.asarray(stars).astype(np.float32)
        cover = np.clip(hood + panel, 0, 1) * np.clip(1 - np.clip(0.45 - v, 0, 1) * 0, 0, 1)
        mask = (sa[..., 3] / 255.0) * cover
        base = np.asarray(result).astype(np.float32)
        base[..., :3] = base[..., :3] * (1 - mask[..., None]) + sa[..., :3] * mask[..., None]
        result = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8), "RGBA")
    return result


def main(src, atlas_path, out_dir):
    im = Image.open(src).convert("RGBA")
    atlas = json.load(open(atlas_path))
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    names = sys.argv[4:] or [n for n in OUTFITS if OUTFITS[n]]
    for n in names:
        res = make(im, atlas, n)
        assert res.size == im.size
        a0 = np.asarray(im)[..., 3]
        res.save(out / f"base-{n}.png", optimize=True)
        assert (np.asarray(res)[..., 3] == a0).all()
        print(n, "ok")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
