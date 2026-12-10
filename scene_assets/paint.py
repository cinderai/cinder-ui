import sys
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

SIZES = {"wide": (1344, 768), "tall": (768, 1344)}


def grad(w, h, stops):
    ys = np.linspace(0, 1, h)
    pos = [s[0] for s in stops]
    cols = np.array([s[1] for s in stops], float)
    out = np.stack([np.interp(ys, pos, cols[:, i]) for i in range(3)], axis=1)
    return np.repeat(out[:, None, :], w, axis=1)


def layer(w, h):
    return Image.new("RGBA", (w, h), (0, 0, 0, 0))


def over(arr, lay, blur=0):
    if blur:
        lay = lay.filter(ImageFilter.GaussianBlur(blur))
    base = Image.fromarray(np.clip(arr, 0, 255).astype("uint8"), "RGB").convert("RGBA")
    base.alpha_composite(lay)
    return np.asarray(base.convert("RGB")).astype(float)


def glow(arr, cx, cy, rx, ry, color, k=1.0):
    h, w = arr.shape[:2]
    y, x = np.mgrid[0:h, 0:w]
    d = np.sqrt(((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2)
    m = np.clip(1 - d, 0, 1) ** 2 * k
    return arr + m[:, :, None] * np.array(color, float)


def shade(arr, cx, cy, rx, ry, k):
    h, w = arr.shape[:2]
    y, x = np.mgrid[0:h, 0:w]
    d = np.sqrt(((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2)
    return arr * (1 - k * np.clip(1 - d, 0, 1)[:, :, None])


def shapes(arr, w, h, items, blur=1.5):
    lay = layer(w, h)
    d = ImageDraw.Draw(lay)
    for kind, box, col in items:
        if kind == "r":
            d.rectangle(box, fill=col)
        elif kind == "e":
            d.ellipse(box, fill=col)
        elif kind == "p":
            d.polygon(box, fill=col)
    return over(arr, lay, blur)


def bokeh(arr, w, h, region, cols, n, rmin, rmax, alpha, seed):
    rng = np.random.default_rng(seed)
    lay = layer(w, h)
    d = ImageDraw.Draw(lay)
    x0, y0, x1, y1 = region
    for _ in range(n):
        r = rng.uniform(rmin, rmax)
        x, y = rng.uniform(x0, x1), rng.uniform(y0, y1)
        c = cols[rng.integers(len(cols))]
        d.ellipse((x - r, y - r, x + r, y + r), fill=tuple(c) + (int(alpha * rng.uniform(0.5, 1)),))
    return over(arr, lay, rmax * 0.18)


def skyline(arr, w, h, base, top, col, lit, seed, wmin=30, wmax=90):
    rng = np.random.default_rng(seed)
    lay = layer(w, h)
    d = ImageDraw.Draw(lay)
    x = -20
    while x < w:
        bw = int(rng.uniform(wmin, wmax))
        bh = int(rng.uniform(0.2, 1) * (base - top))
        d.rectangle((x, base - bh, x + bw, base), fill=tuple(col) + (255,))
        if lit:
            for wy in range(base - bh + 8, base - 6, 14):
                for wx in range(x + 6, x + bw - 8, 11):
                    if rng.random() < 0.3:
                        d.rectangle((wx, wy, wx + 4, wy + 6), fill=tuple(lit[rng.integers(len(lit))]) + (200,))
        x += bw + 3
    return over(arr, lay, 0.8)


def finish(arr, w, h, vig=0.5, grain=2.5, seed=1):
    img = Image.fromarray(np.clip(arr, 0, 255).astype("uint8"), "RGB").filter(ImageFilter.GaussianBlur(1.1))
    img = img.filter(ImageFilter.UnsharpMask(3, 60, 3))
    a = np.asarray(img).astype(float)
    arr = shade(a, w / 2, h * 0.5, w * 0.75, h * 0.75, vig)
    rng = np.random.default_rng(seed)
    arr = arr + rng.normal(0, grain, (h, w, 1))
    return Image.fromarray(np.clip(arr, 0, 255).astype("uint8"), "RGB")


def rain(arr, w, h, region, n, seed, alpha=55):
    rng = np.random.default_rng(seed)
    lay = layer(w, h)
    d = ImageDraw.Draw(lay)
    x0, y0, x1, y1 = region
    for _ in range(n):
        x, y = rng.uniform(x0, x1), rng.uniform(y0, y1)
        L = rng.uniform(20, 70)
        d.line((x, y, x - L * 0.12, y + L), fill=(190, 205, 240, int(alpha * rng.uniform(0.4, 1))), width=1)
    return over(arr, lay, 0.4)


def cozy(w, h, tall):
    a = grad(w, h, [(0, (46, 28, 40)), (0.6, (58, 36, 46)), (1, (30, 18, 26))])
    wx0, wy0, wx1, wy1 = (w * 0.08, h * 0.08, w * 0.62, h * 0.5) if tall else (w * 0.07, h * 0.1, w * 0.4, h * 0.62)
    win = (wx0, wy0, wx1, wy1)
    sky = grad(int(wx1 - wx0), int(wy1 - wy0), [(0, (12, 18, 52)), (1, (44, 54, 110))])
    img = Image.fromarray(sky.astype("uint8"), "RGB")
    a[int(wy0):int(wy0) + sky.shape[0], int(wx0):int(wx0) + sky.shape[1]] = np.asarray(img)
    a = glow(a, wx0 + (wx1 - wx0) * 0.7, wy0 + (wy1 - wy0) * 0.3, 140, 140, (150, 160, 200), 0.8)
    a = shapes(a, w, h, [("e", (wx0 + (wx1 - wx0) * 0.66, wy0 + (wy1 - wy0) * 0.2, wx0 + (wx1 - wx0) * 0.78, wy0 + (wy1 - wy0) * 0.2 + (wx1 - wx0) * 0.12), (245, 240, 220, 255))], 1)
    a = bokeh(a, w, h, (wx0, wy0, wx1, wy1), [(255, 255, 255)], 45, 1.5, 3, 140, 5)
    a = skyline(a, w, h, int(wy1), int(wy1 - (wy1 - wy0) * 0.3), (10, 12, 28), [(255, 210, 140)], 3)
    fr = (110, 66, 82, 255)
    a = shapes(a, w, h, [("r", (wx0 - 14, wy0 - 14, wx1 + 14, wy0), fr), ("r", (wx0 - 14, wy1, wx1 + 14, wy1 + 16), fr), ("r", (wx0 - 14, wy0, wx0, wy1), fr), ("r", (wx1, wy0, wx1 + 14, wy1), fr), ("r", ((wx0 + wx1) / 2 - 5, wy0, (wx0 + wx1) / 2 + 5, wy1), fr)], 1.2)
    lx, ly = (w * 0.82, h * 0.42) if tall else (w * 0.8, h * 0.5)
    a = shapes(a, w, h, [("p", (lx - 60, ly - 70, lx + 60, ly - 70, lx + 38, ly - 150, lx - 38, ly - 150), (244, 214, 170, 255)), ("r", (lx - 5, ly - 70, lx + 5, ly + 160), (70, 50, 50, 255))], 1.5)
    a = glow(a, lx, ly - 100, w * 0.4, h * 0.4, (255, 170, 100), 0.7)
    sx, sy = w * 0.55, h * 0.24
    a = shapes(a, w, h, [("r", (sx, sy, sx + w * 0.3, sy + 12), (88, 60, 62, 255)), ("e", (sx + 20, sy - 56, sx + 80, sy), (233, 166, 184, 255)), ("r", (sx + 110, sy - 60, sx + 135, sy), (106, 77, 122, 255)), ("r", (sx + 145, sy - 48, sx + 168, sy), (58, 90, 106, 255))], 2) if not tall else a
    by = h * 0.8
    a = shapes(a, w, h, [("e", (-w * 0.1, by, w * 1.1, by + h * 0.5), (168, 94, 112, 255)), ("e", (w * 0.62, by - 30, w * 0.95, by + 70), (240, 228, 232, 255))], 8)
    return finish(a, w, h, 0.45, 2.5, 21)


def gamer(w, h, tall):
    a = grad(w, h, [(0, (6, 7, 14)), (1, (14, 16, 26))])
    rng = np.random.default_rng(31)
    lay = layer(w, h)
    d = ImageDraw.Draw(lay)
    s = 46
    for row in range(int(h / (s * 1.5))):
        for col in range(int(w / (s * 1.74)) + 1):
            if rng.random() < 0.6:
                cx = col * s * 1.74 + (row % 2) * s * 0.87
                cy = row * s * 1.5 + 30
                pts = [(cx + s * 0.85 * np.cos(np.pi / 6 + i * np.pi / 3), cy + s * 0.85 * np.sin(np.pi / 6 + i * np.pi / 3)) for i in range(6)]
                hue = [(255, 60, 170), (60, 220, 255), (170, 90, 255)][rng.integers(3)] if rng.random() < 0.18 else (22, 25, 40)
                d.polygon(pts, fill=hue + (255 if hue == (22, 25, 40) else 200,))
    a = over(a, lay, 1.2)
    a = glow(a, w * 0.15, h * 0.4, w * 0.4, h * 0.4, (255, 60, 170), 0.5)
    a = glow(a, w * 0.85, h * 0.4, w * 0.4, h * 0.4, (60, 220, 255), 0.5)
    sc = [("r", (w * 0.04, h * 0.18, w * 0.2, h * 0.38), (10, 20, 40, 255)), ("r", (w * 0.8, h * 0.18, w * 0.96, h * 0.38), (10, 20, 40, 255))] if not tall else [("r", (w * 0.06, h * 0.12, w * 0.4, h * 0.24), (10, 20, 40, 255)), ("r", (w * 0.6, h * 0.12, w * 0.94, h * 0.24), (10, 20, 40, 255))]
    a = shapes(a, w, h, sc, 1.5)
    for b in sc:
        bx = b[1]
        a = glow(a, (bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2, (bx[2] - bx[0]) * 0.9, (bx[3] - bx[1]) * 0.9, (60, 130, 255), 0.9)
    a = shapes(a, w, h, [("r", (0, h * 0.05, w, h * 0.055), (255, 70, 190, 255)), ("r", (0, h * 0.78, w, h * 0.785), (80, 220, 255, 255))], 2)
    a = glow(a, w * 0.5, h * 0.05, w * 0.6, h * 0.2, (255, 70, 190), 0.4)
    a = glow(a, w * 0.5, h * 0.8, w * 0.7, h * 0.15, (80, 200, 255), 0.45)
    return finish(a, w, h, 0.4, 2.5, 22)


def morning(w, h, tall):
    a = grad(w, h, [(0, (246, 232, 212)), (1, (224, 200, 168))])
    wx0, wy0, wx1, wy1 = (w * 0.1, h * 0.06, w * 0.7, h * 0.5) if tall else (w * 0.06, h * 0.08, w * 0.42, h * 0.68)
    sw, sh = int(wx1 - wx0), int(wy1 - wy0)
    sky = grad(sw, sh, [(0, (110, 170, 235)), (1, (214, 234, 250))])
    a[int(wy0):int(wy0) + sh, int(wx0):int(wx0) + sw] = sky
    a = glow(a, wx0 + sw * 0.25, wy0 + sh * 0.2, sw * 0.6, sh * 0.6, (255, 245, 210), 0.8)
    a = shapes(a, w, h, [("e", (wx0 + sw * k, wy0 + sh * (0.15 + 0.1 * j), wx0 + sw * (k + 0.3), wy0 + sh * (0.28 + 0.1 * j)), (255, 255, 255, 235)) for j, k in enumerate((0.1, 0.45, 0.62))], 6)
    a = shapes(a, w, h, [("p", (wx0, wy1, wx0, wy0 + sh * 0.8, wx0 + sw * 0.4, wy0 + sh * 0.74, wx1, wy0 + sh * 0.82, wx1, wy1), (140, 182, 134, 255))], 3)
    fr = (252, 248, 240, 255)
    a = shapes(a, w, h, [("r", (wx0 - 16, wy0 - 16, wx1 + 16, wy0), fr), ("r", (wx0 - 16, wy1, wx1 + 16, wy1 + 24), fr), ("r", (wx0 - 16, wy0, wx0, wy1), fr), ("r", (wx1, wy0, wx1 + 16, wy1), fr), ("r", ((wx0 + wx1) / 2 - 6, wy0, (wx0 + wx1) / 2 + 6, wy1), fr)], 1.2)
    lay = layer(w, h)
    d = ImageDraw.Draw(lay)
    for i in range(3):
        o = i * sw * 0.28
        d.polygon([(wx0 + sw * 0.1 + o, wy0), (wx0 + sw * 0.3 + o, wy0), (wx0 + sw * 0.3 + o + w * 0.35, h * 0.85), (wx0 + o + w * 0.2, h * 0.85)], fill=(255, 244, 205, 46 - i * 10))
    a = over(a, lay, 18)
    px = wx1 - sw * 0.2
    a = shapes(a, w, h, [("p", (px - 36, wy1 - 50, px + 36, wy1 - 50, px + 26, wy1 + 6, px - 26, wy1 + 6), (200, 112, 74, 255))] + [("e", (px - 14 + k * 22 - 40, wy1 - 150 + abs(k) * 26, px + 14 + k * 22 - 10, wy1 - 52), (80, 140, 76, 255)) for k in (-2, -1, 0, 1, 2)], 2)
    fx = w * 0.62 if not tall else w * 0.62
    a = shapes(a, w, h, [("r", (fx, h * 0.14, fx + w * 0.12, h * 0.14 + w * 0.09), (255, 255, 255, 255)), ("r", (fx + 8, h * 0.14 + 8, fx + w * 0.12 - 8, h * 0.14 + w * 0.09 - 8), (167, 199, 231, 255)), ("r", (fx + w * 0.14, h * 0.3, fx + w * 0.22, h * 0.3 + w * 0.1), (255, 255, 255, 255)), ("r", (fx + w * 0.14 + 8, h * 0.3 + 8, fx + w * 0.22 - 8, h * 0.3 + w * 0.1 - 8), (244, 182, 194, 255))], 1.5)
    a = shapes(a, w, h, [("r", (0, h * 0.84, w, h), (200, 160, 112, 255))], 3)
    a = glow(a, w * 0.5, h * 0.84, w * 0.6, h * 0.1, (255, 240, 210), 0.35)
    return finish(a, w, h, 0.18, 2.0, 23)


def sakura(w, h, tall):
    a = grad(w, h, [(0, (44, 34, 90)), (0.4, (150, 88, 146)), (0.7, (240, 143, 120)), (1, (255, 200, 140))])
    sun = (w * 0.3, h * 0.6)
    a = glow(a, sun[0], sun[1], w * 0.45, h * 0.4, (255, 190, 120), 0.9)
    a = shapes(a, w, h, [("e", (sun[0] - 50, sun[1] - 50, sun[0] + 50, sun[1] + 50), (255, 232, 180, 255))], 3)
    a = skyline(a, w, h, int(h * 0.76), int(h * 0.5), (110, 70, 120), [(255, 225, 170)], 5)
    a = skyline(a, w, h, int(h * 0.8), int(h * 0.6), (66, 44, 82), [(255, 215, 160)], 6, 40, 110)
    rng = np.random.default_rng(7)
    lay = layer(w, h)
    d = ImageDraw.Draw(lay)
    for ox, oy, ang in ((w * 1.0, -20, 2.4), (-20, h * 0.05, 0.5)):
        x, y = ox, oy
        for i in range(14):
            nx, ny = x + np.cos(ang + rng.normal(0, 0.25)) * 70, y + np.sin(ang + rng.normal(0, 0.25)) * 55
            d.line((x, y, nx, ny), fill=(70, 40, 56, 255), width=max(2, 14 - i))
            for _ in range(4):
                bx, by = nx + rng.normal(0, 38), ny + rng.normal(0, 30)
                r = rng.uniform(14, 32)
                d.ellipse((bx - r, by - r, bx + r, by + r), fill=[(255, 195, 214, 230), (255, 176, 200, 230), (255, 215, 228, 230)][rng.integers(3)])
            x, y = nx, ny
    a = over(a, lay, 2.5)
    a = shapes(a, w, h, [("r", (0, h * 0.88, w, h), (92, 64, 76, 255)), ("r", (0, h * 0.875, w, h * 0.885), (196, 150, 150, 255))] + [("r", (x, h * 0.78, x + 6, h * 0.88), (80, 54, 66, 255)) for x in range(10, w, 56)], 1.5)
    return finish(a, w, h, 0.3, 2.2, 24)


def neon(w, h, tall):
    a = grad(w, h, [(0, (6, 3, 18)), (0.7, (28, 12, 50)), (1, (44, 18, 64))])
    cols = [(120, 220, 255), (255, 80, 200), (255, 220, 120)]
    a = skyline(a, w, h, int(h * 0.78), int(h * 0.12), (18, 12, 32), cols, 9, 40, 120)
    a = skyline(a, w, h, int(h * 0.82), int(h * 0.3), (8, 6, 16), cols, 10, 50, 140)
    rng = np.random.default_rng(11)
    for i in range(6):
        sx, sy = rng.uniform(w * 0.06, w * 0.86), rng.uniform(h * 0.22, h * 0.6)
        c = [(255, 60, 190), (60, 230, 255), (180, 90, 255), (255, 200, 80)][i % 4]
        sw, sh = rng.uniform(w * 0.04, w * 0.12), rng.uniform(h * 0.015, h * 0.05)
        a = glow(a, sx + sw / 2, sy + sh / 2, sw * 2.2, sh * 5, c, 0.7)
        a = shapes(a, w, h, [("r", (sx, sy, sx + sw, sy + sh), c + (255,))], 1)
    y0 = int(h * 0.82)
    n = h - y0
    mirror = a[max(0, y0 - n):y0][::-1]
    a[y0:y0 + mirror.shape[0]] = mirror * 0.35 + np.array((20, 10, 36)) * 0.6
    a[y0 + mirror.shape[0]:] = np.array((20, 10, 36)) * 0.6
    a = rain(a, w, h, (0, 0, w, h), int(w * 0.35), 12)
    a = glow(a, w * 0.5, h * 0.83, w * 0.8, h * 0.08, (255, 90, 200), 0.3)
    return finish(a, w, h, 0.45, 2.5, 25)


def fort(w, h, tall):
    a = grad(w, h, [(0, (86, 44, 74)), (0.5, (66, 34, 56)), (1, (36, 22, 32))])
    lay = layer(w, h)
    d = ImageDraw.Draw(lay)
    for i in range(7):
        x = w * i / 6
        d.polygon([(x, 0), (x + w * 0.18, 0), (w / 2 + (x - w / 2) * 0.35 + w * 0.08, h * 0.35), (w / 2 + (x - w / 2) * 0.35 - w * 0.08, h * 0.35)], fill=(120 + 20 * (i % 2), 60 + 14 * (i % 2), 96 + 12 * (i % 2), 150))
    a = over(a, lay, 6)
    a = shapes(a, w, h, [("p", (0, 0, w, 0, w, h * 0.08, w * 0.75, h * 0.22, w * 0.5, h * 0.1, w * 0.25, h * 0.22, 0, h * 0.08), (110, 58, 85, 255))], 6)
    cols = [(255, 200, 120), (255, 170, 200)]
    ys = lambda x: h * 0.14 + h * 0.06 * np.sin(x / w * np.pi * 2)
    pts = [(x, ys(x)) for x in np.linspace(0, w, 26)]
    a = shapes(a, w, h, [("e", (px - 5, py - 5, px + 5, py + 5), cols[i % 2] + (255,)) for i, (px, py) in enumerate(pts)], 1)
    for i, (px, py) in enumerate(pts):
        a = glow(a, px, py, 46, 46, cols[i % 2], 0.55)
    a = bokeh(a, w, h, (0, h * 0.25, w, h * 0.7), cols, 18, 14, 40, 40, 13)
    a = glow(a, w * 0.5, h * 0.6, w * 0.6, h * 0.4, (255, 170, 120), 0.3)
    a = shapes(a, w, h, [("e", (-w * 0.1, h * 0.78, w * 0.4, h * 1.1), (245, 225, 232, 255)), ("e", (w * 0.62, h * 0.8, w * 1.1, h * 1.1), (215, 194, 240, 255)), ("e", (-w * 0.1, h * 0.88, w * 1.1, h * 1.3), (150, 90, 112, 255))], 10)
    return finish(a, w, h, 0.4, 2.6, 26)


def stage(w, h, tall):
    a = grad(w, h, [(0, (4, 3, 8)), (1, (22, 14, 32))])
    cols = [(255, 60, 180), (80, 200, 255), (255, 210, 90), (160, 90, 255), (80, 255, 170), (255, 90, 90)]
    lay = layer(w, h)
    d = ImageDraw.Draw(lay)
    for i, c in enumerate(cols):
        x = w * (i + 0.5) / 6
        ex = x + (i - 2.5) * w * 0.06
        d.polygon([(x - 8, h * 0.1), (x + 8, h * 0.1), (ex + w * 0.1, h * 0.95), (ex - w * 0.1, h * 0.95)], fill=c + (70,))
    a = over(a, lay, 14)
    a = shapes(a, w, h, [("r", (0, h * 0.06, w, h * 0.075), (36, 34, 44, 255)), ("r", (0, h * 0.095, w, h * 0.105), (36, 34, 44, 255))] + [("r", (w * (i + 0.5) / 6 - 18, h * 0.1, w * (i + 0.5) / 6 + 18, h * 0.14), (28, 26, 36, 255)) for i in range(6)], 1)
    for i, c in enumerate(cols):
        a = glow(a, w * (i + 0.5) / 6, h * 0.14, 70, 70, c, 0.9)
    a = glow(a, w * 0.5, h * 0.55, w * 0.7, h * 0.3, (170, 150, 200), 0.18)
    a = shapes(a, w, h, [("r", (w * 0.03, h * 0.5, w * 0.12, h * 0.8), (14, 12, 18, 255)), ("r", (w * 0.88, h * 0.5, w * 0.97, h * 0.8), (14, 12, 18, 255))], 2)
    a = shapes(a, w, h, [("r", (0, h * 0.82, w, h), (24, 18, 32, 255))], 4)
    a = glow(a, w * 0.5, h * 0.82, w * 0.8, h * 0.08, (255, 200, 160), 0.3)
    return finish(a, w, h, 0.35, 2.6, 27)


ROOMS = {"cozy": cozy, "gamer": gamer, "morning": morning, "sakura": sakura, "neon": neon, "fort": fort, "stage": stage}

if __name__ == "__main__":
    out = sys.argv[1]
    for name in sys.argv[2].split(","):
        for side, (w, h) in SIZES.items():
            ROOMS[name](w, h, side == "tall").save("%s/%s-%s-paint.png" % (out, name, side))
            print(name, side, flush=True)
