import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw

SERVER = "http://127.0.0.1:7895"
LIVE = "http://127.0.0.1:7870/progress"

PROMPT = (
    "upper body, front view, facing viewer, looking at viewer, straight-on, symmetrical pose, head tilt none, "
    "both cat ears visible, black cat tail curling up beside her, arms at sides, hood down, "
    "light smile, closed mouth, small fang, eyes open, "
    "cat eyes, amber eyes, golden eyes, large eyes, shiny eyes, eye highlight, clean face, "
    "black cat ears, pink inner ears, black fur on ears, "
    "simple background, solid green background, flat background, full head in frame, space above head"
)
NEGATIVE = (
    "furry, animal nose, cat nose, body fur, whiskers, head out of frame, cropped ears, ears out of frame, head tilt, "
    "mole, beauty mark, black marks on face, scribbles, tear streaks, face stitches, scars, extra pupils, "
    "freckles, facial mark, glowing eyes, gray ears, orange ear tips, white ears"
)
WIDTH, HEIGHT = 896, 1152
LORA = float(__import__("os").environ.get("LORA", "0.5"))


def free_mb():
    for line in open("/proc/meminfo"):
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // 1024
    return 0


def polite():
    while True:
        busy = False
        try:
            busy = json.loads(urllib.request.urlopen(LIVE, timeout=5).read()).get("phase") not in ("idle", None)
        except Exception:
            pass
        if not busy and free_mb() >= 2500:
            return
        print("live job running or low ram, waiting", flush=True)
        time.sleep(10)


def post(path, body):
    polite()
    req = urllib.request.Request(SERVER + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=1800).read()


def sheet(files, out, cols=4, side=384):
    rows = (len(files) + cols - 1) // cols
    s = Image.new("RGB", (cols * side, rows * side), "white")
    d = ImageDraw.Draw(s)
    for n, f in enumerate(files):
        im = Image.open(f).convert("RGB")
        im.thumbnail((side, side))
        x, y = n % cols * side, n // cols * side
        s.paste(im, (x, y))
        d.text((x + 6, y + 6), Path(f).stem, fill="red")
    s.save(out)


def main():
    out = Path(sys.argv[1])
    seeds = [int(a) for a in sys.argv[2:]] or [11, 23, 37, 41, 59, 67, 73, 89]
    out.mkdir(parents=True, exist_ok=True)
    files = []
    for seed in seeds:
        t = time.time()
        png = post("/t2i", {"prompt": PROMPT, "negative": NEGATIVE, "seed": seed, "width": WIDTH, "height": HEIGHT, "lora": LORA})
        f = out / ("seed%d.png" % seed)
        f.write_bytes(png)
        files.append(f)
        print(seed, "%.1fs" % (time.time() - t), flush=True)
    sheet(files, out / "sheet.jpg")


if __name__ == "__main__":
    main()
