import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "ui" / "scenes"
NAMES = ["goth", "cozy", "gamer", "morning", "sakura", "neon", "fort", "stage"]
COVER = {"wide": 0.2, "tall": 0.22}
CAP = 250 * 1024


def luma(a):
    return a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114


def tone(a):
    h = a.shape[0]
    strip = a[int(h * 0.75):]
    return [int(v) for v in strip.reshape(-1, 3).mean(axis=0)]


def rim(a):
    flat = a.reshape(-1, 3)
    l = luma(flat)
    top = flat[l >= np.quantile(l, 0.97)].mean(axis=0)
    top = top / max(1.0, top.max()) * 255
    return [int(v) for v in top]


def hue_kind(c, mood):
    r, g, b = [float(v) for v in c]
    mx, mn = max(r, g, b), min(r, g, b)
    sat = (mx - mn) / max(1.0, mx)
    if sat < 0.18:
        return "lamp"
    if r >= g >= b and r > 200 and g > 100:
        return "flame" if mood != "stage" else "neon"
    return "neon" if mood in ("neon", "gamer", "stage") else "fairy"


def glints(a, mood, limit=14):
    small = np.asarray(Image.fromarray(a).resize((192, 108), Image.BILINEAR)).astype(float)
    l = luma(small) / 255
    sat = (small.max(axis=2) - small.min(axis=2)) / np.maximum(small.max(axis=2), 1)
    score = l * (0.6 + 0.4 * sat)
    taken = np.zeros(score.shape, bool)
    out = []
    order = np.dstack(np.unravel_index(np.argsort(-score, axis=None), score.shape))[0]
    for y, x in order:
        if len(out) >= limit or score[y, x] < 0.7:
            break
        if taken[max(0, y - 6):y + 7, max(0, x - 8):x + 9].any():
            continue
        region = score > score[y, x] * 0.7
        ys, xs = np.nonzero(region[max(0, y - 6):y + 7, max(0, x - 6):x + 7])
        r = max(0.008, min(0.05, (len(ys) / 3.14159) ** 0.5 / small.shape[1] * 1.2))
        c = small[max(0, y - 1):y + 2, max(0, x - 1):x + 2].reshape(-1, 3).mean(axis=0)
        c = c / max(1.0, c.max()) * 255
        out.append([round(x / small.shape[1], 4), round(y / small.shape[0], 4), round(r, 4), [int(v) for v in c], hue_kind(c, mood)])
        taken[max(0, y - 6):y + 7, max(0, x - 8):x + 9] = True
    return out


def calm(img, strength=0.3):
    w, h = img.size
    y, x = np.mgrid[0:h, 0:w]
    d = np.sqrt(((x - w * 0.5) / (w * 0.3)) ** 2 + ((y - h * 0.8) / (h * 0.22)) ** 2)
    k = 1 - strength * np.clip(1 - d, 0, 1) ** 1.5
    arr = np.asarray(img).astype(float) * k[:, :, None]
    return Image.fromarray(np.clip(arr, 0, 255).astype("uint8"), "RGB")


def save(img, path):
    for q in (82, 78, 74, 70, 66, 60, 54):
        img.save(path, "WEBP", quality=q, method=6)
        if path.stat().st_size < CAP:
            return q
    raise SystemExit(path.name + " is still over the cap")


def main(picks_file):
    picks = json.loads(Path(picks_file).read_text())
    notes = json.loads((HERE / "notes.json").read_text()) if (HERE / "notes.json").exists() else {}
    OUT.mkdir(parents=True, exist_ok=True)
    rooms = {}
    for name in NAMES:
        rooms[name] = {}
        for side, (w, h) in (("wide", (1344, 768)), ("tall", (768, 1344))):
            src = picks.get(name, {}).get(side)
            if not src:
                continue
            img = Image.open(src).convert("RGB")
            if img.size != (w, h):
                img = img.resize((w, h), Image.LANCZOS)
            img = calm(img)
            a = np.asarray(img)
            file = "scene-%s-%s.webp" % (name, side)
            q = save(img, OUT / file)
            n = notes.get(name, {}).get(side, {})
            spec = {"file": file, "focus": n.get("focus", [0.5, 0.5]), "tone": tone(a), "rim": rim(a), "cover": COVER[side],
                    "glints": n.get("glints", glints(a, name))}
            for k in ("rain", "flash", "bokeh", "steam", "beams", "dust", "petals", "fullRain"):
                if k in n:
                    spec[k] = n[k]
            rooms[name][side] = spec
            print(file, q, (OUT / file).stat().st_size)
    (OUT / "scenes.json").write_text(json.dumps({"version": 1, "rooms": rooms}, separators=(",", ":")))


if __name__ == "__main__":
    main(sys.argv[1])
