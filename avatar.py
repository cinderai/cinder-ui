import array
import asyncio
import io
import json
import math
import re
import struct
import sys
import time
import wave
from pathlib import Path

try:
    import audioop
except ImportError:
    audioop = None

EMOTIONS = ("neutral", "happy", "smug", "sad", "surprised", "laugh", "sleepy", "annoyed")
MOODS = ("hyper", "smug", "sleepy", "sassy", "curious", "chaotic", "soft")
TAGS = {"laugh": "laugh", "giggle": "happy", "sigh": "sad", "gasp": "surprised", "hmm": "smug", "aww": "happy"}
MOOD_FACE = {"hyper": "happy", "smug": "smug", "sleepy": "sleepy", "sassy": "smug", "curious": "neutral", "chaotic": "happy", "soft": "happy"}
ALIASES = {"angry": "annoyed", "mad": "annoyed", "irritated": "annoyed", "wide": "surprised", "shocked": "surprised", "excited": "happy", "joy": "happy", "giggle": "happy", "cheeky": "smug", "sly": "smug", "tired": "sleepy", "bored": "sleepy", "sigh": "sad", "upset": "sad", "blank": "neutral", "calm": "neutral", "lol": "laugh", "laughing": "laugh"}
VISEMES = ("closed", "a", "i", "o", "e", "smile", "sad", "laugh")
EYES = ("open", "half", "closed", "wide", "happy", "sad")
TAG = re.compile(r"\[(laugh|giggle|sigh|gasp|hmm|aww)(?:s|ing)?\]", re.I)
FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\.png$")
HZ = 50
MAX_ENV = 90 * HZ
STATEFUL = ("speak", "idle", "thinking", "listening")


def resolve(name, allowed=EMOTIONS):
    key = re.sub(r"[^a-z]", "", str(name or "").lower())
    key = ALIASES.get(key, key)
    return key if key in allowed else None


def now_ms():
    return int(time.time() * 1000)


def rms(chunk, width):
    if audioop is not None:
        return audioop.rms(chunk, width)
    if width != 2:
        return 0
    a = array.array("h")
    a.frombytes(chunk[:len(chunk) // 2 * 2])
    if sys.byteorder == "big":
        a.byteswap()
    return math.sqrt(sum(x * x for x in a) / len(a)) if a else 0


def envelope(wav, hz=HZ, gate=0.1, attack=0.65, release=0.3):
    try:
        with wave.open(io.BytesIO(wav)) as w:
            channels, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
            raw = w.readframes(w.getnframes())
    except (wave.Error, EOFError, ValueError, struct.error):
        return []
    if not rate or width not in (1, 2, 3, 4):
        return []
    step = max(1, rate // hz) * channels * width
    levels = [rms(raw[i:i + step], width) for i in range(0, min(len(raw), step * MAX_ENV), step)]
    loud = sorted(v for v in levels if v > 0)
    if not loud:
        return [0.0] * len(levels)
    ref = loud[min(len(loud) - 1, int(len(loud) * 0.95))] or 1
    out = []
    last = 0.0
    for v in levels:
        x = min(1.0, v / ref)
        x = 0.0 if x < gate else (x - gate) / (1 - gate)
        last += (x - last) * (attack if x > last else release)
        out.append(round(last, 3))
    return out


def guess(n_chars, seed=7):
    n = max(HZ // 2, min(MAX_ENV, int(n_chars * 3.4)))
    out = []
    for i in range(n):
        x = abs(math.sin(i * 0.55 + seed)) * (0.55 + 0.45 * abs(math.sin(i * 0.13 + seed * 3)))
        out.append(round(0.0 if i % 23 > 19 else x, 3))
    return out


def plain_len(text):
    return len(re.sub(r"\s+", " ", TAG.sub(" ", text or "")).strip())


def feel(text, mood=None):
    m = TAG.search(text or "")
    if m:
        tag = m.group(1).lower()
        return TAGS[tag], tag
    return MOOD_FACE.get(mood, "neutral"), None


def clean(ev):
    if not isinstance(ev, dict):
        return None
    kind = ev.get("type")
    t = ev.get("t") if isinstance(ev.get("t"), int) else now_ms()
    if kind == "speak":
        env = [round(min(1.0, max(0.0, float(x))), 3) for x in (ev.get("env") or [])[:MAX_ENV]]
        out = {"t": t, "type": "speak", "text_len": int(ev.get("text_len") or 0), "env": env,
               "emotion": ev.get("emotion") if ev.get("emotion") in EMOTIONS else "neutral",
               "start_ms": int(ev.get("start_ms") or t)}
        if ev.get("tag") in TAGS:
            out["tag"] = ev["tag"]
        if ev.get("mood") in MOODS:
            out["mood"] = ev["mood"]
        return out
    if kind in ("idle", "thinking"):
        return {"t": t, "type": kind}
    if kind == "mood":
        return {"t": t, "type": "mood", "mood": ev.get("mood")} if ev.get("mood") in MOODS else None
    if kind == "listening":
        who = re.sub(r"[\x00-\x1f\x7f<>]", "", str(ev.get("who") or ""))[:32]
        return {"t": t, "type": "listening", "who": who}
    if kind == "react":
        emoji = re.sub(r"[\x00-\x1f\x7f<>]", "", str(ev.get("emoji") or ""))[:16]
        return {"t": t, "type": "react", "emoji": emoji} if emoji else None
    if kind == "emotion":
        if ev.get("emotion") not in EMOTIONS:
            return None
        return {"t": t, "type": "emotion", "emotion": ev["emotion"], "ms": max(500, min(15000, int(ev.get("ms") or 3500)))}
    return None


def sse(ev):
    return ("data: %s\n\n" % json.dumps(ev, separators=(",", ":"))).encode()


class Sub:
    def __init__(self, size):
        self.q = asyncio.Queue(size)
        self.dead = False

    def end(self):
        self.dead = True
        while not self.q.empty():
            self.q.get_nowait()
        self.q.put_nowait(None)


class Bus:
    def __init__(self, size=64, clock=time.time, keep_s=60):
        self.subs = set()
        self.size = size
        self.clock = clock
        self.keep = keep_s
        self.mood = None
        self.last = None
        self.loop = None
        self.until = 0.0
        self.pin = None

    def pinned(self):
        if self.pin and self.clock() < self.pin[1]:
            return self.pin[0]
        self.pin = None
        return None

    def live(self):
        return bool(self.subs)

    def replay(self):
        out = []
        now = int(self.clock() * 1000)
        if self.mood:
            out.append({"t": now, "type": "mood", "mood": self.mood})
        last = self.last
        if last and now - last["t"] < self.keep * 1000:
            if last["type"] != "speak" or last["start_ms"] + len(last["env"]) * 1000 // HZ > now:
                out.append(dict(last, t=now))
        return out

    def subscribe(self):
        self.loop = asyncio.get_running_loop()
        sub = Sub(self.size)
        for ev in self.replay():
            sub.q.put_nowait(ev)
        self.subs.add(sub)
        return sub

    def drop(self, sub):
        sub.dead = True
        self.subs.discard(sub)

    def close(self):
        for sub in list(self.subs):
            sub.end()
            self.subs.discard(sub)

    def publish(self, ev):
        ev = clean(ev)
        if ev is None:
            return False
        if ev["type"] == "emotion":
            self.pin = None
        if ev["type"] == "mood":
            self.mood = ev["mood"]
        elif ev["type"] in STATEFUL:
            self.last = ev
        if not self.subs:
            return False
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if self.loop is not None and running is not self.loop:
            self.loop.call_soon_threadsafe(self.push, ev)
        else:
            self.push(ev)
        return True

    def push(self, ev):
        for sub in list(self.subs):
            try:
                sub.q.put_nowait(ev)
            except asyncio.QueueFull:
                self.drop(sub)
                sub.end()


bus = Bus()


def oops(where, err):
    print("avatar: %s failed: %r" % (where, err), flush=True)


def speaking(wav, text, start_ms=None, to=None):
    to = to or bus
    try:
        if not to.live():
            return None
        emotion, tag = feel(text, to.mood)
        if tag is None and to.pinned():
            emotion = to.pinned()
        n = plain_len(text)
        env = envelope(wav) or guess(n)
        start = start_ms if start_ms is not None else now_ms()
        to.until = start / 1000 + len(env) / HZ
        ev = {"type": "speak", "text_len": n, "emotion": emotion, "env": env, "start_ms": start}
        if tag:
            ev["tag"] = tag
        to.publish(ev)
        return ev
    except Exception as err:
        oops("speak", err)


def send(kind, to=None, **info):
    try:
        return (to or bus).publish(dict(info, type=kind))
    except Exception as err:
        oops(kind, err)
        return False


def done(to=None):
    return send("idle", to)


def settle(to=None):
    to = to or bus
    if to.last is None or to.last["type"] != "thinking":
        return False
    return send("idle", to)


def thinking(to=None):
    return send("thinking", to)


def listening(who, to=None):
    to = to or bus
    if not to.live():
        return False
    return send("listening", to, who=who)


def react(emoji, to=None):
    return send("react", to, emoji=emoji)


def express(name, seconds=6, to=None):
    to = to or bus
    emotion = resolve(name)
    if emotion is None:
        return None
    ms = max(1000, min(15000, int(float(seconds) * 1000)))
    send("emotion", to, emotion=emotion, ms=ms)
    to.pin = (emotion, to.clock() + ms / 1000)
    return emotion


def mood(name, to=None):
    to = to or bus
    if name == to.mood:
        return False
    return send("mood", to, mood=name)


def png_info(path):
    with open(path, "rb") as f:
        head = f.read(33)
    if len(head) < 33 or head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    w, h = struct.unpack(">II", head[16:24])
    return w, h, head[25]


def files(atlas):
    out = set()

    def add(v):
        if isinstance(v, str):
            out.add(v)
        elif isinstance(v, dict):
            for x in v.values():
                add(x)

    if not isinstance(atlas, dict):
        return out
    add(atlas.get("base"))
    for part, key in (("mouth", "visemes"), ("eyes", "states")):
        sec = atlas.get(part)
        if isinstance(sec, dict):
            add(sec.get(key))
            add(sec.get("mask"))
    blush = atlas.get("blush")
    if isinstance(blush, dict):
        add(blush.get("file"))
    return {f for f in out if FILE.match(f) and ".." not in f}


def is_rect(r, size):
    return (isinstance(r, list) and len(r) == 4 and all(isinstance(x, int) for x in r) and r[2] > 0 and r[3] > 0
            and r[0] >= 0 and r[1] >= 0 and r[0] + r[2] <= size[0] and r[1] + r[3] <= size[1])


def is_point(p):
    return isinstance(p, list) and len(p) == 2 and all(isinstance(x, (int, float)) for x in p)


def union(a, b):
    x, y = min(a[0], b[0]), min(a[1], b[1])
    return [x, y, max(a[0] + a[2], b[0] + b[2]) - x, max(a[1] + a[3], b[1] + b[3]) - y]


def check(folder):
    folder = Path(folder)
    bad = []
    try:
        atlas = json.loads((folder / "atlas.json").read_text())
    except (OSError, ValueError) as err:
        return ["atlas.json: %s" % err]
    if not isinstance(atlas, dict):
        return ["atlas.json is not an object"]
    if atlas.get("version") != 1:
        bad.append("version must be 1")
    size = atlas.get("size")
    if not (isinstance(size, list) and len(size) == 2 and all(isinstance(x, int) and x > 0 for x in size)):
        return bad + ["size must be [W,H] positive ints"]

    def png(name, want, where):
        if not isinstance(name, str) or not FILE.match(name) or ".." in name:
            bad.append("%s: bad file name %r" % (where, name))
            return
        p = folder / name
        try:
            info = png_info(p)
        except OSError:
            bad.append("%s: %s missing" % (where, name))
            return
        if info is None:
            bad.append("%s: %s is not a png" % (where, name))
            return
        if info[2] not in ((0, 2, 4, 6) if where.endswith("mask") else (4, 6)):
            bad.append("%s: %s has no alpha (RGBA wanted)" % (where, name))
        if want and list(info[:2]) != list(want):
            bad.append("%s: %s is %dx%d, wanted %dx%d" % (where, name, info[0], info[1], want[0], want[1]))

    png(atlas.get("base"), size, "base")
    if not is_point(atlas.get("anchor")):
        bad.append("anchor must be [x,y]")
    mouth = atlas.get("mouth")
    if not isinstance(mouth, dict) or not is_rect(mouth.get("rect"), size):
        bad.append("mouth.rect missing or outside the image")
    else:
        if not isinstance(mouth.get("feather"), (int, float)) or mouth["feather"] < 0:
            bad.append("mouth.feather must be a number >= 0")
        vis = mouth.get("visemes") if isinstance(mouth.get("visemes"), dict) else {}
        for k in VISEMES:
            if k not in vis:
                bad.append("mouth.visemes.%s missing" % k)
            else:
                png(vis[k], mouth["rect"][2:], "mouth.visemes.%s" % k)
        if mouth.get("mask") is not None:
            png(mouth["mask"], mouth["rect"][2:], "mouth.mask")
    eyes = atlas.get("eyes")
    rects = eyes.get("rects") if isinstance(eyes, dict) else None
    if not isinstance(rects, dict) or not all(is_rect(rects.get(s), size) for s in ("left", "right")):
        bad.append("eyes.rects.left/right missing or outside the image")
    else:
        if not isinstance(eyes.get("feather"), (int, float)) or eyes["feather"] < 0:
            bad.append("eyes.feather must be a number >= 0")
        split = bool(eyes.get("split"))
        states = eyes.get("states") if isinstance(eyes.get("states"), dict) else {}
        for k in EYES:
            v = states.get(k)
            where = "eyes.states.%s" % k
            if v is None:
                bad.append(where + " missing")
            elif isinstance(v, dict):
                for side in ("left", "right"):
                    png(v.get(side), rects[side][2:], "%s.%s" % (where, side))
            elif split:
                if rects["left"][2:] != rects["right"][2:]:
                    bad.append(where + ": one file for both eyes needs same size rects, use {left,right}")
                png(v, rects["left"][2:], where)
            else:
                png(v, union(rects["left"], rects["right"])[2:], where)
        mask = eyes.get("mask")
        if isinstance(mask, dict):
            for side in ("left", "right"):
                png(mask.get(side), rects[side][2:], "eyes.mask.%s mask" % side)
        elif mask is not None:
            single = split or any(isinstance(v, dict) for v in states.values())
            png(mask, rects["left"][2:] if single else union(rects["left"], rects["right"])[2:], "eyes.mask")
    blush = atlas.get("blush")
    if blush is not None:
        if not isinstance(blush, dict) or not is_rect(blush.get("rect"), size):
            bad.append("blush.rect missing or outside the image")
        else:
            png(blush.get("file"), blush["rect"][2:], "blush")

    def region(sec, where, segments=False):
        if not isinstance(sec, dict):
            bad.append(where + " must be an object")
            return
        poly = sec.get("poly")
        if not (isinstance(poly, list) and len(poly) >= 3 and all(is_point(p) for p in poly)):
            bad.append(where + ".poly needs 3+ [x,y] points")
        if not is_point(sec.get("pivot")):
            bad.append(where + ".pivot must be [x,y]")
        if segments and not (isinstance(sec.get("segments"), int) and sec["segments"] >= 1):
            bad.append(where + ".segments must be an int >= 1")

    ears = atlas.get("ears")
    if ears is not None:
        for side in ("left", "right"):
            if isinstance(ears, dict) and side in ears:
                region(ears[side], "ears." + side)
    if atlas.get("tail") is not None:
        region(atlas["tail"], "tail", True)
    if atlas.get("hair") is not None:
        region(atlas["hair"], "hair")
    return bad


def main(argv):
    if len(argv) != 3 or argv[1] != "check":
        print("usage: python avatar.py check <dir>")
        return 2
    bad = check(argv[2])
    for line in bad:
        print(line)
    print("ok" if not bad else "%d problems" % len(bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
