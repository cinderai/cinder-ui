import sys
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

REF = 896
LEFT = [(145, 25), (160, 90), (190, 200), (215, 300), (250, 292), (300, 230), (352, 168), (300, 120), (220, 60)]
RIGHT = [(REF - x, y) for x, y in LEFT]
HAIR_LO = 168
HAIR_HI = 214
FUR = np.array([58.0, 62.0, 76.0])
FUR_LIGHT = np.array([168.0, 174.0, 190.0])
TIP = np.array([46.0, 49.0, 62.0])
BASE = np.array([128.0, 134.0, 150.0])
LINE = np.array([42.0, 26.0, 34.0])
PINK = np.array([208.0, 172.0, 178.0])


def smooth(lo, hi, x):
    t = np.clip((x - lo) / (hi - lo), 0, 1)
    return t * t * (3 - 2 * t)


def ear_mask(size, k):
    m = Image.new("L", size, 0)
    d = ImageDraw.Draw(m)
    for poly in (LEFT, RIGHT):
        d.polygon([(x * k, y * k) for x, y in poly], fill=255)
    return np.asarray(m.filter(ImageFilter.GaussianBlur(max(1.0, 5 * k))), float)[..., None] / 255


def tone(img):
    rgba = img.convert("RGBA")
    k = rgba.width / REF
    px = np.asarray(rgba, float)
    rgb, alpha = px[..., :3], px[..., 3:]
    lum = rgb.mean(2, keepdims=True)
    warm = np.clip((rgb[..., 0:1] - rgb[..., 2:3] - 14) / 26, 0, 1)
    dark_line = np.clip((70 - lum) / 40, 0, 1) * (1 - warm)
    pink_amt = warm * (1 - dark_line)

    t = np.clip(lum / 255, 0, 1)
    yy = (np.arange(rgb.shape[0], dtype=float) / k)[:, None, None]
    along = smooth(30, 270, yy)
    body = TIP + (BASE - TIP) * along
    shade = FUR + (FUR_LIGHT - FUR) * t ** 1.2
    fur = shade * 0.55 + body * 0.45
    fur = np.where(dark_line > 0.5, fur * 0.75 + LINE * 0.25, fur)

    pink_l = np.clip(lum / 230, 0.6, 1.05)
    pink = PINK * pink_l
    pink = pink * 0.7 + rgb * 0.3

    ear = fur * (1 - pink_amt) + pink * pink_amt
    keep_hair = smooth(HAIR_LO, HAIR_HI, lum) * (1 - pink_amt)
    ear = ear * (1 - keep_hair) + rgb * keep_hair

    m = ear_mask(rgba.size, k) * (alpha > 8)
    out = rgb * (1 - m) + ear * m
    return Image.fromarray(np.concatenate([np.clip(out, 0, 255), alpha], 2).astype("uint8"), "RGBA")


def main(argv):
    if len(argv) != 3:
        print("usage: python ear_tone.py base.png out.png")
        return 2
    tone(Image.open(argv[1])).save(argv[2])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
