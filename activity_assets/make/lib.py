import os
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageChops

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.environ.get("CINDER_SRC", "/tmp/cw")
OUT = os.path.join(HERE, "..")
AMBER = (255, 176, 46)
NAVY = (9, 12, 24)
TITLE_FONT = "/usr/share/fonts/opentype/urw-base35/P052-Bold.otf"
UI_FONT = "/usr/share/fonts/truetype/lato/Lato-Medium.ttf"
UI_BOLD = "/usr/share/fonts/truetype/lato/Lato-Bold.ttf"


def font(path, size):
    return ImageFont.truetype(path, size)


def gradient(w, h, top, bottom):
    t = np.linspace(0, 1, h)[:, None, None]
    a = np.array(top, float)[None, None, :]
    b = np.array(bottom, float)[None, None, :]
    g = a + (b - a) * t
    return Image.fromarray(np.repeat(g, w, axis=1).astype("uint8"), "RGB")


def radial(w, h, cx, cy, rx, ry, power=2.0):
    y, x = np.mgrid[0:h, 0:w]
    d = np.sqrt(((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2)
    return np.clip(1 - d, 0, 1) ** power


def add_glow(img, mask, color, strength=1.0):
    base = np.array(img, float)
    col = np.array(color, float)[None, None, :]
    m = mask[:, :, None] * strength
    out = base + col * m
    return Image.fromarray(np.clip(out, 0, 255).astype("uint8"), "RGB")


def window(w, h, box, rng, glow=(255, 160, 60), panes=(3, 2)):
    x0, y0, x1, y1 = box
    layer = Image.new("RGB", (w, h), (0, 0, 0))
    d = ImageDraw.Draw(layer)
    sky = gradient(x1 - x0, y1 - y0, (30, 44, 82), (14, 20, 44))
    layer.paste(sky, (x0, y0))
    d = ImageDraw.Draw(layer)
    for _ in range(26):
        bx = rng.integers(x0, x1)
        by = rng.integers(y0 + (y1 - y0) // 3, y1)
        r = int(rng.integers(6, 22))
        c = tuple(int(v * rng.uniform(0.4, 0.9)) for v in rng.choice([(255, 170, 70), (120, 170, 255), (255, 120, 120)], 1)[0])
        d.ellipse((bx - r, by - r, bx + r, by + r), fill=c)
    layer = layer.filter(ImageFilter.GaussianBlur(max(3, (x1 - x0) // 90)))
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rectangle(box, fill=255)
    base = Image.new("RGB", (w, h), (0, 0, 0))
    base.paste(layer, (0, 0), mask)
    d = ImageDraw.Draw(base)
    fw = max(4, (x1 - x0) // 70)
    frame = (6, 8, 14)
    d.rectangle(box, outline=frame, width=fw * 2)
    px, py = panes
    for i in range(1, px):
        x = x0 + (x1 - x0) * i // px
        d.rectangle((x - fw // 2, y0, x + fw // 2, y1), fill=frame)
    for j in range(1, py):
        y = y0 + (y1 - y0) * j // py
        d.rectangle((x0, y - fw // 2, x1, y + fw // 2), fill=frame)
    return base


def rain(w, h, box, rng, count=400, angle=0.12, alpha=60):
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    x0, y0, x1, y1 = box
    for _ in range(count):
        x = rng.uniform(x0, x1)
        y = rng.uniform(y0, y1)
        ln = rng.uniform(12, 50) * (h / 576)
        a = int(rng.uniform(0.3, 1) * alpha)
        d.line((x, y, x + ln * angle, y + ln), fill=(190, 210, 255, a), width=max(1, int(h / 500)))
    for _ in range(count // 5):
        x = rng.uniform(x0, x1)
        y = rng.uniform(y0, y1)
        r = rng.uniform(1.5, 4) * (h / 576)
        d.ellipse((x - r, y - r * 1.4, x + r, y + r * 1.4), fill=(210, 225, 255, int(alpha * 1.2)))
    return layer


def bokeh(w, h, rng, count=18, region=None, color=AMBER, alpha=60):
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    x0, y0, x1, y1 = region or (0, 0, w, h)
    for _ in range(count):
        x = rng.uniform(x0, x1)
        y = rng.uniform(y0, y1)
        r = rng.uniform(0.012, 0.05) * w
        c = color if rng.random() < 0.75 else (140, 170, 255)
        d.ellipse((x - r, y - r, x + r, y + r), fill=c + (int(alpha * rng.uniform(0.4, 1)),))
    return layer.filter(ImageFilter.GaussianBlur(w / 400))


def vignette(img, strength=0.75):
    w, h = img.size
    m = 1 - radial(w, h, w / 2, h / 2, w * 0.8, h * 0.95, 1.0) * 0
    y, x = np.mgrid[0:h, 0:w]
    d = np.sqrt(((x - w / 2) / (w * 0.62)) ** 2 + ((y - h / 2) / (h * 0.62)) ** 2)
    v = 1 - np.clip(d - 0.45, 0, 1) * strength
    arr = np.array(img, float) * np.clip(v, 0, 1)[:, :, None]
    return Image.fromarray(arr.astype("uint8"), "RGB")


def grain(img, amount=3, seed=1):
    rng = np.random.default_rng(seed)
    arr = np.array(img, float) + rng.normal(0, amount, (img.size[1], img.size[0], 1))
    return Image.fromarray(np.clip(arr, 0, 255).astype("uint8"), "RGB")


PLATE = os.path.join(HERE, "..", "..", "ui", "scenes", "scene-goth-wide.webp")


def plate_scene(w, h, seed):
    if not os.path.exists(PLATE):
        return None
    im = Image.open(PLATE).convert("RGB")
    iw, ih = im.size
    if w / h > iw / ih:
        cw, ch = iw, int(iw * h / w)
    else:
        cw, ch = int(ih * w / h), ih
    ox = int((iw - cw) * ((seed * 37) % 100) / 100)
    oy = int((ih - ch) * 0.15)
    return im.crop((ox, oy, ox + cw, oy + ch)).resize((w, h), Image.LANCZOS)


def scene(w, h, seed=3, box=None, panes=(3, 2), glow_at=None, floor=True):
    held = plate_scene(w, h, seed)
    if held is not None:
        return held
    rng = np.random.default_rng(seed)
    img = gradient(w, h, (12, 15, 30), (6, 7, 14))
    box = box or (int(w * 0.52), int(h * 0.1), int(w * 0.94), int(h * 0.68))
    win = window(w, h, box, rng, panes=panes)
    img = ImageChops.add(img, win)
    cx = (box[0] + box[2]) / 2
    cy = (box[1] + box[3]) / 2
    g = radial(w, h, cx, cy, (box[2] - box[0]) * 1.2, (box[3] - box[1]) * 1.5, 2.2)
    img = add_glow(img, g, (255, 150, 60), 0.28)
    if floor:
        fl = radial(w, h, cx, h * 1.0, (box[2] - box[0]) * 1.1, h * 0.35, 1.6)
        img = add_glow(img, fl, (255, 140, 50), 0.16)
    img = img.convert("RGBA")
    img.alpha_composite(bokeh(w, h, rng, 14, (0, int(h * 0.5), w, h), alpha=45))
    img.alpha_composite(rain(w, h, box, rng, count=int(w * 0.5), alpha=70))
    img.alpha_composite(rain(w, h, (0, 0, w, h), rng, count=int(w * 0.08), alpha=25))
    return img.convert("RGB")


_base = None


def cinder():
    global _base
    if _base is None:
        im = Image.open(os.path.join(SRC, "base.png")).convert("RGBA")
        a = im.split()[3].filter(ImageFilter.GaussianBlur(1.0))
        a = a.point(lambda v: 0 if v < 40 else min(255, int((v - 40) * 1.3)))
        im.putalpha(a)
        _base = im
    return _base.copy()


def tone(im, warm=0.0, dark=0.82, fade_bottom=True):
    r, g, b, a = im.split()
    rgb = Image.merge("RGB", (r, g, b))
    arr = np.array(rgb, float) * dark
    arr[:, :, 0] *= 1 + 0.06 * warm
    arr[:, :, 2] *= 1 - 0.1 * warm
    w, h = im.size
    if fade_bottom:
        t = np.linspace(0, 1, h)[:, None]
        arr *= (1 - 0.55 * np.clip((t - 0.55) / 0.45, 0, 1))[:, :, None]
    out = Image.fromarray(np.clip(arr, 0, 255).astype("uint8"), "RGB").convert("RGBA")
    out.putalpha(a)
    return out


def rim(im, color=AMBER, radius=18, strength=0.5):
    a = im.split()[3]
    big = a.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(radius))
    glow = Image.new("RGBA", im.size, color + (0,))
    glow.putalpha(big.point(lambda v: int(v * strength)))
    glow.alpha_composite(im)
    return glow


def place(bg, im, x, y, scale):
    w = int(im.width * scale)
    h = int(im.height * scale)
    s = im.resize((w, h), Image.LANCZOS)
    s = rim(s, radius=max(6, int(18 * scale)))
    canvas = bg.convert("RGBA")
    canvas.alpha_composite(s, (int(x), int(y)))
    return canvas.convert("RGB")


def cinder_scene_ready(warm=1.0):
    return tone(cinder(), warm=warm)


def title(img, text, xy, size, anchor="la", spacing=0.04, color=(250, 238, 220)):
    f = font(TITLE_FONT, size)
    x, y = xy
    tracking = int(size * spacing)
    widths = [f.getlength(c) + tracking for c in text]
    total = sum(widths) - tracking
    if anchor[0] == "m":
        x -= total / 2
    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    cx = x
    for c, wd in zip(text, widths):
        gd.text((cx, y), c, font=f, fill=AMBER + (255,), anchor="l" + anchor[1])
        cx += wd
    glow = glow.filter(ImageFilter.GaussianBlur(size / 7))
    base = img.convert("RGBA")
    base.alpha_composite(glow)
    base.alpha_composite(glow.point(lambda v: v // 2) if False else glow)
    d = ImageDraw.Draw(base)
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    cx = x
    for c, wd in zip(text, widths):
        sd.text((cx + size * 0.03, y + size * 0.04), c, font=f, fill=(0, 0, 0, 200), anchor="l" + anchor[1])
        cx += wd
    base.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(size / 40)))
    d = ImageDraw.Draw(base)
    cx = x
    for c, wd in zip(text, widths):
        d.text((cx, y), c, font=f, fill=color + (255,), anchor="l" + anchor[1])
        cx += wd
    return base.convert("RGB"), total


def finish(img, vig=0.7, g=2.5, seed=1):
    return grain(vignette(img, vig), g, seed)


def save(img, name, fmt="PNG", **kw):
    p = os.path.join(OUT, name)
    img.save(p, fmt, optimize=True, **kw)
    return p
