import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

TOOLS = Path(__file__).resolve().parent
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "/srv/cinder/avatar")
RIG = json.loads((TOOLS / "rig.json").read_text())["eyes"]["mask"]


def bgr(img):
    return cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR)


def socket_mask(size):
    m = Image.new("L", size, 0)
    dr = ImageDraw.Draw(m)
    for poly in RIG["sockets"]:
        dr.polygon([tuple(p) for p in poly], fill=255)
    for a, b in RIG["strands"]:
        dr.line([tuple(a), tuple(b)], fill=0, width=RIG["strand_width"])
    for poly in RIG["hair"]:
        dr.polygon([tuple(p) for p in poly], fill=0)
    return m


def lash_split(img, inside):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    dark = (gray < 150) & (cv2.dilate(inside.astype(np.uint8), np.ones((5, 5))) > 0)
    n, lab, st, _ = cv2.connectedComponentsWithStats(dark.astype(np.uint8), 8)
    keep = np.zeros_like(dark)
    for i in range(1, n):
        if st[i][2] >= 45 and st[i][4] > 150:
            keep |= lab == i
    keep[: RIG["lash_top"]] = False
    return dark, keep


def happy_arcs(skin, color):
    h, w = skin.shape[:2]
    ss = 4
    layer = Image.new("L", (w * ss, h * ss), 0)
    dr = ImageDraw.Draw(layer)
    for cx, cy, hw, hh in RIG["happy_arcs"]:
        for k in range(-hw, hw + 1):
            t = k / hw
            y = cy - hh * (1 - t * t)
            r = (1.2 + 3.8 * (1 - abs(t)) ** 0.8) * ss
            dr.ellipse([((cx + k) * ss - r, y * ss - r), ((cx + k) * ss + r, y * ss + r)], fill=255)
    a = np.asarray(layer.resize((w, h), Image.LANCZOS), dtype=np.float32)[..., None] / 255
    return (skin * (1 - a) + color * a).astype(np.uint8)


def main():
    atlas = json.loads((OUT / "atlas.json").read_text())
    eyes = atlas["eyes"]
    x, y, w, h = eyes["rect"]
    base_img = Image.open(OUT / "base.png").convert("RGBA").crop((x, y, x + w, y + h))
    base = bgr(base_img)
    raw = socket_mask((w, h))
    inside = np.asarray(raw) > 0
    soft = raw.filter(ImageFilter.GaussianBlur(RIG["feather"]))
    alpha = np.asarray(soft, dtype=np.float32)[..., None] / 255

    keep_dir = OUT / "eyes_orig"
    if "mask" not in eyes:
        keep_dir.mkdir(exist_ok=True)
        for name in eyes["states"].values():
            Image.open(OUT / name).save(keep_dir / name)
    src = {k: bgr(Image.open(keep_dir / v)) for k, v in eyes["states"].items()}

    img = src["closed"]
    dark, keep = lash_split(img, inside)
    junk = cv2.dilate(((dark & ~keep) * 255).astype(np.uint8), np.ones((5, 5)))
    closed = cv2.inpaint(img, junk, 5, cv2.INPAINT_TELEA)
    skin = cv2.inpaint(closed, cv2.dilate((keep * 255).astype(np.uint8), np.ones((7, 7))), 7, cv2.INPAINT_TELEA)
    made = {"open": base, "closed": closed, "happy": happy_arcs(skin, np.median(img[keep], 0))}

    a8 = np.asarray(soft)
    Image.fromarray(np.dstack([a8, a8, a8, a8])).save(OUT / "eyes_mask.png")
    for k, name in eyes["states"].items():
        out = (made.get(k, src[k]) * alpha + base * (1 - alpha)).astype(np.uint8)
        im = Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB)).convert("RGBA")
        im.putalpha(base_img.split()[3])
        im.save(OUT / name)
    eyes["mask"] = "eyes_mask.png"
    (OUT / "atlas.json").write_text(json.dumps(atlas, indent=1))
    print("mask px", int(inside.sum()), "of", w * h)


main()
