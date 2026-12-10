import asyncio
import contextvars
import hashlib
import math
import os
import re
import sys
import time
from collections import Counter, deque

RESULTS = ("answered", "quiet", "skipped", "ignored", "failed")

PATTERNS = [
    re.compile(r"[\w-]{24,}\.[\w-]{6}\.[\w-]{27,}"),
    re.compile(r"\bsk-[\w-]{8,}"),
    re.compile(r"\b(Bearer|Bot)\s+[\w.~+/=-]{20,}", re.I),
    re.compile(r"\b([\w-]*(?:token|key|secret|password|passwd)[\w-]*)(\s*[=:]\s*|\"\s*:\s*\"|'\s*:\s*')([^\s\"',;&]+)", re.I),
]
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class Redactor:
    def __init__(self, values=()):
        self.values = sorted({v for v in values if v and len(v) >= 6}, key=len, reverse=True)

    def __call__(self, line):
        line = ANSI.sub("", line)
        for v in self.values:
            line = line.replace(v, "[hidden]")
        for i, pat in enumerate(PATTERNS):
            if i == 3:
                line = pat.sub(lambda m: m.group(1) + m.group(2) + "[hidden]", line)
            elif i == 2:
                line = pat.sub(lambda m: m.group(1) + " [hidden]", line)
            else:
                line = pat.sub("[hidden]", line)
        return line


BLOCKS = [
    (re.compile(r"can't (say|use) that word", re.I), "slur filter"),
    (re.compile(r"repeats what they said", re.I), "echo of their message"),
    (re.compile(r"already said that", re.I), "repeating herself"),
    (re.compile(r"no @everyone|no invite links|role pings", re.I), "mention or invite filter"),
    (re.compile(r"(is|are) off right now", re.I), "switch is off"),
    (re.compile(r"slow down|too soon|too recently|few minutes ago|twice an hour|wait a bit", re.I), "rate limit"),
    (re.compile(r"not posting that kind", re.I), "picture filter"),
    (re.compile(r"private, not going there|no logins in links|only ports|only http", re.I), "unsafe link"),
    (re.compile(r"too close to .*name|can't use that name", re.I), "name filter"),
]
WEB_TOOLS = ("web_search", "fetch_page", "image_search", "post_web_image", "set_avatar_from_url", "set_banner_from_url")


def blocked_reason(out):
    for pattern, reason in BLOCKS:
        if pattern.search(out or ""):
            return reason
    return None


class Board:
    def __init__(self, clock=time.time):
        self.clock = clock
        self.heard = deque(maxlen=50)
        self.decisions = deque(maxlen=50)
        self.logs = deque(maxlen=1000)
        self.hours = {}
        self.busy = {}
        self.packets = {}
        self.vram = deque(maxlen=360)
        self.turns = deque(maxlen=20)
        self.tools = {}
        self.blocked = deque(maxlen=50)
        self.web_calls = deque(maxlen=50)
        self.redact = Redactor()

    def add(self, kind, text="", **info):
        now = self.clock()
        if kind == "heard":
            self.heard.append({"ts": now, "name": info.get("name", "?"), "text": text, "ms": info.get("ms"), "whisper_ms": info.get("whisper_ms")})
        elif kind == "decision":
            result = info.get("result") or "failed"
            channel = str(info.get("channel") or "")
            self.decisions.append({
                "ts": now,
                "author": info.get("author", "?"),
                "channel": channel,
                "direct": bool(info.get("direct")),
                "result": result,
                "rounds": info.get("rounds", 0),
                "tools": list(info.get("tools") or []),
                "ms": info.get("ms"),
            })
            hour = int(now // 3600)
            self.hours.setdefault(hour, Counter())[result] += 1
            if channel and result != "ignored":
                self.busy.setdefault(hour, Counter())[channel] += 1
            for book in (self.hours, self.busy):
                for old in [h for h in book if h <= hour - 24]:
                    del book[old]
        elif kind == "packets":
            for name, n in (info.get("counts") or {}).items():
                row = self.packets.setdefault(name, {"last": 0, "total": 0, "at": now})
                row["last"] = n
                row["total"] += n
                row["at"] = now
        elif kind == "turn":
            row = {"ts": now, "name": info.get("name", "?")}
            for key in ("cut", "whisper", "brain", "tts", "total"):
                row[key] = finite(info.get(key), 1000)
            self.turns.append(row)
        elif kind == "tool":
            self.tool(info.get("name", "?"), text, info.get("ms"))
        else:
            self.log("[%s] %s" % (kind, text))

    def tool(self, name, out, ms=None):
        now = self.clock()
        row = self.tools.setdefault(name, {"calls": 0, "errors": 0, "blocked": 0, "last_error": None, "last_at": None, "ms": 0})
        row["calls"] += 1
        row["last_at"] = now
        row["ms"] += ms or 0
        out = str(out or "")
        failed = out.startswith("error:")
        reason = blocked_reason(out)
        if failed:
            row["errors"] += 1
            row["last_error"] = self.redact(out[:200])
        if reason:
            row["blocked"] += 1
            self.blocked.append({"ts": now, "tool": name, "reason": reason})
        if name in WEB_TOOLS:
            self.web_calls.append({"ts": now, "tool": name, "ok": not failed and not reason, "ms": ms})

    def log(self, line):
        line = self.redact(line.rstrip("\r\n"))
        if line.strip():
            self.logs.append(line)

    def per_hour(self):
        now = int(self.clock() // 3600)
        out = []
        for hour in range(now - 23, now + 1):
            c = self.hours.get(hour, Counter())
            out.append(dict({"hour": hour * 3600}, **{r: c.get(r, 0) for r in RESULTS}))
        return out

    def busiest(self, top=8):
        total = Counter()
        for c in self.busy.values():
            total.update(c)
        return total.most_common(top)


board = Board()
used = contextvars.ContextVar("cinder_tools", default=None)


def record_event(kind, text="", **info):
    try:
        board.add(kind, text, **info)
    except Exception as err:
        board.log("record_event failed: %r" % err)


async def watch(msg, run):
    names = []
    info = {"direct": False, "rounds": 0}
    token = used.set(names)
    start = time.monotonic()
    result = "failed"
    try:
        result = await run(msg, info)
        return result
    finally:
        used.reset(token)
        record_event(
            "decision",
            author=msg.author_name,
            channel=msg.channel_id,
            direct=info["direct"],
            result=result,
            rounds=info["rounds"],
            tools=names,
            ms=int((time.monotonic() - start) * 1000),
        )


def watch_tools(tools, target=None):
    if getattr(tools, "web_watched", False):
        return
    inner = tools.dispatch

    async def dispatch(name, args, ctx):
        names = used.get()
        if names is not None:
            names.append(name)
        start = time.monotonic()
        out = await inner(name, args, ctx)
        try:
            (target or board).tool(name, out, int((time.monotonic() - start) * 1000))
        except Exception as err:
            board.log("tool stats failed: %r" % err)
        return out

    tools.dispatch = dispatch
    tools.web_watched = True


class Tee:
    def __init__(self, stream, sink):
        self.stream = stream
        self.sink = sink
        self.part = ""

    def write(self, s):
        n = self.stream.write(s)
        try:
            self.part += s
            *lines, self.part = self.part.split("\n")
            for line in lines:
                self.sink(line)
            if len(self.part) > 4000:
                self.sink(self.part)
                self.part = ""
        except Exception:
            self.part = ""
        return n

    def __getattr__(self, name):
        return getattr(self.stream, name)


def capture(secret_values=(), target=board):
    target.redact = Redactor(secret_values)
    if not isinstance(sys.stdout, Tee):
        sys.stdout = Tee(sys.stdout, target.log)
    if not isinstance(sys.stderr, Tee):
        sys.stderr = Tee(sys.stderr, target.log)


def clean_base(base):
    base = (base or "").strip().rstrip("/")
    if base and not base.startswith("/"):
        base = "/" + base
    return base


def finite(x, scale=1):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return round(x * scale, 1) if math.isfinite(x) else None


def sid(x):
    return str(x) if x else None


def digest(s):
    return hashlib.sha256(s.encode()).digest()


async def run_cmd(*cmd, timeout=5):
    proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise
    if proc.returncode != 0:
        raise RuntimeError("%s exited %s" % (cmd[0], proc.returncode))
    return out.decode(errors="replace")


async def nvidia_smi():
    return await run_cmd("nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu", "--format=csv,noheader,nounits")


async def gpu_apps():
    return await run_cmd("nvidia-smi", "--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader,nounits")


class Cached:
    def __init__(self, fetch, ttl, clock=time.monotonic):
        self.fetch = fetch
        self.ttl = ttl
        self.clock = clock
        self.at = None
        self.value = None
        self.lock = asyncio.Lock()

    async def get(self):
        async with self.lock:
            if self.at is None or self.clock() - self.at >= self.ttl:
                self.value = await self.fetch()
                self.at = self.clock()
            return self.value


def parse_smi(text):
    gpus = []
    for line in text.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 3:
            continue
        gpus.append({
            "name": parts[0],
            "used_mb": finite(parts[1]),
            "total_mb": finite(parts[2]),
            "util": finite(parts[3]) if len(parts) > 3 else None,
        })
    return gpus


def parse_apps(text):
    apps = []
    for line in text.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 3:
            apps.append({"pid": parts[0], "name": parts[1].rsplit("/", 1)[-1][:60], "used_mb": finite(parts[2])})
    return apps


def admin_ok(request):
    if "Remote-User" not in request.headers:
        return True
    try:
        handler = request.match_info.handler
    except Exception:
        handler = None
    if getattr(getattr(handler, "__self__", None), "open_users", False):
        return True
    from watch import norm
    owner = norm(os.environ.get("WEB_OWNER_USER") or "ned")
    return bool(owner) and norm(request.headers.get("Remote-User")) == owner


def owner_gate():
    from aiohttp import web as aweb

    @aweb.middleware
    async def gate(request, handler):
        if not admin_ok(request):
            return aweb.json_response({"error": "owner only"}, status=403)
        return await handler(request)

    return gate


def build_app(dash):
    app = dash.app()
    import web_avatar
    web_avatar.mount(dash, app, [""] + ([dash.base] if dash.base else []))
    import web_watch
    web_watch.mount(dash, app, [""] + ([dash.base] if dash.base else []))
    app.middlewares.insert(0, owner_gate())
    return app


async def start_web(client, config, live=None):
    from aiohttp import web as aweb
    import web_api
    dash = web_api.Dash(client, config, config.web_key, config.base_path, live=live)
    runner = aweb.AppRunner(build_app(dash), access_log=None)
    await runner.setup()
    site = aweb.TCPSite(runner, config.web_bind or "127.0.0.1", config.web_port)
    await site.start()
    print("web: dashboard on %s:%s%s/" % (config.web_bind, config.web_port, dash.base), flush=True)
    return runner


def __getattr__(name):
    if name in ("Dash",):
        import web_api
        return getattr(web_api, name)
    raise AttributeError(name)
