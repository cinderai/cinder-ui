import asyncio
import copy
import dataclasses
import hashlib
import json
import os
import random
import secrets
import selectors
import sys
import time

START = 1767225600.0
MONO = 1000.0


class Clock:
    def __init__(self, start=START, mono=MONO):
        self.start = start
        self.mono0 = mono
        self.m = mono
        self.loop = None

    def time(self):
        return self.start + (self.m - self.mono0)

    def monotonic(self):
        return self.m


CLOCK = Clock()


class VirtualSelector(selectors.DefaultSelector):
    def select(self, timeout=None):
        ready = super().select(0)
        if ready or timeout == 0:
            return ready
        ready = super().select(0.5 if timeout is None else min(timeout, 0.5))
        if ready:
            return ready
        if timeout is None:
            ready = super().select(5)
            if ready:
                return ready
            raise RuntimeError("stuck: nothing to run, no timers, no io")
        loop = CLOCK.loop
        scheduled = [h for h in getattr(loop, "_scheduled", []) if not h._cancelled]
        if os.environ.get("DET_DEBUG"):
            sys.__stderr__.write("advance timeout=%r fds=%d sched=%r\n" % (timeout, len(self.get_map()), [(h._when, h._callback) for h in scheduled][:4]))
        if scheduled:
            CLOCK.m = max(CLOCK.m, min(h._when for h in scheduled))
        elif timeout > 0:
            CLOCK.m += timeout
        return []


def new_loop():
    loop = asyncio.SelectorEventLoop(VirtualSelector())
    CLOCK.loop = loop
    return loop


def install(seed, start=START, mono=MONO, env=None):
    CLOCK.start = start
    CLOCK.mono0 = mono
    CLOCK.m = mono
    time.time = CLOCK.time
    time.monotonic = CLOCK.monotonic
    os.environ["TZ"] = "UTC"
    time.tzset()
    os.environ["MAINTENANCE_FILE"] = "/nonexistent/cinder-parity/maintenance"
    os.environ["MEMORY_REFLECT"] = "0"
    for k, v in (env or {}).items():
        os.environ[k] = str(v)
    random.seed(seed)
    tok = random.Random(seed + 1000003)

    def token_bytes(n=None):
        n = 32 if n is None else n
        return bytes(tok.getrandbits(8) for _ in range(n))

    secrets.token_bytes = token_bytes
    os.urandom = token_bytes
    sql = random.Random(seed + 2000003)

    def sql_random():
        x = sql.getrandbits(64)
        return x - (1 << 64) if x >= (1 << 63) else x

    return sql_random


def blob(data):
    data = bytes(data)
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def plain(x):
    if isinstance(x, (bytes, bytearray, memoryview)):
        return blob(x)
    if dataclasses.is_dataclass(x) and not isinstance(x, type):
        return plain(dataclasses.asdict(x))
    if isinstance(x, dict):
        return {str(k): plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [plain(v) for v in x]
    if isinstance(x, (set, frozenset)):
        return sorted(plain(v) for v in x)
    if x is None or isinstance(x, (str, int, float, bool)):
        return x
    return repr(x)


def schema_sha(tools):
    return hashlib.sha256(json.dumps(tools, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


class Log:
    def __init__(self):
        self.entries = []
        self.schemas = {}

    def add(self, entry):
        self.entries.append(entry)
        return entry

    def take(self):
        out, self.entries = self.entries, []
        return out


class Surface:
    def __init__(self, log):
        self.log = log
        self.next_id = 1000
        self.voice_channel = 55
        self.restricted = set()
        self.ranks = {}

    def new_id(self):
        self.next_id += 1
        return self.next_id

    def note(self, name, args, ret=None):
        self.log.add({"surface": name, "args": plain(list(args)), "ret": plain(ret)})
        return ret

    async def send(self, channel_id, text, reply_to=None):
        return self.note("send", (channel_id, text, reply_to), self.new_id())

    async def say(self, channel_id, text):
        return self.note("say", (channel_id, text), self.new_id())

    async def send_status(self, channel_id, text):
        return self.note("send_status", (channel_id, text), self.new_id())

    async def edit_status(self, channel_id, message_id, text):
        return self.note("edit_status", (channel_id, message_id, text))

    async def send_image(self, channel_id, data, filename, replace=None):
        ret = replace if replace is not None else self.new_id()
        return self.note("send_image", (channel_id, data, filename, replace), ret)

    async def restricted_channel(self, channel_id):
        return self.note("restricted_channel", (channel_id,), channel_id in self.restricted)

    async def standing(self, user_id):
        return self.note("standing", (user_id,), self.ranks.get(user_id, "crew"))

    async def react(self, channel_id, message_id, emoji):
        return self.note("react", (channel_id, message_id, emoji))

    async def start_typing(self, channel_id):
        return self.note("start_typing", (channel_id,))

    async def stop_typing(self, channel_id):
        return self.note("stop_typing", (channel_id,))

    async def voice_channel_of(self, user_id):
        return self.note("voice_channel_of", (user_id,), self.voice_channel)

    async def set_avatar(self, data):
        return self.note("set_avatar", (data,))


class LLM:
    def __init__(self, log, error_types):
        self.log = log
        self.queue = []
        self.errors = error_types
        self.model = "fake"
        self.last_stats = None

    def push(self, line):
        self.queue.append(line)

    async def chat(self, messages, tools=None, think=None, max_tokens=None, temperature=None):
        entry = {"llm": "chat", "messages": plain(copy.deepcopy(list(messages))), "tools": None, "tools_sha": None,
                 "think": think, "max_tokens": max_tokens, "temperature": temperature}
        if tools is not None:
            entry["tools"] = [t["function"]["name"] for t in tools]
            sha = schema_sha(tools)
            entry["tools_sha"] = sha
            self.log.schemas[sha] = plain(copy.deepcopy(tools))
        self.log.add(entry)
        if not self.queue:
            raise self.errors["LLMError"]("script ran out")
        line = self.queue.pop(0)
        if "error" in line:
            raise self.errors[line["error"]](line.get("message", ""))
        return copy.deepcopy(line["reply"])


class DeepSeek:
    def __init__(self, log):
        self.log = log
        self.answers = []

    async def ask(self, question, system=""):
        self.log.add({"deepseek": "ask", "question": question})
        return self.answers.pop(0) if self.answers else "forty two"


class Image:
    def __init__(self, log, error_types):
        self.log = log
        self.results = []
        self.errors = error_types
        self.warm = "sfw"

    async def generate(self, prompt, width=832, height=1216, self_portrait=False, refs=None, ref_scale=None, tier="sfw"):
        self.log.add({"image": "generate", "args": plain({"prompt": prompt, "width": width, "height": height, "self_portrait": self_portrait,
                                                           "refs": refs, "ref_scale": ref_scale, "tier": tier})})
        line = self.results.pop(0) if self.results else {"bytes_text": "png-bytes"}
        if "error" in line:
            raise self.errors[line["error"]](line.get("message", ""))
        return line["bytes_text"].encode()

    async def progress(self):
        return None

    async def load(self):
        self.log.add({"image": "load"})

    async def unload(self):
        self.log.add({"image": "unload"})


class Voice:
    def __init__(self, log):
        self.log = log
        self.channel_id = None

    @property
    def connected(self):
        return self.channel_id is not None

    async def join_vc(self, channel_id):
        self.log.add({"voice": "join_vc", "args": [channel_id]})
        self.channel_id = channel_id

    async def leave_vc(self, reason="asked"):
        self.log.add({"voice": "leave_vc", "args": [reason]})
        self.channel_id = None


class Screen:
    def __init__(self, log):
        self.log = log

    async def shot(self):
        self.log.add({"screen": "shot"})
        return b"screen-png"

    async def clip(self, seconds):
        self.log.add({"screen": "clip", "args": [seconds]})
        return b"mp4-bytes"


class Role:
    def __init__(self, id, name):
        self.id = id
        self.name = name


class Guild:
    def __init__(self, guild_id, roles):
        self.id = guild_id
        self.roles = roles


class Member:
    def __init__(self, log, guild, user_id, name, bot=False, has_role=False, dm="open"):
        self.log = log
        self.guild = guild
        self.id = user_id
        self.display_name = name
        self.name = name
        self.bot = bot
        self.dm = dm
        self.roles = [r for r in guild.roles if r.name == "Cinder crew"] if has_role else []

    async def send(self, text, view=None):
        import discord
        from types import SimpleNamespace
        self.log.add({"dm": self.id, "text": text, "view": type(view).__name__ if view is not None else None, "ok": self.dm == "open"})
        if self.dm == "closed":
            raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Cannot send messages to this user")
        if self.dm == "error":
            raise discord.HTTPException(SimpleNamespace(status=500, reason="Server Error"), "boom")

    async def add_roles(self, role, reason=None):
        self.log.add({"add_role": self.id, "role": role.name, "reason": reason})
        self.roles.append(role)


class Live:
    def text_channels(self):
        return [{"id": "10", "name": "general", "kind": "text"}]

    def voice_channels(self):
        return [{"id": "55", "name": "hangout", "kind": "voice", "people": []}]

    def voice_people(self, channel_id):
        return []

    def members(self, query="", limit=10):
        return []

    def member_name(self, user_id):
        return None

    async def typing(self, channel_id, seconds=8):
        pass

    async def profile(self):
        return {}

    def forget(self):
        pass

    def guild_info(self):
        return {}

    async def ping_now(self):
        return 0

    async def run_setup(self, undo=False):
        return ""


class Lines:
    def __init__(self):
        self.buf = ""
        self.lines = []

    def write(self, s):
        self.buf += s
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            self.lines.append(line)
        return len(s)

    def flush(self):
        pass

    def take(self):
        if self.buf:
            self.lines.append(self.buf)
            self.buf = ""
        out, self.lines = self.lines, []
        return out
