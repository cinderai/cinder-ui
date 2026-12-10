import base64
import io
import json
import os
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from candidates import NEGATIVE, PROMPT, post

HERE = Path(__file__).resolve().parent
RIG = json.loads((HERE / "rig.json").read_text())
WORK = Path(os.environ.get("AVATAR_WORK", "/srv/cinder/tmp/avatar/build"))
OUT = Path(os.environ.get("AVATAR_OUT", "/srv/cinder/avatar"))


def b64(im):
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def soft_rect(size, rect, feather):
    x, y, w, h = rect
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).rectangle([x + feather, y + feather, x + w - feather, y + h - feather], fill=255)
    return m.filter(ImageFilter.GaussianBlur(feather / 2.5))


def inpaint(image, mask, prompt, seed, strength, negative="", crop_pad=0, lora_scale=0.8, cfg=6.0):
    png = post("/inpaint", {
        "cfg": cfg,
        "crop_pad": crop_pad,
        "lora": lora_scale,
        "prompt": prompt,
        "negative": ", ".join(p for p in (NEGATIVE, negative) if p),
        "seed": seed,
        "strength": strength,
        "image": b64(image),
        "mask": b64(mask),
    })
    return Image.open(io.BytesIO(png)).convert("RGB")


def blend(base, gen, mask):
    return Image.composite(gen, base, mask)


def fix():
    src = Image.open(RIG["source"]).convert("RGB")
    for step in RIG.get("fixes", []):
        mask = Image.new("L", src.size, 0)
        d = ImageDraw.Draw(mask)
        for poly in step["polys"]:
            d.polygon([tuple(p) for p in poly], fill=255)
        mask = mask.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(6))
        gen = inpaint(src, mask, PROMPT + ", " + step["prompt"], RIG["seed"], step["strength"], step.get("negative", ""), 0, step.get("lora", 0.8))
        src = blend(src, gen, mask)
    WORK.mkdir(parents=True, exist_ok=True)
    src.save(WORK / "base_rgb.png")


def cut():
    from rembg import new_session, remove

    rgb = Image.open(WORK / "base_rgb.png").convert("RGB")
    cut = remove(rgb, session=new_session("isnet-anime"), post_process_mask=True)
    a = np.array(cut.split()[3])
    a[a < 12] = 0
    a[a > 243] = 255
    rgba = rgb.copy()
    rgba.putalpha(Image.fromarray(a))
    rgba.save(WORK / "base.png")


def variant_jobs():
    for group in ("mouth", "eyes", "blush"):
        spec = RIG[group]
        for name, v in spec["variants"].items():
            if v is None:
                continue
            yield group, name, v


def variants(only=None):
    base = Image.open(WORK / "base_rgb.png").convert("RGB")
    vdir = WORK / "variants"
    vdir.mkdir(exist_ok=True)
    for group, name, v in variant_jobs():
        if only and name not in only and group not in only:
            continue
        spec = RIG[group]
        mask = soft_rect(base.size, spec["rect"], spec["feather"])
        for seed in v.get("seeds", [RIG["seed"]]):
            gen = inpaint(base, mask, v["prompt"], seed, v["strength"], v.get("negative", ""), spec.get("crop_pad", 0), spec.get("lora", 0.0), v.get("cfg", 6.0))
            blend(base, gen, mask).save(vdir / ("%s_%s_%d.png" % (group, name, seed)))
            print(group, name, seed, flush=True)


def ring_error(base, img, rect, width):
    x, y, w, h = rect
    a = np.asarray(base.crop((x, y, x + w, y + h)), dtype=np.float32)
    b = np.asarray(img.crop((x, y, x + w, y + h)), dtype=np.float32)
    ring = np.ones((h, w), bool)
    ring[width:-width, width:-width] = False
    return float(np.abs(a - b)[ring].mean())


def pack():
    base_rgb = Image.open(WORK / "base_rgb.png").convert("RGB")
    base = Image.open(WORK / "base.png")
    OUT.mkdir(parents=True, exist_ok=True)
    base.save(OUT / "base.png", optimize=True)
    alpha = base.split()[3]
    picks = RIG["picks"]
    report = {}
    for group, name, v in variant_jobs():
        spec = RIG[group]
        x, y, w, h = spec["rect"]
        src = WORK / "variants" / ("%s_%s_%d.png" % (group, name, picks.get("%s_%s" % (group, name), v.get("seeds", [RIG["seed"]])[0])))
        img = Image.open(src).convert("RGB")
        err = ring_error(base_rgb, img, spec["rect"], max(2, spec["feather"] // 3))
        report["%s_%s" % (group, name)] = round(err, 2)
        if err > 6:
            raise SystemExit("%s %s drifted at the edge: %.2f" % (group, name, err))
        crop = img.crop((x, y, x + w, y + h))
        a = np.asarray(alpha.crop((x, y, x + w, y + h)), dtype=np.float32)
        if group == "blush":
            diff = np.abs(np.asarray(crop, dtype=np.float32) - np.asarray(base_rgb.crop((x, y, x + w, y + h)), dtype=np.float32)).max(axis=2)
            tint = Image.fromarray(np.clip(diff * 8, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(3))
            a = a * np.asarray(tint, dtype=np.float32) / 255
        crop.putalpha(Image.fromarray(a.astype(np.uint8)))
        crop.save(OUT / spec["files"][name], optimize=True)
    for group in ("mouth", "eyes"):
        spec = RIG[group]
        x, y, w, h = spec["rect"]
        for name, v in spec["variants"].items():
            if v is None:
                crop = base.crop((x, y, x + w, y + h))
                crop.save(OUT / spec["files"][name], optimize=True)
    atlas = {
        "version": 1,
        "size": list(base.size),
        "base": "base.png",
        "anchor": RIG["anchor"],
        "mouth": {"rect": RIG["mouth"]["rect"], "feather": RIG["mouth"]["feather"], "visemes": RIG["mouth"]["files"]},
        "eyes": {
            "rect": RIG["eyes"]["rect"],
            "rects": RIG["eyes"]["rects"],
            "split": False,
            "sides": "left and right are image-left and image-right (left = her right eye)",
            "feather": RIG["eyes"]["feather"],
            "states": RIG["eyes"]["files"],
        },
        "blush": {"rect": RIG["blush"]["rect"], "feather": RIG["blush"]["feather"], "file": RIG["blush"]["files"]["on"]},
        "ears": RIG["ears"],
        "tail": RIG["tail"],
        "hair": RIG["hair"],
    }
    (OUT / "atlas.json").write_text(json.dumps(atlas, indent=2))
    print(json.dumps(report))


def paste(base, spec, file, out=None):
    out = out or base.copy()
    x, y, w, h = spec["rect"]
    part = Image.open(OUT / file).convert("RGBA")
    m = soft_rect((w, h), [0, 0, w, h], spec["feather"])
    if spec is RIG["eyes"] and (OUT / "eyes_mask.png").exists():
        m = Image.open(OUT / "eyes_mask.png").split()[3]
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    part.putalpha(Image.fromarray(np.minimum(np.asarray(part.split()[3]), np.asarray(m))))
    layer.paste(part, (x, y))
    return Image.alpha_composite(out, layer)


def frame(base, mouth="closed", eyes="open", blush=False, bg=(40, 40, 48)):
    atlas = json.loads((OUT / "atlas.json").read_text())
    im = base.copy()
    im = paste(im, RIG["mouth"], atlas["mouth"]["visemes"][mouth])
    im = paste(im, RIG["eyes"], atlas["eyes"]["states"][eyes])
    if blush:
        im = paste(im, RIG["blush"], atlas["blush"]["file"])
    flat = Image.new("RGBA", im.size, bg + (255,))
    return Image.alpha_composite(flat, im).convert("RGB")


def overlay(base):
    im = Image.alpha_composite(Image.new("RGBA", base.size, (60, 60, 70, 255)), base)
    d = ImageDraw.Draw(im)
    for group, col in (("mouth", "red"), ("eyes", "cyan"), ("blush", "pink")):
        x, y, w, h = RIG[group]["rect"]
        d.rectangle([x, y, x + w, y + h], outline=col, width=2)
    for x, y, w, h in RIG["eyes"]["rects"].values():
        d.rectangle([x, y, x + w, y + h], outline="yellow", width=1)
    for key, col in (("ears", "orange"), ("tail", "lime"), ("hair", "magenta")):
        polys = [RIG[key]] if "poly" in RIG[key] else RIG[key].values()
        for p in polys:
            d.polygon([tuple(q) for q in p["poly"]], outline=col, width=3)
            px, py = p["pivot"]
            d.ellipse([px - 7, py - 7, px + 7, py + 7], fill=col)
    ax, ay = RIG["anchor"]
    d.line([ax - 12, ay, ax + 12, ay], fill="white", width=2)
    d.line([ax, ay - 12, ax, ay + 12], fill="white", width=2)
    return im.convert("RGB")


def qa():
    base = Image.open(OUT / "base.png").convert("RGBA")
    atlas = json.loads((OUT / "atlas.json").read_text())
    tiles = [("overlay", overlay(base))]
    for v in atlas["mouth"]["visemes"]:
        tiles.append(("mouth " + v, frame(base, mouth=v)))
    for e in atlas["eyes"]["states"]:
        tiles.append(("eyes " + e, frame(base, eyes=e)))
    tiles.append(("blush", frame(base, blush=True)))
    tiles.append(("laugh+happy+blush", frame(base, "laugh", "happy", True)))
    tiles.append(("sad+sad", frame(base, "sad", "sad")))
    cx, cy = atlas["anchor"]
    side, cols = 360, 5
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * side, rows * (side + 20)), "white")
    d = ImageDraw.Draw(sheet)
    for n, (label, im) in enumerate(tiles):
        if label != "overlay":
            box = (cx - 200, cy - 230, cx + 200, cy + 170)
            im = im.crop(box)
        im = im.copy()
        im.thumbnail((side, side))
        x, y = n % cols * side, n // cols * (side + 20)
        sheet.paste(im, (x, y + 20))
        d.text((x + 4, y + 4), label, fill="black")
    sheet.save(OUT / "qa_sheet.jpg", quality=88)
    seq = [("closed", "open"), ("a", "open"), ("o", "open"), ("e", "open"), ("i", "open"), ("closed", "half"),
           ("closed", "closed"), ("closed", "open"), ("smile", "happy"), ("laugh", "happy"), ("laugh", "closed"),
           ("smile", "open"), ("closed", "wide"), ("o", "wide"), ("sad", "sad"), ("closed", "sad"), ("a", "open"),
           ("closed", "open")]
    frames = []
    for n, (m, e) in enumerate(seq):
        f = frame(base, m, e, blush=m in ("laugh", "smile"))
        f.thumbnail((448, 576))
        frames.append(f)
    frames[0].save(OUT / "demo.gif", save_all=True, append_images=frames[1:], duration=260, loop=0)


def review():
    cx, cy = RIG["anchor"]
    box = (cx - 190, cy - 160, cx + 190, cy + 130)
    files = sorted((WORK / "variants").glob("*.png"))
    side, cols = 300, 6
    rows = (len(files) + cols - 1) // cols
    th = int(side * (box[3] - box[1]) / (box[2] - box[0]))
    sheet = Image.new("RGB", (cols * side, rows * (th + 16)), "white")
    d = ImageDraw.Draw(sheet)
    for n, f in enumerate(files):
        im = Image.open(f).convert("RGB").crop(box).resize((side, th))
        x, y = n % cols * side, n // cols * (th + 16)
        sheet.paste(im, (x, y + 16))
        d.text((x + 4, y + 2), f.stem, fill="black")
    sheet.save(WORK / "review.jpg", quality=88)


def preview(repo):
    dest = Path(repo) / "avatar_assets"
    dest.mkdir(exist_ok=True)
    shutil.copy(OUT / "atlas.json", dest / "atlas.json")
    im = Image.open(OUT / "base.png")
    im.thumbnail((256, 330))
    im.save(dest / "preview.png", optimize=True)
    q = Image.open(OUT / "qa_sheet.jpg")
    q.thumbnail((1200, 1200))
    q.save(dest / "qa_sheet.jpg", quality=80)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "fix":
        fix()
    elif cmd == "cut":
        cut()
    elif cmd == "variants":
        variants(sys.argv[2:])
    elif cmd == "pack":
        pack()
    elif cmd == "qa":
        qa()
    elif cmd == "overlay":
        overlay(Image.open(WORK / "base.png").convert("RGBA")).save(WORK / "overlay.jpg")
    elif cmd == "review":
        review()
    elif cmd == "preview":
        preview(sys.argv[2])
