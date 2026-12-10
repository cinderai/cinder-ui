import base64
import io
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import outfits as O

BG = (130, 205, 130)
SERVER = "http://127.0.0.1:7895"
BELL = (447, 743, 30, 34)
EDGE_Y = 708


def load(src):
    return Image.open(src).convert("RGBA")


def fills(im):
    arr = np.asarray(im).astype(np.float32)
    v = O.hsv_v(arr[..., :3])
    solid = arr[..., 3] > 127
    free = solid & ~O.grow((v < 0.16) & solid, 3)
    return solid, O.fill(free, O.HAIR_SEEDS), O.fill(free, [(30, 900), (40, 780), (20, 1000)])


def edit_mask(im):
    solid, hair, tail = fills(im)
    h, w = solid.shape
    ys = np.arange(h)[:, None] * np.ones((1, w))
    keep = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(keep)
    cx, cy, rx, ry = BELL
    d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=255)
    protect = np.asarray(keep) > 0
    block = O.grow(hair, 5) | O.grow(tail, 5) | protect
    return solid & (ys >= EDGE_Y) & ~block, protect


def soft(mask, px=2.0):
    blur = np.asarray(Image.fromarray((mask * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(px))).astype(np.float32) / 255.0
    return np.minimum(blur, mask.astype(np.float32))


def gen_input(im, edit, protect):
    base = Image.new("RGB", im.size, BG)
    base.paste(im, mask=im.getchannel("A"))
    wide = O.grow(edit, 9) & ~protect
    solid = np.asarray(im)[..., 3] > 127
    mask = Image.fromarray(((wide & solid) * 255).astype(np.uint8))
    return base, mask


def enc(img, mode="PNG"):
    buf = io.BytesIO()
    img.save(buf, mode)
    return base64.b64encode(buf.getvalue()).decode()


HOST = "user@cinder-host"
PROBE = (
    "j=$(journalctl -u cinder-cs --since -90sec --no-pager | grep -c 'llm timed out\\|making room for the llm failed'); "
    "p=$(curl -s -m4 localhost:7870/progress | grep -o '\"phase\":\"[a-z]*\"'); "
    "m=$(free -m | awk '/^Mem:/{print $7}'); echo $j $m $p"
)


def stop_server():
    subprocess.run(["ssh", HOST, "pkill -f 'uvicorn [a]vatar_server'"], timeout=60)


def busy():
    out = subprocess.run(["ssh", HOST, PROBE], capture_output=True, text=True, timeout=60).stdout.split()
    if len(out) < 3:
        return "no probe"
    bad, mem, phase = int(out[0]), int(out[1]), out[2]
    if bad > 0 or mem < 1500:
        stop_server()
        raise SystemExit("abort: llm trouble %d, free %d MB, server stopped" % (bad, mem))
    if "idle" not in phase:
        return phase
    return ""


def wait_quiet(limit=900):
    start = time.time()
    while True:
        why = busy()
        if not why:
            return
        print("waiting:", why, flush=True)
        if time.time() - start > limit:
            stop_server()
            raise SystemExit("still busy: %s" % why)
        time.sleep(20)


def request(path, body):
    req = urllib.request.Request(SERVER + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=900) as r:
        return r.read()


def generate(im, edit, protect, spec, seed, strength):
    wait_quiet()
    base, mask = gen_input(im, edit, protect)
    body = dict(
        prompt=spec["prompt"],
        negative=spec.get("negative", ""),
        seed=seed,
        strength=strength,
        steps=spec.get("steps", 30),
        cfg=spec.get("cfg", 6.0),
        image=enc(base),
        mask=enc(mask),
        lora=0.0,
        bare=True,
    )
    return Image.open(io.BytesIO(request("/inpaint", body))).convert("RGB")


def leak(gen, edit):
    arr = np.asarray(gen).astype(np.float32)
    near = (np.abs(arr - np.array(BG, np.float32)).sum(axis=2) < 40) & edit
    return near.sum() / max(1, edit.sum())


def heal(new, edit):
    near = (np.abs(new - np.array(BG, np.float32)).sum(axis=2) < 40) & edit
    bad = O.grow(near, 5) & edit
    if not bad.any():
        return new
    out = new.copy()
    todo = bad.copy()
    for _ in range(80):
        if not todo.any():
            break
        ok = ~todo
        acc = np.zeros_like(out)
        cnt = np.zeros(todo.shape, np.float32)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            sh = np.roll(np.roll(ok, dy, 0), dx, 1)
            col = np.roll(np.roll(out, dy, 0), dx, 1)
            acc += col * sh[..., None]
            cnt += sh
        grab = todo & (cnt > 0)
        out[grab] = acc[grab] / cnt[grab][:, None]
        todo &= ~grab
    return out


NO_BELL = {"flannel", "yukata", "wintercoat", "turtleknit"}


def spots(arr, edit, bell=True):
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    green = (g - r > 22) & (g - b > 22) & (g > 90)
    gold = (r > 90) & ((r - b) > 0.35 * r) & (g > r * 0.5) & (g < r * 0.95)
    box = np.zeros(edit.shape, bool)
    box[725:880, 385:515] = True
    hit = gold & box & edit
    if hit.sum() < 120 or not bell:
        hit = hit & False
    return (O.grow(green & edit, 5) | O.grow(hit, 17)) & edit


def patch(arr, bad):
    out = arr.copy()
    todo = bad.copy()
    for _ in range(120):
        if not todo.any():
            break
        ok = ~todo
        acc = np.zeros_like(out)
        cnt = np.zeros(todo.shape, np.float32)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            sh = np.roll(np.roll(ok, dy, 0), dx, 1)
            acc += np.roll(np.roll(out, dy, 0), dx, 1) * sh[..., None]
            cnt += sh
        grab = todo & (cnt > 0)
        out[grab] = acc[grab] / cnt[grab][:, None]
        todo &= ~grab
    return out


def compose(im, gen, edit, tone=1.0):
    base = np.asarray(im).astype(np.float32)
    new = heal(np.asarray(gen).astype(np.float32), edit)
    m = soft(edit)[..., None]
    out = base.copy()
    out[..., :3] = base[..., :3] * (1 - m) + new * m
    res = np.clip(out + 0.5, 0, 255).astype(np.uint8)
    res[..., 3] = base[..., 3].astype(np.uint8)
    keep = ~edit
    res[keep] = base[keep].astype(np.uint8)
    return Image.fromarray(res, "RGBA")


def sheet(files, out, cols=6, cell=(300, 380)):
    rows = (len(files) + cols - 1) // cols
    img = Image.new("RGB", (cols * cell[0], rows * cell[1]), (24, 24, 28))
    d = ImageDraw.Draw(img)
    for i, f in enumerate(files):
        t = Image.open(f).convert("RGBA")
        bg = Image.new("RGBA", t.size, (120, 150, 130, 255))
        bg.alpha_composite(t)
        t = bg.convert("RGB").crop((0, 560, 896, 1152)).resize((cell[0], int(cell[0] * 592 / 896)))
        x, y = (i % cols) * cell[0], (i // cols) * cell[1]
        img.paste(t, (x, y + 24))
        d.text((x + 6, y + 6), Path(f).stem, fill=(235, 235, 235))
    img.save(out)


def main():
    cmd = sys.argv[1]
    im = load(sys.argv[2])
    edit, protect = edit_mask(im)
    if cmd == "mask":
        arr = np.asarray(im.convert("RGB")).copy()
        arr[edit] = (arr[edit] * 0.5 + np.array([255, 255, 0]) * 0.5).astype(np.uint8)
        arr[protect] = (arr[protect] * 0.5 + np.array([255, 0, 0]) * 0.5).astype(np.uint8)
        Image.fromarray(arr).crop((0, 600, 896, 1152)).save(sys.argv[3])
    elif cmd == "run":
        specs = json.load(open(sys.argv[3]))
        out = Path(sys.argv[4])
        out.mkdir(parents=True, exist_ok=True)
        names = sys.argv[5].split(",")
        seeds = [int(s) for s in sys.argv[6].split(",")]
        strength = float(sys.argv[7]) if len(sys.argv) > 7 else 1.0
        for name in names:
            for seed in seeds:
                t = time.time()
                gen = generate(im, edit, protect, specs[name], seed, strength)
                res = compose(im, gen, edit)
                res.save(out / f"{name}-{seed}.png")
                print(name, seed, "leak %.3f" % leak(gen, edit), "%.0fs" % (time.time() - t), flush=True)
                time.sleep(15)
    elif cmd == "fix":
        src, dst = Path(sys.argv[3]), Path(sys.argv[4])
        dst.mkdir(parents=True, exist_ok=True)
        base = np.asarray(im)
        for f in sys.argv[5:]:
            res = np.asarray(Image.open(src / f).convert("RGBA")).astype(np.float32)
            bad = spots(res[..., :3], edit, f.split("-")[0] not in NO_BELL)
            fixed = patch(res[..., :3], bad)
            blur = np.asarray(Image.fromarray(np.clip(fixed, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(2.5))).astype(np.float32)
            res[..., :3] = np.where(bad[..., None], blur, fixed)
            out = np.clip(res + 0.5, 0, 255).astype(np.uint8)
            out[..., 3] = base[..., 3]
            out[~edit] = base[~edit]
            Image.fromarray(out, "RGBA").save(dst / f.split("-")[0] + ".png" if False else dst / (f.split("-")[0] + ".png"))
            print(f, int(bad.sum()))
    elif cmd == "sheet":
        sheet(sys.argv[4:], sys.argv[3])


if __name__ == "__main__":
    main()
