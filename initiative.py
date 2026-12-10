import asyncio
import json
import os
import random
import re
import time
from collections import deque

import life
import memory as mind
import vibe
import watch as sharing
from tools import RunContext, check_send, has_slur, SPICY, LEWD


def env(name, default):
    try:
        return float(os.environ.get(name) or default)
    except ValueError:
        return float(default)


TICK = env("INITIATIVE_TICK", 10)
DEFAULTS = {
    "base": env("INITIATIVE_BASE", 0.004),
    "max_p": env("INITIATIVE_MAX_P", 0.12),
    "gap": env("INITIATIVE_GAP", 40),
    "per_hour": env("INITIATIVE_PER_HOUR", 3),
    "backoff": env("INITIATIVE_BACKOFF", 600),
    "replies": env("TALK_REPLIES", 4),
    "react": env("TALK_REACT", 0.3),
    "quiet_secs": env("TALK_QUIET_SECS", 7200),
    "join_p": env("INITIATIVE_JOIN_P", 0.02),
    "join_hours": env("INITIATIVE_JOIN_HOURS", 3),
    "crowd_secs": env("INITIATIVE_CROWD_SECS", 180),
    "hello_p": env("INITIATIVE_HELLO_P", 0.3),
    "greet_p": env("INITIATIVE_GREET_P", 0.2),
    "voice_p": env("INITIATIVE_VOICE_P", 0.01),
    "voice_gap": env("INITIATIVE_VOICE_GAP", 300),
    "voice_per_hour": env("INITIATIVE_VOICE_PER_HOUR", 6),
    "chime_x": env("INITIATIVE_CHIME_X", 8),
    "chime_max_p": env("INITIATIVE_CHIME_MAX_P", 0.30),
    "chime_gap": env("INITIATIVE_CHIME_GAP", 180),
    "chime_per_hour": env("INITIATIVE_CHIME_PER_HOUR", 6),
}
PRESETS = {
    "quiet": {"base_x": 0.3, "gap": 90},
    "normal": {},
    "chatty": {"base_x": 2.5, "gap": 15, "per_hour": 8},
}
BOUNDS = {"per_hour": (0, 12), "gap": (5, 240), "replies": (0, 10), "react": (0.0, 1.0)}
MOOD_X = {"hyper": 1.8, "chaotic": 1.8, "smug": 1.3, "sassy": 1.3, "sleepy": 0.3, "soft": 1.0, "curious": 1.0}
KINDS = ("start", "chime", "reply", "join", "hello", "greet", "voice", "leave", "quiet")
TABLE = """
CREATE TABLE IF NOT EXISTS initiative_log (
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,
    channel_id INTEGER NOT NULL,
    ok INTEGER NOT NULL,
    reason TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS initiative_log_ts ON initiative_log(ts);
"""
MAINTENANCE_FILE = os.environ.get("MAINTENANCE_FILE", "/srv/cinder/maintenance")
SKIP_NAMES = re.compile(r"start|verify|welcome|rules|announce|log|nsfw|mod|admin|staff|bot|feedback|suggest|ticket", re.I)
SKIP_IDS = {int(x) for x in re.findall(r"\d+", os.environ.get("INITIATIVE_SKIP", ""))}

QUESTION = re.compile(r"\?\s*$|^\W*(?:anyone|anybody|does\s+any|who\s+(?:wants|else|here)|what\s+(?:do|should)\s+(?:we|yall|you\s+guys)|should\s+i|guys)\b", re.I)
LAUGH = re.compile(r"\b(?:lo+l+|lmf?a+o+|ha(?:ha)+h?|rofl|xd+|dead|crying)\b|[\U0001F602\U0001F923\U0001F480]", re.I)
EMOJI = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF]")
HOT = re.compile(r"\b(?:hot\s+take|unpopular\s+opinion|breaking|news|just\s+(?:announced|dropped|came\s+out|leaked)|did\s+(?:you|u|yall|anyone)\s+(?:see|hear)|apparently|guess\s+what|wait\s+what)\b", re.I)
VENT = re.compile(r"\b(sad|depressed|depressing|vent\w*|crying\s+(?:rn|so)|lonely|anxious|anxiety|panic\w*|hate\s+my\s+life|my\s+life\s+sucks|breakup|broke\s+up|funeral|died|passed\s+away|grief|kms|kill\s*my\s*self|suicid\w*|self\s*harm|wanna\s+die|want\s+to\s+die|end\s+it\s+all|unalive\w*|hurt\s+my\s*self)\b", re.I)
AT = re.compile(r"@\w")
TAKE = re.compile(r"\b(?:fav\w*|favou?rite\w*|best|worst|goat|rank\w*|tier\s*list|overrated|underrated|mid|prefer\w*|would\s+(?:you|u)\s+rather|vs\.?|versus|better\s+than|hot\s+take|unpopular\s+opinion|debate|controversial|"
                  r"food|pizza|sushi|ramen|burgers?|tacos?|pasta|snacks?|candy|chocolate|fries|tuna|games?|gaming|anime|manga|cats?|kittens?|music|songs?|albums?|bands?|movies?|shows?)\b|\bor\b.{1,30}\?", re.I)
WORD = re.compile(r"[a-z']{5,}")
DULL = {"about", "their", "there", "would", "could", "should", "really", "always", "never", "people", "thing", "things", "cinder", "running", "being", "after", "where", "which", "while", "joke", "jokes"}

CHIME = ("People here are talking about something you have a real opinion on. Jump in with YOUR OWN specific take: "
         "pick a side, name your actual favorite, give a reason or a joke. Never just agree or say both are good. "
         "One short line, like a friend butting in. Nothing sexual or mean, never @everyone or roles. "
         "If you truly have nothing to add, answer with just SKIP.")
STARTER = ("Nobody pinged you. You decided on your own to say something in this channel. Look at what was just said. "
           "Either comment on it, ask someone a question, or share a random thought or one of your running jokes. "
           "One short line like a friend typing on their phone, no emoji spam, never @everyone or roles, nothing sexual or mean, "
           "don't bring up private things about anyone, don't repeat something you already said. "
           "If there is nothing worth saying, answer with just SKIP.")
VOICE_STARTER = ("You're sitting in a voice call with friends and there's a little pause. Nobody asked you anything. "
                 "If there's a natural thing to say, a reaction, a question to the room or a quick joke about what was just said, say it in one short spoken sentence, no emoji or links. "
                 "Otherwise answer with just SKIP.")
HELLOS = ("hey, mind if i hang out", "hi chat, just lurking", "sup, what are we doing", "hey hey, i'm here", "yo, don't mind me")
GREETS = ("hey {name}", "oh hi {name}", "{name}! hey", "sup {name}", "welcome back {name}")


def clamp(value, low, high):
    return max(low, min(high, value))


class Initiative:
    def __init__(self, memory, clock=time.time, rng=None, maint=None):
        self.memory = memory
        self.clock = clock
        self.rng = rng or random.Random()
        self.maint = maint or MAINTENANCE_FILE
        self.chans = {}
        self.topics = set()
        self.topics_at = None
        self.frozen = None
        memory.db.executescript(TABLE)
        memory.db.commit()
        self.marks = self.load()

    def load(self):
        try:
            data = json.loads(self.memory.get_state("talk_marks") or "{}")
        except ValueError:
            data = {}
        out = {k: {} for k in ("start", "back", "join", "left", "greet", "chime")}
        out.update({k: [] for k in ("hour", "voice", "reply", "chimes")})
        for k in out:
            v = data.get(k)
            if isinstance(out[k], dict) and isinstance(v, dict):
                out[k] = {int(c): float(t) for c, t in v.items()}
            elif isinstance(out[k], list) and isinstance(v, list):
                out[k] = [x for x in v if isinstance(x, list) and len(x) == 2]
        return out

    def save(self):
        now = self.clock()
        m = self.marks
        m["hour"] = [x for x in m["hour"] if now - x[1] < 3600]
        m["voice"] = [x for x in m["voice"] if now - x[1] < 3600]
        m["reply"] = [x for x in m["reply"] if now - x[1] < 600]
        m["chimes"] = [x for x in m["chimes"] if now - x[1] < 3600]
        self.memory.set_state("talk_marks", json.dumps(m))

    def freeze(self):
        self.frozen = None
        self.frozen = {"on": self.on(), "maint": self.maintenance(), "quiet": self.quiet(), "knobs": self.knobs(), "mood": self.mood_x()}

    def thaw(self):
        self.frozen = None

    def on(self):
        if self.frozen:
            return self.frozen["on"]
        return self.memory.get_state("talk") != "off"

    def set_on(self, value):
        self.memory.set_state("talk", "on" if value else "off")

    def preset(self):
        name = self.memory.get_state("talk_preset") or "normal"
        return name if name in PRESETS else "normal"

    def set_preset(self, name):
        if name not in PRESETS:
            raise ValueError("preset is quiet, normal or chatty")
        self.memory.set_state("talk_preset", name)
        self.memory.drop_state("talk_caps")

    def caps(self):
        try:
            data = json.loads(self.memory.get_state("talk_caps") or "{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def set_caps(self, changes):
        held = self.caps()
        for key, value in changes.items():
            if key not in BOUNDS:
                raise ValueError("can't change %s" % key)
            low, high = BOUNDS[key]
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise ValueError("%s must be a number" % key)
            if value != value or not low <= value <= high:
                raise ValueError("%s must be between %s and %s" % (key, low, high))
            held[key] = value
        self.memory.set_state("talk_caps", json.dumps(held))
        return self.knobs()

    def knobs(self):
        if self.frozen:
            return self.frozen["knobs"]
        out = dict(DEFAULTS)
        pre = PRESETS[self.preset()]
        out["base"] *= pre.get("base_x", 1.0)
        for key in ("gap", "per_hour"):
            if key in pre:
                out[key] = pre[key]
        for key, value in self.caps().items():
            if key in BOUNDS:
                out[key] = value
        return out

    def quiet(self, now=None):
        if self.frozen:
            return self.frozen["quiet"]
        until = self.memory.get_state("quiet_until")
        return until is not None and float(until) > (self.clock() if now is None else now)

    def quiet_until(self):
        until = self.memory.get_state("quiet_until")
        return float(until) if until is not None and self.quiet() else None

    def hush(self, now=None):
        now = self.clock() if now is None else now
        self.memory.set_state("quiet_until", now + self.knobs()["quiet_secs"])
        self.log("quiet", 0, True, "told to be quiet", now)

    def unquiet(self, now=None, why="ended"):
        now = self.clock() if now is None else now
        if self.memory.get_state("quiet_until") is not None:
            self.memory.drop_state("quiet_until")
            self.log("quiet", 0, True, why, now)

    def maintenance(self):
        if self.frozen:
            return self.frozen["maint"]
        return os.path.exists(self.maint)

    def allowed(self, kind, channel, now=None):
        now = self.clock() if now is None else now
        if not self.on():
            return False, "off"
        if self.maintenance():
            return False, "maintenance"
        if self.quiet(now):
            return False, "quiet"
        k = self.knobs()
        m = self.marks
        channel = int(channel or 0)
        if kind == "start":
            if m["back"].get(channel, 0) > now:
                return False, "backoff"
            if now - m["start"].get(channel, -1e18) < k["gap"] * 60:
                return False, "gap"
            if sum(1 for _, t in m["hour"] if now - t < 3600) >= k["per_hour"]:
                return False, "hourly cap"
        elif kind == "chime":
            if m["back"].get(channel, 0) > now:
                return False, "backoff"
            if now - m["chime"].get(channel, -1e18) < k["chime_gap"]:
                return False, "chime gap"
            if sum(1 for _, t in m["chimes"] if now - t < 3600) >= k["chime_per_hour"]:
                return False, "chime cap"
        elif kind == "reply":
            if sum(1 for c, t in m["reply"] if c == channel and now - t < 600) >= k["replies"]:
                return False, "reply cap"
        elif kind == "join":
            last = m["join"].get(channel, -1e18)
            wait = k["join_hours"] * 3600 * (2 if m["left"].get(channel, -1e18) > last else 1)
            if now - last < wait or now - m["left"].get(channel, -1e18) < wait:
                return False, "join cooldown"
        elif kind == "voice":
            if m["back"].get(channel, 0) > now:
                return False, "backoff"
            if any(now - t < k["voice_gap"] for _, t in m["voice"]):
                return False, "voice gap"
            if sum(1 for _, t in m["voice"] if now - t < 3600) >= k["voice_per_hour"]:
                return False, "voice cap"
        elif kind == "greet":
            if now - m["greet"].get(channel, -1e18) < 120:
                return False, "greet gap"
        return True, ""

    def mark(self, kind, channel, now=None, reason="sent"):
        now = self.clock() if now is None else now
        channel = int(channel or 0)
        m = self.marks
        if kind == "start":
            if reason == "sent":
                m["start"][channel] = now
            else:
                m["back"][channel] = now + self.knobs()["backoff"]
            if reason != "skip":
                m["hour"].append([channel, now])
        elif kind == "chime":
            if reason == "sent":
                m["chime"][channel] = now
            else:
                m["back"][channel] = now + self.knobs()["chime_gap"]
            if reason != "skip":
                m["chimes"].append([channel, now])
        elif kind == "reply":
            m["reply"].append([channel, now])
        elif kind == "join":
            m["join"][channel] = now
        elif kind == "voice":
            if reason == "skip":
                m["back"][channel] = now + self.knobs()["backoff"]
            else:
                m["voice"].append([channel, now])
        elif kind == "greet":
            m["greet"][channel] = now
        self.save()
        self.log(kind, channel, True, reason, now)

    def left(self, channel, now=None):
        now = self.clock() if now is None else now
        self.marks["left"][int(channel)] = now
        self.save()
        self.log("leave", channel, True, "asked to leave", now)

    def log(self, kind, channel, ok, reason, now=None):
        now = self.clock() if now is None else now
        self.memory.db.execute("INSERT INTO initiative_log(ts, kind, channel_id, ok, reason) VALUES (?,?,?,?,?)",
                               (now, kind, int(channel or 0), int(bool(ok)), str(reason)[:80]))
        self.memory.db.execute("DELETE FROM initiative_log WHERE id <= (SELECT MAX(id) FROM initiative_log) - 2000")
        self.memory.db.commit()

    def skip(self, kind, channel, reason, now=None):
        self.log(kind, channel, False, reason, now)

    def rows(self, limit=20):
        found = self.memory.db.execute("SELECT ts, kind, channel_id, ok, reason FROM initiative_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in found]

    def today(self, now=None):
        now = self.clock() if now is None else now
        start = now - (now % 86400)
        found = self.memory.db.execute("SELECT kind, COUNT(*) AS n FROM initiative_log WHERE ts >= ? AND ok=1 GROUP BY kind", (start,)).fetchall()
        return {r["kind"]: r["n"] for r in found}

    def next_start(self, now=None):
        now = self.clock() if now is None else now
        k = self.knobs()
        hour = sorted(t for _, t in self.marks["hour"] if now - t < 3600)
        soon = now
        if k["per_hour"] < 1:
            return None
        if len(hour) >= k["per_hour"]:
            soon = hour[len(hour) - int(k["per_hour"])] + 3600
        if self.quiet(now):
            soon = max(soon, self.quiet_until() or now)
        return soon

    def mood_x(self):
        if self.frozen:
            return self.frozen["mood"]
        return MOOD_X.get(self.memory.get_state("mood") or "", 1.0)

    def topic_words(self, now):
        if self.topics_at is None or now - self.topics_at > 600:
            self.topics_at = now
            try:
                found = self.memory.db.execute("SELECT text FROM facts WHERE kind='joke' OR about='self' ORDER BY weight DESC LIMIT 40").fetchall()
            except Exception:
                found = []
            self.topics = {w for r in found for w in WORD.findall(r["text"].lower())} - DULL
        return self.topics

    def saw(self, msg, now=None):
        if getattr(msg, "dm", False):
            return
        now = self.clock() if now is None else now
        text = str(msg.text)
        low = text.lower()
        rows = self.chans.get(msg.channel_id)
        if rows is None:
            if len(self.chans) > 300:
                self.chans.pop(next(iter(self.chans)))
            rows = self.chans[msg.channel_id] = deque(maxlen=30)
        rows.append({
            "t": now, "who": msg.author_id, "n": len(text), "mine": False, "voice": bool(msg.via_voice),
            "q": bool(QUESTION.search(text)), "laugh": bool(LAUGH.search(low)) or len(EMOJI.findall(text)) >= 3,
            "hot": bool(HOT.search(low)), "vent": bool(VENT.search(low)),
            "at": bool(AT.search(text)) or bool(getattr(msg, "replied_other", False)),
            "topic": bool(set(WORD.findall(low)) & self.topic_words(now)),
            "take": bool(TAKE.search(low)),
            "new": all(r["who"] != msg.author_id for r in rows),
        })

    def saw_own(self, channel_id, now=None, voice=False):
        now = self.clock() if now is None else now
        rows = self.chans.setdefault(channel_id, deque(maxlen=30))
        rows.append({"t": now, "who": 0, "n": 0, "mine": True, "voice": voice, "q": False, "laugh": False, "hot": False,
                     "vent": False, "at": False, "topic": False, "take": False, "new": False})

    def moment(self, channel_id, now=None, voice=False):
        now = self.clock() if now is None else now
        rows = list(self.chans.get(channel_id) or ())
        if not rows:
            return 0.0
        last = rows[-1]
        age = now - last["t"]
        if last["mine"] or age > 3 * 3600:
            return 0.0
        if any(r["vent"] and now - r["t"] < 600 for r in rows[-6:]):
            return 0.0
        close = [r for r in rows if now - r["t"] <= 30 and not r["mine"]]
        if not self.chiming(channel_id, now) and len({r["who"] for r in close}) == 2 and len(close) >= 3 and any(r["at"] for r in close):
            if all(a["who"] != b["who"] for a, b in zip(close, close[1:])):
                return 0.0
        f = 1.0
        if 10 <= age <= 45:
            if last["q"] and not last["at"]:
                f *= 4.0
            if last["laugh"]:
                f *= 3.0
            if last["hot"]:
                f *= 3.0
            if last["topic"]:
                f *= 2.5
            if last["new"] and len(rows) > 1:
                f *= 2.0
        burst = [r for r in rows if last["t"] - 60 <= r["t"] <= last["t"] and not r["mine"]]
        if len(burst) >= 3 and 20 <= age <= 60:
            f *= 3.0
        wall = last["n"] > 400 or sum(r["n"] for r in rows[-3:] if r["who"] == last["who"] and now - r["t"] < 90) > 600
        if wall:
            f *= 2.0 if voice else 0.1
        if age < 10 and not voice:
            f *= 0.2
        if not voice and sum(1 for r in rows if now - r["t"] <= 60) >= 8:
            f *= 0.3
        return f

    def chiming(self, channel_id, now=None):
        now = self.clock() if now is None else now
        rows = [r for r in (self.chans.get(channel_id) or ()) if now - r["t"] <= 180]
        if not rows or rows[-1]["mine"]:
            return False
        return len({r["who"] for r in rows if r.get("take") and not r["mine"]}) >= 2

    def chance(self, channel_id, now=None, voice=False, chime=False):
        k = self.knobs()
        base = k["voice_p"] if voice else k["base"]
        top = k["max_p"]
        if chime:
            base *= k["chime_x"]
            top = k["chime_max_p"]
        return clamp(base * self.moment(channel_id, now, voice) * self.mood_x() * (sharing.boost() if voice else 1.0), 0.0, top)

    def board(self, now=None):
        now = self.clock() if now is None else now
        k = self.knobs()
        return {
            "on": self.on(), "preset": self.preset(), "presets": list(PRESETS), "quiet": self.quiet(now), "quiet_until": self.quiet_until(),
            "today": self.today(now), "knobs": k, "editable": {key: list(v) for key, v in BOUNDS.items()},
            "hour_used": sum(1 for _, t in self.marks["hour"] if now - t < 3600), "next_start": self.next_start(now),
            "tick": TICK, "log": self.rows(20),
        }


def talk_command(init, owner, mode, now=None):
    now = init.clock() if now is None else now
    if mode != "status":
        if not owner:
            return "owner only sorry"
        if mode in ("on", "off"):
            init.set_on(mode == "on")
        elif mode in PRESETS:
            init.set_preset(mode)
        else:
            return "use on, off, status, quiet, normal or chatty"
    k = init.knobs()
    soon = init.next_start(now)
    wait = None if soon is None else soon - now
    counts = init.today(now)
    return "talking on her own is %s, preset %s, quiet mode %s.\ncaps: %d starts an hour (used %d), %d min gap per channel, %d unprompted replies per channel per 10 min, voice line every %d s max %d an hour.\ntoday: %s\nnext possible start: %s" % (
        "on" if init.on() else "off", init.preset(), "on" if init.quiet(now) else "off",
        k["per_hour"], sum(1 for _, t in init.marks["hour"] if now - t < 3600), k["gap"], k["replies"], k["voice_gap"], k["voice_per_hour"],
        ", ".join("%s %d" % kv for kv in sorted(counts.items())) or "nothing yet",
        "not while the cap is 0" if wait is None else "now" if wait <= 0 else "in %d min" % max(1, wait // 60))


def fine_name(name):
    name = re.sub(r"[^\w .'-]+", "", str(name or "")).strip()
    if not name or len(name) > 24 or has_slur(name) or SPICY.search(name) or LEWD.search(name):
        return ""
    return name


def first_line(text):
    text = re.sub(r"<think>.*?</think>", "", str(text or ""), flags=re.S).strip()
    for line in text.splitlines():
        line = re.sub(r"^(?:cinder\s*\(you\)|you|cinder)\s*:\s*", "", line.strip().strip('"').strip(), flags=re.I).strip()
        if line:
            return line[:300]
    return ""


class Drive:
    def __init__(self, client, clock=time.time, rng=None):
        self.client = client
        self.clock = clock
        self.rng = rng or random.Random()
        self.crowd = {}
        self.was_in = None
        self.mine_leave = False
        self.greeted = {}
        self.busy = False

    @property
    def core(self):
        return self.client.core

    @property
    def init(self):
        return self.core.initiative

    @property
    def voice(self):
        return self.client.voice

    def guild(self):
        return self.client.get_guild(self.client.config.allowed_guild_id)

    def text_ok(self, channel_id):
        if channel_id in SKIP_IDS:
            return False, "skip list"
        guild = self.guild()
        channel = self.client.get_channel(channel_id)
        if guild is None or channel is None or getattr(getattr(channel, "guild", None), "id", None) != guild.id:
            return False, "no channel"
        if str(self.client.memory.get_state("verify_channel") or "") == str(channel_id):
            return False, "start-here"
        if getattr(channel, "nsfw", False) or getattr(channel, "parent", None) is not None and getattr(channel.parent, "nsfw", False):
            return False, "age-restricted"
        if str(getattr(channel, "type", "text")) not in ("text", "news", "public_thread"):
            return False, "not text"
        if SKIP_NAMES.search(getattr(channel, "name", "") or ""):
            return False, "log channel"
        perms = channel.permissions_for(guild.me)
        if not getattr(perms, "send_messages", False) or not getattr(perms, "view_channel", True):
            return False, "can't send"
        return True, ""

    def rooms(self):
        guild = self.guild()
        if guild is None:
            return []
        out = []
        for channel in getattr(guild, "voice_channels", []):
            if channel.id in SKIP_IDS or getattr(channel, "nsfw", False) or channel == getattr(guild, "afk_channel", None):
                continue
            perms = channel.permissions_for(guild.me)
            if not (getattr(perms, "connect", False) and getattr(perms, "speak", False) and getattr(perms, "view_channel", True)):
                continue
            out.append((channel.id, sum(1 for m in channel.members if not m.bot)))
        return out

    def humans_here(self):
        try:
            return self.client.voice_humans()
        except Exception:
            return 0

    async def tick(self):
        if self.busy:
            return
        self.busy = True
        try:
            now = self.clock()
            self.init.freeze()
            await self.watch_voice(now)
            if not await self.voice_side(now):
                await self.text_side(now)
        except Exception as err:
            print("initiative tick failed: %r" % err, flush=True)
        finally:
            self.init.thaw()
            self.busy = False

    async def watch_voice(self, now):
        voice = self.voice
        here = voice.channel_id if voice.connected else None
        if self.was_in is not None and here != self.was_in:
            if not self.mine_leave:
                self.init.left(self.was_in, now)
            self.mine_leave = False
        self.was_in = here
        if here is not None and self.humans_here() == 0:
            self.mine_leave = True
            await voice.leave_vc("nobody left")
            self.init.log("leave", here, True, "nobody left", now)
            self.was_in = None
        seen = set()
        for channel_id, humans in self.rooms():
            if humans >= 2:
                self.crowd.setdefault(channel_id, now)
                seen.add(channel_id)
        for channel_id in list(self.crowd):
            if channel_id not in seen:
                self.crowd.pop(channel_id)

    async def voice_side(self, now):
        voice = self.voice
        init = self.init
        k = init.knobs()
        if voice.connected:
            if self.humans_here() < 2:
                return False
            if not init.allowed("voice", voice.channel_id, now)[0]:
                return False
            p = init.chance(voice.channel_id, now, voice=True)
            if p <= 0 or self.rng.random() >= p:
                return False
            await self.speak_first(voice.channel_id, now)
            return True
        for channel_id, since in sorted(self.crowd.items(), key=lambda kv: kv[1]):
            if now - since < k["crowd_secs"] or not init.allowed("join", channel_id, now)[0]:
                continue
            if self.rng.random() >= k["join_p"]:
                continue
            init.thaw()
            try:
                await voice.join_vc(channel_id)
            except Exception as err:
                init.skip("join", channel_id, "join failed", now)
                print("initiative join failed: %r" % err, flush=True)
                return True
            self.was_in = channel_id
            init.mark("join", channel_id, now, "joined")
            if self.rng.random() < k["hello_p"]:
                await self.say(channel_id, self.rng.choice(HELLOS))
                init.log("hello", channel_id, True, "said hello", now)
            return True
        return False

    async def say(self, channel_id, line):
        surface = self.core.surface
        tools = self.core.agent.tools
        ctx = RunContext(channel_id=channel_id, guild_id=self.client.config.allowed_guild_id, via_voice=True)
        try:
            sent_id = await surface.say(channel_id, line)
        except Exception as err:
            print("initiative say failed: %r" % err, flush=True)
            return
        tools.log_own(ctx, line, sent_id)
        self.init.saw_own(channel_id, self.clock(), voice=True)

    async def greet(self, member, channel_id):
        voice = self.voice
        init = self.init
        now = self.clock()
        if getattr(member, "bot", False) or not voice.connected or channel_id != voice.channel_id:
            return False
        if now - self.greeted.get(member.id, -1e18) < 1800 or not init.allowed("greet", channel_id, now)[0]:
            return False
        if self.rng.random() >= init.knobs()["greet_p"]:
            return False
        name = fine_name(getattr(member, "display_name", ""))
        if not name:
            init.skip("greet", channel_id, "name filtered", now)
            return False
        self.greeted[member.id] = now
        init.mark("greet", channel_id, now, "greeted")
        await self.say(channel_id, self.rng.choice(GREETS).format(name=name))
        return True

    async def moved(self, member, before, after):
        me = getattr(self.client, "user", None)
        if me is not None and member.id == me.id:
            return
        voice = self.voice
        if not voice.connected:
            return
        if self.humans_here() == 0:
            self.mine_leave = True
            here = voice.channel_id
            await voice.leave_vc("nobody left")
            self.init.log("leave", here, True, "nobody left")
            self.was_in = None
            return
        new = getattr(after, "channel", None)
        old = getattr(before, "channel", None)
        if new is not None and new.id == voice.channel_id and (old is None or old.id != new.id):
            await self.greet(member, new.id)

    async def text_side(self, now):
        init = self.init
        voice_here = self.voice.channel_id if self.voice.connected else None
        for channel_id, rows in list(init.chans.items()):
            if channel_id == voice_here or not rows or rows[-1]["voice"]:
                continue
            chime = init.chiming(channel_id, now)
            kind = "chime" if chime else "start"
            if not init.allowed(kind, channel_id, now)[0]:
                continue
            p = init.chance(channel_id, now, chime=chime)
            if p <= 0 or self.rng.random() >= p:
                continue
            ok, why = self.text_ok(channel_id)
            if not ok:
                init.skip(kind, channel_id, why, now)
                init.marks["back"][channel_id] = now + 6 * 3600
                continue
            await self.start(channel_id, now, chime=chime)
            return True
        return False

    async def draft(self, channel_id, ask, voice=False, chime=False):
        core = self.core
        memory = core.memory
        recent = memory.recent(channel_id, 12)
        if not recent or recent[-1].get("is_bot"):
            return None, recent
        lines = "\n".join("%s: %s" % ("Cinder (you)" if r.get("is_bot") else r["author_name"], r["text"][:300]) for r in recent)
        notes = [mind.notes(memory, channel_id, 0, "", recent) or "", vibe.note(memory)]
        if chime:
            notes.append(life.note(memory, recent[-1]["text"], force=True))
        system = "\n\n".join([core.agent.persona.strip()] + [n for n in notes if n] + [ask])
        messages = [{"role": "system", "content": system}, {"role": "user", "content": "Recent chat:\n" + lines + "\n\nYour line, or SKIP:"}]
        gpu = getattr(core.agent, "gpu", None)
        try:
            if gpu is not None:
                await asyncio.wait_for(gpu.ensure("llm"), 60)
            reply = await asyncio.wait_for(core.agent.llm.chat(messages, temperature=1.0, max_tokens=120), 90)
        except Exception as err:
            print("initiative draft failed: %r" % err, flush=True)
            return "", recent
        return first_line(reply.get("content")), recent

    async def start(self, channel_id, now, voice=False, chime=False):
        core = self.core
        init = self.init
        kind = "voice" if voice else "chime" if chime else "start"
        init.thaw()
        lock = core.locks.setdefault(channel_id, asyncio.Lock())
        if lock.locked():
            init.skip(kind, channel_id, "busy", now)
            return
        async with lock:
            core.seen = core.clock()
            text, recent = await self.draft(channel_id, VOICE_STARTER if voice else CHIME if chime else STARTER, voice, chime)
            if text is None:
                init.skip(kind, channel_id, "last message is hers", now)
                init.marks["back"][channel_id] = now + init.knobs()["backoff"]
                return
            if not text or re.match(r"^\W*skip\b", text, re.I):
                init.mark(kind, channel_id, now, "skip")
                return
            humans = [r for r in recent if not r.get("is_bot")]
            ctx = RunContext(channel_id=channel_id, guild_id=core.config.allowed_guild_id, trigger_message_id=0,
                             trigger_text=humans[-1]["text"] if humans else "", via_voice=voice)
            own = core.memory.db.execute("SELECT text FROM messages WHERE is_bot=1 ORDER BY ts DESC, id DESC LIMIT 10").fetchall()
            from core import SHOTS
            ctx.avoid = [r["text"] for r in own] + [pair[1] for pair in SHOTS] + [r["text"] for r in humans[-4:]]
            try:
                check_send(core.memory, channel_id, text, ctx.trigger_text, strict=True)
                out = await core.agent.tools.dispatch("send_message", {"text": text}, ctx)
            except ValueError as err:
                out = "error: %s" % err
            if out.startswith("error") or not ctx.sent:
                print("initiative draft blocked: %s" % out[:120], flush=True)
                init.mark(kind, channel_id, now, "blocked")
                return
            init.mark(kind, channel_id, now, "sent")
            init.saw_own(channel_id, now, voice=voice)
            core.convo.spoke(channel_id, 0)
            core.decider.mark_spoke(channel_id)

    async def speak_first(self, channel_id, now):
        await self.start(channel_id, now, voice=True)
