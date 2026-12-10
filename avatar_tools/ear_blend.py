import sys
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

W = 896
ZONE = [(138, 15), (158, 90), (188, 200), (210, 312), (262, 306), (330, 252), (384, 192), (372, 158), (300, 108), (220, 52)]
SEEDS = [(200, 140), (190, 100), (170, 60), (250, 150), (300, 160), (215, 230), (160, 80), (175, 150), (195, 220)]
TIP = (145, 25)
BASE_LINE = [(215, 300), (352, 168)]
CHARCOAL = np.array([0.30, 0.31, 0.37])
FADE_START = 0.4
FADE_END = 1.08
TIP_ONLY = 0.4
LINE_LUM = 90


def smooth(lo, hi, x):
    t = np.clip((x - lo) / (hi - lo), 0, 1)
    return t * t * (3 - 2 * t)


def side(points, right):
    return [(W - x, y) for x, y in points] if right else list(points)


def ear_region(lum, alpha, right):
    zone = Image.new("L", alpha.shape[::-1], 0)
    ImageDraw.Draw(zone).polygon(side(ZONE, right), fill=255)
    zone = np.asarray(zone) > 0
    inside = zone & (alpha > 0)
    open_px = Image.fromarray(((lum > LINE_LUM) & inside).astype("uint8") * 255).copy()
    for x, y in side(SEEDS, right):
        if open_px.getpixel((x, y)) == 255:
            ImageDraw.floodfill(open_px, (x, y), 128)
    fill = Image.fromarray((np.asarray(open_px) == 128).astype("uint8") * 255)
    grown = np.asarray(fill.filter(ImageFilter.MaxFilter(5))) > 0
    return (grown | (along(alpha.shape, right) < TIP_ONLY)) & inside


def along(shape, right):
    (tx, ty), (ax, ay), (bx, by) = side([TIP] + BASE_LINE, right)
    nx, ny = by - ay, ax - bx
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]].astype(float)
    tip = (tx - ax) * nx + (ty - ay) * ny
    return 1 - ((xx - ax) * nx + (yy - ay) * ny) / tip


def blend(raw, base):
    rgb = np.asarray(raw.convert("RGB"), float)
    px = np.asarray(base.convert("RGBA"), float)
    alpha = px[..., 3]
    lum = rgb.mean(2)
    warm = np.clip((rgb[..., 0] - rgb[..., 2] - 14) / 26, 0, 1)
    line = np.clip((LINE_LUM - lum) / 40, 0, 1)
    out = px[..., :3].copy()
    edited = np.zeros(alpha.shape, bool)
    for right in (False, True):
        region = ear_region(lum, alpha, right)
        fade = smooth(FADE_START, FADE_END, along(alpha.shape, right))[..., None]
        tint = CHARCOAL + (1 - CHARCOAL) * fade
        toned = rgb * tint
        keep = np.maximum(warm, line)[..., None]
        ear = toned * (1 - keep) + rgb * keep
        out[region] = ear[region]
        edited |= region
    return Image.fromarray(np.concatenate([np.clip(out, 0, 255), alpha[..., None]], 2).astype("uint8"), "RGBA"), edited


def main(argv):
    if len(argv) != 4:
        print("usage: python ear_blend.py raw_seed.png base.png out.png")
        return 2
    img, edited = blend(Image.open(argv[1]), Image.open(argv[2]))
    img.save(argv[3])
    Image.fromarray(edited.astype("uint8") * 255).save(argv[3].rsplit(".", 1)[0] + "_mask.png")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
