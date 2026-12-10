import ast
import asyncio
import base64
import binascii
import difflib
import hmac
import html
import json
import math
import os
import re
import secrets
import time
from pathlib import Path

import aiohttp
from aiohttp import web

import memory as mind
import web_ui
from web_favs import FavRoutes
from web_talk import TalkRoutes
from web_refs import UPLOAD_LIMIT, RefRoutes
from web_train import TrainingRoutes
from web import (RESULTS, Cached, board, clean_base, digest, finite, gpu_apps, nvidia_smi,
                 parse_apps, parse_smi, sid, watch_tools)

NONCE = web.RequestKey("nonce", str) if hasattr(web, "RequestKey") else "nonce"
SMALL = 64 * 1024
LIMITS = {"/api/profile/picture": 12 * 1024 * 1024, "/api/refs/upload": UPLOAD_LIMIT, "/api/persona/save": 512 * 1024, "/api/persona/diff": 512 * 1024}
FILES = {"persona": "persona.md", "appearance": "appearance.md", "look": "look.txt"}
BACKUP = re.compile(r"^(persona|appearance|look)-\d{8}-\d{6}-\d{3}\.(md|txt)$")
TUNE = {"pitch": (0.5, 2.0, 1.1), "tempo": (0.5, 2.0, 1.04), "length": (0.5, 2.0, 0.92)}
SWITCHES = {"screen": "screen_on", "web": "web_on", "profile": "profile_on", "desktop": "desktop_on"}
SNOWFLAKE = re.compile(r"^\d{15,21}$")
COOKIE = "cinder_csrf"
TAGS = ("laugh", "giggle", "sigh", "gasp", "hmm", "aww")
COMMANDS = [
    ("say", "make her say something here", True),
    ("image", "draw something", True),
    ("join / leave", "voice channel", True),
    ("setup [undo]", "consent gate and crew role", True),
    ("pings on|off", "reminder pings in #start-here", True),
    ("screen on|off", "screenshots and clips", True),
    ("web on|off", "web search and pictures", True),
    ("desktop on|off", "her own computer", True),
    ("profile on|off", "she may change her own profile", True),
    ("messaging on|off", "she reads, posts and relays across channels", True),
    ("dms on|off", "she may dm people when asked", True),
    ("nodm on|off", "stop her from dming you", False),
    ("wipe", "delete all her notes", True),
    ("unload", "free the GPU", True),
    ("status", "how she's doing", False),
    ("forget", "delete your messages and opt out", False),
    ("optin / optout", "training consent", False),
]


class Fail(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def tidy(obj):
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(k): tidy(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [tidy(v) for v in obj]
    return obj


class Limiter:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.last = {}

    def hit(self, key, gap):
        now = self.clock()
        last = self.last.get(key)
        if last is not None and now - last < gap:
            raise Fail(429, "slow down, try again in %.1fs" % (gap - (now - last)))
        self.last[key] = now

    def left(self, key, gap):
        last = self.last.get(key)
        return 0 if last is None else max(0.0, gap - (self.clock() - last))


class Gallery:
    NAME = re.compile(r"^\d{13}-[0-9a-f]{8}\.(png|jpg|gif|webp)$")
    TYPES = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}

    def __init__(self, folder, keep=30, cap=80 * 1024 * 1024, clock=time.time):
        self.folder = Path(folder)
        self.keep = keep
        self.cap = cap
        self.clock = clock

    def add(self, data, prompt="", mine=False, source="gallery"):
        from webtools import sniff
        kind = {"jpeg": "jpg"}.get(sniff(data), sniff(data))
        if kind is None:
            raise ValueError("not an image")
        self.folder.mkdir(parents=True, exist_ok=True)
        name = "%013d-%s.%s" % (int(self.clock() * 1000), secrets.token_hex(4), kind)
        (self.folder / name).write_bytes(data)
        meta = {"prompt": str(prompt)[:500], "mine": bool(mine), "source": source}
        (self.folder / (name + ".json")).write_text(json.dumps(meta))
        self.trim()
        return name

    def meta(self, name):
        try:
            return json.loads((self.folder / (name + ".json")).read_text())
        except (OSError, ValueError):
            return {}

    def drop(self, name):
        for p in (self.folder / name, self.folder / (name + ".json")):
            try:
                p.unlink()
            except FileNotFoundError:
                pass

    def names(self):
        if not self.folder.is_dir():
            return []
        return sorted((f for f in os.listdir(self.folder) if self.NAME.match(f)), reverse=True)

    def trim(self):
        total = 0
        for i, name in enumerate(self.names()):
            path = self.folder / name
            total += path.stat().st_size
            if i >= self.keep or total > self.cap:
                self.drop(name)

    def list(self):
        self.trim()
        out = []
        for name in self.names():
            meta = self.meta(name)
            out.append({"name": name, "ts": int(name[:13]) / 1000, "prompt": meta.get("prompt", ""), "mine": bool(meta.get("mine")),
                        "bytes": (self.folder / name).stat().st_size, "source": meta.get("source") or "gallery"})
        return out

    def read(self, name):
        if not self.NAME.match(str(name or "")):
            raise Fail(404, "no such image")
        path = self.folder / name
        if not path.is_file():
            raise Fail(404, "no such image")
        return path.read_bytes(), self.TYPES[name.rsplit(".", 1)[1]]


def read_negative(path):
    try:
        tree = ast.parse(Path(path).read_text())
    except (OSError, SyntaxError):
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "NEGATIVE" for t in node.targets):
            try:
                return ast.literal_eval(node.value)
            except ValueError:
                return None
    return None


class Dash(TrainingRoutes, RefRoutes, FavRoutes, TalkRoutes):
    def __init__(self, client, config, key, base="/cinder", smi=nvidia_smi, target=board, clock=time.time,
                 live=None, root=None, data=None, apps=gpu_apps, mono=time.monotonic):
        if not key:
            raise RuntimeError("WEB_KEY is not set, not starting the web dashboard")
        from config import ROOT
        self.client = client
        self.config = config
        self.key = digest(key)
        self.secret = secrets.token_bytes(32)
        self.base = clean_base(base)
        self.board = target
        self.clock = clock
        self.started = clock()
        self.restart = None
        self.confirm = None
        self.session = None
        self.smi = smi
        self.apps = apps
        self.root = Path(root) if root else Path(getattr(config, "persona_path", "") or ROOT / "persona.md").parent
        self.data = Path(data) if data else Path(getattr(config, "db_path", "") or ROOT / "data" / "x.db").parent
        self.gallery = Gallery(self.data / "gallery", clock=clock)
        self.fav_setup()
        self.backups = self.data / "persona-backups"
        self.limits = Limiter(mono)
        self.vram = Cached(self.read_vram, 2)
        self.health = Cached(self.read_health, 5)
        self.gpu_info = Cached(self.read_gpu, 3)
        self.training_info = Cached(self.read_training, 5)
        self.service_ms = {}
        self.sampler = None
        self.training_setup()
        if live is None:
            from web_live import DiscordLive
            live = DiscordLive(client, config)
        self.live = live
        tools = self.tools
        if tools is not None:
            watch_tools(tools, target)
            if hasattr(tools, "on_image"):
                tools.on_image = self.keep_image
        tts = self.tts
        if tts is not None:
            tts.tuning = self.tune

    @property
    def memory(self):
        return self.client.memory

    @property
    def tools(self):
        return getattr(self.client, "tools", None)

    @property
    def voice(self):
        return getattr(self.client, "voice", None)

    @property
    def tts(self):
        return getattr(self.voice, "tts", None)

    @property
    def core(self):
        return getattr(self.client, "core", None)

    @property
    def profile(self):
        return getattr(self.tools, "profile", None)

    @property
    def gpu(self):
        return getattr(self.client, "gpu", None)

    def llm(self):
        return (getattr(self.gpu, "clients", None) or {}).get("llm")

    def app(self):
        app = web.Application(middlewares=[self.guard], client_max_size=13 * 1024 * 1024)
        app.on_response_prepare.append(self.headers)
        app.on_startup.append(self.startup)
        app.on_cleanup.append(self.cleanup)
        gets = {
            "/": self.page,
            "/health": self.healthz,
            "/api/session": self.new_session,
            "/api/status": self.status,
            "/api/strip": self.strip,
            "/api/overview": self.overview,
            "/api/chat": self.chat,
            "/api/members": self.members,
            "/api/voice": self.voice_tab,
            "/api/profile": self.profile_tab,
            "/api/images": self.images_tab,
            "/api/gallery/{name}": self.gallery_file,
            "/api/gallery/thumb/{name}": self.gallery_thumb,
            "/api/favs": self.favs_tab,
            "/api/favs/file/{id}": self.fav_file,
            "/api/favs/thumb/{id}": self.fav_thumb,
            "/api/memory": self.memory_tab,
            "/api/training/count": self.training_count,
            "/api/persona": self.persona_tab,
            "/api/tools": self.tools_tab,
            "/api/logs": self.logs_tab,
            "/api/logs.txt": self.logs_text,
            "/api/gpu": self.gpu_tab,
            "/api/server": self.server_tab,
            "/api/talk": self.talk_tab,
            "/api/refs": self.refs_tab,
            "/api/refs/file/{name}": self.ref_file,
            "/api/training": self.training_tab,
            "/api/training/check": self.training_check,
        }
        posts = {
            "/api/screen": self.screen,
            "/api/pings": self.pings,
            "/api/switch": self.switch,
            "/api/unload": self.unload,
            "/api/notes/clear": self.clear_notes,
            "/api/say": self.send,
            "/api/send": self.send,
            "/api/restart": self.ask_restart,
            "/api/steer": self.steer,
            "/api/typing": self.typing,
            "/api/react": self.react,
            "/api/voice/join": self.voice_join,
            "/api/voice/leave": self.voice_leave,
            "/api/voice/speak": self.voice_speak,
            "/api/voice/preview": self.voice_preview,
            "/api/voice/tune": self.voice_tune,
            "/api/voice/tags": self.voice_tags,
            "/api/profile/status": self.profile_status,
            "/api/profile/bio": self.profile_bio,
            "/api/profile/pronouns": self.profile_pronouns,
            "/api/profile/username": self.profile_username,
            "/api/profile/picture": self.profile_picture,
            "/api/images/make": self.image_make,
            "/api/images/post": self.image_post,
            "/api/images/use": self.image_use,
            "/api/facts/add": self.fact_add,
            "/api/facts/edit": self.fact_edit,
            "/api/facts/delete": self.fact_delete,
            "/api/facts/wipe": self.fact_wipe,
            "/api/memory/summary/edit": self.summary_edit,
            "/api/memory/summary/clear": self.summary_clear,
            "/api/memory/reflect": self.reflect_now,
            "/api/persona/diff": self.persona_diff,
            "/api/persona/save": self.persona_save,
            "/api/persona/reload": self.persona_reload,
            "/api/persona/revert": self.persona_revert,
            "/api/check/slur": self.check_slur,
            "/api/check/echo": self.check_echo,
            "/api/server/ping": self.server_ping,
            "/api/server/setup": self.server_setup,
            "/api/server/undo": self.server_undo,
            "/api/talk/set": self.talk_set,
            "/api/talk/unquiet": self.talk_unquiet,
            "/api/refs/upload": self.ref_upload,
            "/api/refs/delete": self.ref_delete,
            "/api/refs/settings": self.ref_settings,
            "/api/refs/test": self.ref_test,
            "/api/training/start": self.training_start,
            "/api/training/cancel": self.training_cancel,
            "/api/training/rollback": self.training_rollback,
            "/api/training/unrate": self.training_unrate,
            "/api/favs/add": self.fav_add,
            "/api/favs/remove": self.fav_remove,
            "/api/favs/note": self.fav_note,
        }
        prefixes = [""] + ([self.base] if self.base else [])
        for prefix in prefixes:
            for path, handler in gets.items():
                app.router.add_get(prefix + path, handler, allow_head=False)
            for path, handler in posts.items():
                app.router.add_post(prefix + path, handler)
        if self.base:
            app.router.add_get(self.base, self.to_base, allow_head=False)
        return app

    async def startup(self, app):
        self.sampler = asyncio.ensure_future(self.sample_loop())

    async def cleanup(self, app):
        if self.sampler is not None:
            self.sampler.cancel()
        if self.session is not None:
            await self.session.close()

    async def sample_loop(self):
        while True:
            try:
                await self.sample()
            except Exception as err:
                self.board.log("web: vram sample failed: %r" % err)
            await asyncio.sleep(5)

    async def sample(self):
        found = await self.vram.get()
        cards = found.get("cards") or []
        used = sum(c.get("used_mb") or 0 for c in cards)
        total = sum(c.get("total_mb") or 0 for c in cards)
        util = max((c.get("util") or 0 for c in cards), default=None)
        self.board.vram.append({"ts": self.clock(), "used_mb": used if cards else None, "total_mb": total if cards else None, "util": util})

    def route(self, request):
        path = request.path
        if self.base and path.startswith(self.base + "/"):
            path = path[len(self.base):]
        return path

    def mint(self):
        nonce = secrets.token_urlsafe(18)
        sign = hmac.new(self.secret, nonce.encode(), "sha256").hexdigest()[:32]
        return "%s.%s" % (nonce, sign)

    def csrf_ok(self, request):
        sent = request.headers.get("X-Cinder-Csrf", "")
        held = request.cookies.get(COOKIE, "")
        if not sent or not held or not hmac.compare_digest(sent.encode(), held.encode()):
            return False
        nonce, _, sign = sent.partition(".")
        good = hmac.new(self.secret, nonce.encode(), "sha256").hexdigest()[:32]
        return bool(nonce) and hmac.compare_digest(sign.encode(), good.encode())

    def set_cookie(self, request, response, token):
        secure = request.secure or request.headers.get("X-Forwarded-Proto", "") == "https"
        response.set_cookie(COOKIE, token, path=(self.base or "") + "/", httponly=True, samesite="Strict", secure=secure)

    def audit(self, request, ok):
        try:
            self.memory.audit(self.route(request)[:80], ok, ts=self.clock())
        except Exception as err:
            self.board.log("web: audit failed: %r" % err)

    @web.middleware
    async def guard(self, request, handler):
        given = request.headers.get("X-Cinder-Key", "")
        if not hmac.compare_digest(digest(given), self.key):
            return web.json_response({"error": "unauthorized"}, status=401)
        if request.method == "GET":
            try:
                return await handler(request)
            except Fail as err:
                return self.reply({"error": err.message}, err.status)
        refused = None
        if request.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            refused = "cross site"
        elif request.headers.get("X-Cinder-Ask") != "1" or request.content_type != "application/json":
            refused = "bad request shape"
        elif not self.csrf_ok(request):
            refused = "csrf token missing or wrong, reload the page"
        if refused:
            self.audit(request, False)
            return web.json_response({"error": refused}, status=403)
        status = 500
        try:
            response = await handler(request)
            status = response.status
            return response
        except Fail as err:
            status = err.status
            return self.reply({"error": err.message}, err.status)
        except web.HTTPException as err:
            status = err.status
            raise
        except Exception as err:
            self.board.log("web: %s failed: %r" % (self.route(request), err))
            return self.reply({"error": self.board.redact(str(err) or type(err).__name__)[:200]}, 500)
        finally:
            self.audit(request, status < 400)

    async def headers(self, request, response):
        nonce = request.get(NONCE)
        script = "'nonce-%s'" % nonce if nonce else "'none'"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src %s; style-src %s; img-src 'self' data: blob: https://cdn.discordapp.com; "
            "media-src 'self' blob:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'" % (script, script)
        )
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"

    async def to_base(self, request):
        raise web.HTTPFound(self.base + "/")

    async def page(self, request):
        nonce = secrets.token_urlsafe(18)
        request[NONCE] = nonce
        token = self.mint()
        body = web_ui.render(nonce, html.escape(self.base, quote=True), token)
        response = web.Response(text=body, content_type="text/html")
        self.set_cookie(request, response, token)
        return response

    async def new_session(self, request):
        token = self.mint()
        response = self.reply({"csrf": token})
        self.set_cookie(request, response, token)
        return response

    def reply(self, data, status=200):
        return web.json_response(tidy(data), status=status, dumps=lambda d: json.dumps(d, allow_nan=False))

    async def body(self, request):
        raw = await request.read()
        if len(raw) > LIMITS.get(self.route(request), SMALL):
            raise Fail(413, "too big")
        try:
            data = json.loads(raw or b"{}")
        except (ValueError, UnicodeDecodeError):
            raise Fail(400, "bad json")
        if not isinstance(data, dict):
            raise Fail(400, "bad json")
        return data

    def text(self, data, key, low=1, high=1900, strip=True):
        value = data.get(key)
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise Fail(400, "%s must be text" % key)
        if strip:
            value = value.strip()
        if not low <= len(value) <= high:
            raise Fail(400, "%s must be %d-%d chars" % (key, low, high))
        return value

    def snowflake(self, data, key, required=True):
        value = data.get(key)
        if value in (None, "") and not required:
            return None
        value = str(value).strip()
        if not SNOWFLAKE.match(value):
            raise Fail(400, "%s must be a discord id" % key)
        return int(value)

    def flag(self, data, key):
        value = data.get(key, False)
        if not isinstance(value, bool):
            raise Fail(400, "%s must be true or false" % key)
        return value

    def guild(self):
        get = getattr(self.client, "get_guild", None)
        return get(self.config.allowed_guild_id) if get and self.config.allowed_guild_id else None

    def channel_name(self, channel_id):
        get = getattr(self.client, "get_channel", None)
        try:
            found = get(int(channel_id)) if get and channel_id else None
        except (TypeError, ValueError):
            found = None
        return getattr(found, "name", None)

    def all_channels(self):
        out = list(self.live.text_channels())
        out += [{"id": c["id"], "name": c["name"], "kind": "voice"} for c in self.live.voice_channels()]
        return out

    def pick_channel(self, data, kinds=("text", "voice")):
        wanted = self.snowflake(data, "channel")
        allowed = {c["id"] for c in self.all_channels() if c["kind"] in kinds}
        voice_id = sid(getattr(self.voice, "channel_id", None))
        if voice_id and "voice" in kinds:
            allowed.add(voice_id)
        if str(wanted) not in allowed:
            raise Fail(400, "unknown channel")
        return wanted

    def ctx(self, channel_id=0, force=False):
        from tools import RunContext
        owner = getattr(self.client, "owner_cache", 0) or self.config.owner_id or 0
        return RunContext(channel_id=channel_id, guild_id=self.config.allowed_guild_id or 0, author_id=owner,
                          author_name="ned (dashboard)", owner=True, force=force)

    async def read_vram(self):
        try:
            return {"cards": parse_smi(await self.smi())}
        except Exception as err:
            return {"cards": [], "error": str(err)[:200] or type(err).__name__}

    async def probe(self, client):
        if hasattr(client, "health"):
            return bool(await asyncio.wait_for(client.health(), 3))
        if self.session is None:
            self.session = aiohttp.ClientSession()
        async with self.session.get(client.url + "/api/tags", timeout=aiohttp.ClientTimeout(total=3)) as res:
            return res.status < 400

    async def read_health(self):
        clients = dict(getattr(self.gpu, "clients", {}) or {})
        names = list(clients)

        async def one(name):
            start = time.monotonic()
            try:
                ok = await self.probe(clients[name])
            except Exception:
                ok = False
            self.service_ms[name] = {"ms": int((time.monotonic() - start) * 1000), "at": self.clock(), "ok": ok}
            return ok

        found = await asyncio.gather(*(one(n) for n in names))
        return {("ollama" if n == "llm" else n): ok for n, ok in zip(names, found)}

    def bot_info(self):
        c = self.client
        guild = self.guild()
        owner_id = getattr(c, "owner_cache", 0) or self.config.owner_id
        owner = None
        namer = getattr(c, "member_name", None)
        if owner_id and callable(namer):
            try:
                owner = namer(owner_id)
            except Exception:
                owner = None
        is_ready = getattr(c, "is_ready", None)
        user = getattr(c, "user", None)
        return {
            "ready": bool(is_ready()) if callable(is_ready) else False,
            "user": str(user) if user else None,
            "uptime": round(self.clock() - self.started),
            "latency_ms": finite(getattr(c, "latency", None), 1000),
            "guild": getattr(guild, "name", None) or sid(self.config.allowed_guild_id),
            "members": getattr(guild, "member_count", None),
            "owner": owner or sid(owner_id),
            "model": getattr(self.config, "local_model", None),
            "restart_requested": self.restart,
        }

    def voice_info(self):
        v = self.voice
        if v is None:
            return {"connected": False, "packets": []}
        dave = getattr(getattr(v, "link", None), "dave", None)
        dave_info = None
        if dave is not None:
            session = getattr(getattr(dave, "conn", None), "dave_session", None)
            dave_info = {
                "ready": bool(session and getattr(session, "ready", False)),
                "ok": getattr(dave, "ok", 0),
                "failed": getattr(dave, "failed", 0),
                "plain": getattr(dave, "plain", 0),
                "bad_opus": getattr(dave, "bad_opus", 0),
            }
        live = dict(getattr(v, "counts", {}) or {})
        names = sorted(set(live) | set(self.board.packets))
        packets = [
            {
                "name": n,
                "now": live.get(n, 0),
                "last": self.board.packets.get(n, {}).get("last", 0),
                "total": self.board.packets.get(n, {}).get("total", 0) + live.get(n, 0),
                "at": self.board.packets.get(n, {}).get("at"),
            }
            for n in names
        ]
        return {
            "connected": bool(getattr(v, "connected", False)),
            "channel": self.channel_name(v.channel_id) or sid(getattr(v, "channel_id", None)),
            "channel_id": sid(getattr(v, "channel_id", None)),
            "talking": bool(getattr(v, "talking", False)),
            "dave": dave_info,
            "packets": packets,
        }

    def gate_info(self, memory):
        gate = getattr(self.client, "gate", None)
        guild = self.guild()
        crew = unverified = None
        if gate is not None and guild is not None:
            try:
                role = gate.crew_role(guild)
                if role is not None:
                    crew = len(role.members)
                    unverified = len(gate.unverified(guild, role))
            except Exception:
                pass
        rows = dict(memory.db.execute("SELECT opted_in, COUNT(*) FROM consent GROUP BY opted_in").fetchall())
        last = finite(memory.get_state("last_ping"))
        hours = float(getattr(self.config, "ping_hours", 2.0) or 2.0)
        return {
            "enabled": bool(gate.enabled()) if gate is not None else False,
            "crew": crew,
            "unverified": unverified,
            "opted_in": rows.get(1, 0),
            "opted_out": rows.get(0, 0),
            "pings": bool(gate.pings_on()) if gate is not None else memory.get_state("pings") != "off",
            "last_ping": last,
            "next_ping": (last + hours * 3600) if last else self.clock(),
        }

    def switches(self, memory):
        out = {
            "screen": memory.screen_on(),
            "pings": memory.get_state("pings") != "off",
            "web": memory.get_state("web_on") != "0",
            "profile": memory.get_state("profile_on") != "0",
            "desktop": memory.get_state("desktop_on") != "0",
        }
        rows = memory.db.execute("SELECT key, value FROM gate_state WHERE key LIKE '%\\_on' ESCAPE '\\'").fetchall()
        for key, value in rows:
            name = key[:-3]
            if name not in out:
                out[name] = str(value).lower() not in ("0", "off", "false", "no", "")
        return out

    def memory_info(self, memory):
        size = 0
        path = getattr(self.config, "db_path", "")
        for p in (path, path + "-wal"):
            try:
                size += os.path.getsize(p)
            except (OSError, TypeError):
                pass
        return {"facts": memory.count("facts"), "messages": memory.count("messages"), "db_bytes": size}

    def channels(self):
        return [{"id": c["id"], "name": c["name"]} for c in self.live.text_channels()]

    def decisions(self):
        out = []
        for d in self.board.decisions:
            d = dict(d)
            d["channel_name"] = self.channel_name(d["channel"])
            out.append(d)
        return out

    async def healthz(self, request):
        is_ready = getattr(self.client, "is_ready", None)
        return self.reply({
            "ok": True,
            "ready": bool(is_ready()) if callable(is_ready) else False,
            "uptime": round(self.clock() - self.started),
            "restart_requested": self.restart,
        })

    async def status(self, request):
        memory = self.memory
        vram, health = await asyncio.gather(self.vram.get(), self.health.get())
        vram = dict(vram, manager=self.gpu.status() if self.gpu is not None else None)
        return self.reply({
            "bot": self.bot_info(),
            "services": health,
            "gpu": vram,
            "voice": self.voice_info(),
            "gate": self.gate_info(memory),
            "switches": self.switches(memory),
            "memory": self.memory_info(memory),
            "channels": self.channels(),
            "hours": self.board.per_hour(),
            "decisions": self.decisions(),
            "heard": list(self.board.heard),
            "log": list(self.board.logs),
        })

    async def strip(self, request):
        vram, health = await asyncio.gather(self.vram.get(), self.health.get())
        is_ready = getattr(self.client, "is_ready", None)
        return self.reply({
            "bot": bool(is_ready()) if callable(is_ready) else False,
            "ollama": health.get("ollama"),
            "whisper": health.get("whisper"),
            "tts": health.get("tts"),
            "image": health.get("image"),
            "voice": bool(getattr(self.voice, "connected", False)),
            "gpu": bool(vram.get("cards")) and not vram.get("error"),
            "uptime": round(self.clock() - self.started),
            "restart_requested": self.restart,
        })

    async def overview(self, request):
        memory = self.memory
        vram, health = await asyncio.gather(self.vram.get(), self.health.get())
        hours = self.board.per_hour()
        services = []
        for name, row in self.service_ms.items():
            services.append(dict(row, name="ollama" if name == "llm" else name))
        llm = self.llm()
        return self.reply({
            "bot": self.bot_info(),
            "services": sorted(services, key=lambda s: s["name"]),
            "gpu": dict(vram, manager=self.gpu.status() if self.gpu is not None else None),
            "vram": list(self.board.vram),
            "hours": hours,
            "totals": {r: sum(h[r] for h in hours) for r in RESULTS},
            "busiest": [{"name": self.channel_name(c) or "unknown", "count": n} for c, n in self.board.busiest()],
            "switches": self.switches(memory),
            "memory": self.memory_info(memory),
            "llm": getattr(llm, "last_stats", None),
        })

    def her_messages(self, limit=30):
        rows = self.memory.db.execute(
            "SELECT message_id, channel_id, text, ts FROM messages WHERE is_bot=1 ORDER BY ts DESC, id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [{"id": sid(r["message_id"]), "channel": self.channel_name(r["channel_id"]) or sid(r["channel_id"]),
                 "text": r["text"], "ts": r["ts"]} for r in rows]

    async def chat(self, request):
        steers = []
        for channel_id, hint in (getattr(self.core, "steers", None) or {}).items():
            steers.append({"channel": sid(channel_id), "name": self.channel_name(channel_id), "hint": hint})
        return self.reply({
            "channels": self.all_channels(),
            "sent": self.her_messages(),
            "decisions": self.decisions(),
            "steers": steers,
        })

    async def members(self, request):
        query = request.query.get("q", "")[:32]
        return self.reply({"members": self.live.members(query)})

    async def screen(self, request):
        data = await self.body(request)
        on = bool(data.get("on"))
        self.memory.set_screen(on)
        print("web: screen sharing %s" % ("on" if on else "off"), flush=True)
        return self.reply({"ok": True, "screen": on})

    async def pings(self, request):
        data = await self.body(request)
        on = bool(data.get("on"))
        self.client.gate.set_pings(on)
        print("web: pings %s" % ("on" if on else "off"), flush=True)
        return self.reply({"ok": True, "pings": on})

    async def switch(self, request):
        data = await self.body(request)
        name = data.get("name")
        on = self.flag(data, "on")
        if name == "pings":
            self.client.gate.set_pings(on)
        elif name == "screen":
            self.memory.set_screen(on)
        elif name in SWITCHES:
            self.memory.set_state(SWITCHES[name], "1" if on else "0")
        else:
            raise Fail(400, "unknown switch")
        print("web: %s %s" % (name, "on" if on else "off"), flush=True)
        return self.reply({"ok": True, "name": name, "on": on})

    async def unload(self, request):
        await self.body(request)
        await self.gpu.release_all()
        print("web: unloaded gpu models", flush=True)
        return self.reply({"ok": True})

    async def clear_notes(self, request):
        data = await self.body(request)
        memory = self.memory
        token = data.get("confirm")
        held, self.confirm = self.confirm, None
        if not token:
            self.confirm = (secrets.token_urlsafe(16), self.clock() + 60)
            return self.reply({"confirm": self.confirm[0], "facts": memory.count("facts")})
        if not held or held[1] < self.clock() or not hmac.compare_digest(str(token), held[0]):
            return self.reply({"error": "confirm expired, try again"}, 409)
        count = memory.count("facts")
        memory.wipe_facts()
        print("web: cleared %d notes" % count, flush=True)
        return self.reply({"ok": True, "cleared": count})

    async def send(self, request):
        from tools import check_send
        data = await self.body(request)
        channel = self.pick_channel(data)
        text = self.text(data, "text")
        reply_to = self.snowflake(data, "reply_to", required=False)
        self.limits.hit("send", 1.0)
        try:
            check_send(self.memory, channel, text, strict=True)
        except ValueError as err:
            raise Fail(400, str(err))
        sent_id = await self.client.surface.send(channel, text, reply_to=reply_to)
        user = getattr(self.client, "user", None)
        self.memory.log_message(channel, getattr(user, "id", 0), "Cinder", text, message_id=sent_id, is_bot=True)
        print("web: said something in %s" % (self.channel_name(channel) or channel), flush=True)
        return self.reply({"ok": True, "id": sid(sent_id)})

    async def ask_restart(self, request):
        await self.body(request)
        self.restart = self.clock()
        print("web: restart requested", flush=True)
        return self.reply({"ok": True, "restart_requested": self.restart})

    async def steer(self, request):
        data = await self.body(request)
        channel = self.pick_channel(data)
        hint = self.text(data, "hint", 0, 500)
        now = self.flag(data, "now")
        core = self.core
        if core is None:
            raise Fail(503, "her brain isn't wired up")
        if now:
            if not hint:
                raise Fail(400, "say what she should talk about")
            self.limits.hit("nudge", 5.0)
            asyncio.ensure_future(self.run_nudge(core, channel, hint))
            return self.reply({"ok": True, "started": True})
        core.steer(channel, hint)
        return self.reply({"ok": True, "pending": bool(hint)})

    async def run_nudge(self, core, channel, hint):
        try:
            await core.nudge(channel, hint)
        except Exception as err:
            print("web: nudge failed: %r" % err, flush=True)

    async def typing(self, request):
        data = await self.body(request)
        channel = self.pick_channel(data)
        self.limits.hit("typing", 2.0)
        await self.live.typing(channel)
        return self.reply({"ok": True})

    async def react(self, request):
        data = await self.body(request)
        channel = self.pick_channel(data)
        message = self.snowflake(data, "message")
        emoji = self.text(data, "emoji", 1, 64)
        if re.search(r"\s", emoji):
            raise Fail(400, "one emoji")
        self.limits.hit("react", 1.0)
        await self.client.surface.react(channel, message, emoji)
        return self.reply({"ok": True})

    def tune(self):
        out = {k: v[2] for k, v in TUNE.items()}
        try:
            saved = json.loads((self.data / "voice.json").read_text())
            for key, (low, high, _) in TUNE.items():
                if isinstance(saved.get(key), (int, float)):
                    out[key] = max(low, min(high, float(saved[key])))
        except (OSError, ValueError, AttributeError):
            pass
        return out

    def tune_from(self, data):
        out = self.tune()
        for key, (low, high, _) in TUNE.items():
            if key in data:
                value = data[key]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    raise Fail(400, "%s must be a number" % key)
                out[key] = round(max(low, min(high, float(value))), 3)
        return out

    async def voice_tab(self, request):
        v = self.voice
        channel_id = getattr(v, "channel_id", None)
        return self.reply({
            "voice": self.voice_info(),
            "people": self.live.voice_people(channel_id) if channel_id else [],
            "channels": self.live.voice_channels(),
            "heard": list(self.board.heard),
            "turns": list(self.board.turns),
            "tune": self.tune(),
            "ranges": TUNE,
            "tags": TAGS,
        })

    async def voice_join(self, request):
        data = await self.body(request)
        channel = self.snowflake(data, "channel")
        if str(channel) not in {c["id"] for c in self.live.voice_channels()}:
            raise Fail(400, "unknown voice channel")
        self.limits.hit("join", 3.0)
        await self.voice.join_vc(channel)
        return self.reply({"ok": True})

    async def voice_leave(self, request):
        await self.body(request)
        if not getattr(self.voice, "connected", False):
            raise Fail(409, "not in voice")
        await self.voice.leave_vc("dashboard")
        return self.reply({"ok": True})

    async def voice_speak(self, request):
        from tools import has_slur
        data = await self.body(request)
        text = self.text(data, "text", 1, 600)
        v = self.voice
        if not getattr(v, "connected", False):
            raise Fail(409, "not in voice")
        if has_slur(text):
            raise Fail(400, "can't say that word")
        self.limits.hit("speak", 2.0)
        asyncio.ensure_future(self.run_speak(v, text))
        return self.reply({"ok": True})

    async def run_speak(self, v, text):
        try:
            await v.speak(text)
        except Exception as err:
            print("web: speaking failed: %r" % err, flush=True)

    async def voice_preview(self, request):
        from voice import speakable
        data = await self.body(request)
        text = self.text(data, "text", 1, 600)
        tune = self.tune_from(data.get("tune") or {}) if isinstance(data.get("tune"), dict) else self.tune()
        if self.tts is None:
            raise Fail(503, "no tts service")
        said = speakable(text)
        if not said:
            raise Fail(400, "nothing to say in that")
        self.limits.hit("preview", 1.0)
        gpu = self.gpu
        if gpu is not None and "tts" in (getattr(gpu, "clients", {}) or {}):
            await gpu.ensure("tts")
        wav = await self.tts.speak(said, tune)
        return web.Response(body=wav, content_type="audio/wav")

    async def voice_tune(self, request):
        data = await self.body(request)
        tune = self.tune_from(data)
        self.data.mkdir(parents=True, exist_ok=True)
        tmp = self.data / "voice.json.tmp"
        tmp.write_text(json.dumps(tune))
        os.replace(tmp, self.data / "voice.json")
        print("web: voice tuned %s" % tune, flush=True)
        return self.reply({"ok": True, "tune": tune})

    async def voice_tags(self, request):
        from voice import plain, speakable
        data = await self.body(request)
        text = self.text(data, "text", 1, 600)
        spoken = speakable(text)
        return self.reply({"spoken": spoken, "typed": plain(text), "tags": re.findall(r"\[(\w+)\]", spoken)})

    async def profile_tab(self, request):
        prof = self.profile
        try:
            live = await self.live.profile()
        except Exception as err:
            live = {"error": self.board.redact(str(err))[:200]}
        from profiles import BIO_MAX, NAMES_PER_HOUR, PRONOUNS_MAX, STATUS_KINDS, STATUS_MAX
        memory = self.memory
        return self.reply({
            "live": live,
            "status": {"kind": memory.get_state("status_kind"), "text": memory.get_state("status_text")},
            "bio": memory.get_state("bio"),
            "pronouns": memory.get_state("pronouns"),
            "self_edit": memory.get_state("profile_on") != "0",
            "history": prof.history(50) if prof else [],
            "waits": {k: prof.wait_left(k) for k in ("status", "bio", "pronouns", "username", "avatar", "banner")} if prof else {},
            "names_left": prof.names_left() if prof else None,
            "names_per_hour": NAMES_PER_HOUR,
            "kinds": STATUS_KINDS,
            "max": {"status": STATUS_MAX, "bio": BIO_MAX, "pronouns": PRONOUNS_MAX, "username": 32},
        })

    async def profile_run(self, data, call):
        if self.profile is None:
            raise Fail(503, "profile tools aren't wired up")
        from webtools import WebError
        force = self.flag(data, "force")
        try:
            out = await call(self.ctx(force=force))
        except (ValueError, WebError) as err:
            raise Fail(400, str(err))
        out = str(out)
        if not out.startswith("done"):
            raise Fail(409, out)
        forget = getattr(self.live, "forget", None)
        if forget:
            forget()
        print("web: profile %s" % out, flush=True)
        return self.reply({"ok": True, "said": out})

    async def profile_status(self, request):
        from profiles import STATUS_KINDS
        data = await self.body(request)
        kind = data.get("kind", "custom")
        if kind not in STATUS_KINDS:
            raise Fail(400, "kind must be one of " + ", ".join(STATUS_KINDS))
        text = self.text(data, "text", 1, 128)
        return await self.profile_run(data, lambda ctx: self.profile.set_status(ctx, text, kind))

    async def profile_bio(self, request):
        data = await self.body(request)
        text = self.text(data, "text", 1, 400)
        return await self.profile_run(data, lambda ctx: self.profile.set_bio(ctx, text))

    async def profile_pronouns(self, request):
        data = await self.body(request)
        text = self.text(data, "text", 1, 40)
        return await self.profile_run(data, lambda ctx: self.profile.set_pronouns(ctx, text))

    async def profile_username(self, request):
        data = await self.body(request)
        name = self.text(data, "text", 2, 32)
        return await self.profile_run(data, lambda ctx: self.profile.set_username(ctx, name))

    async def profile_picture(self, request):
        data = await self.body(request)
        kind = data.get("kind")
        if kind not in ("avatar", "banner"):
            raise Fail(400, "kind must be avatar or banner")
        if data.get("url"):
            url = self.text(data, "url", 8, 2000)
            return await self.profile_run(data, lambda ctx: self.profile.picture(ctx, url, kind))
        raw = data.get("data")
        if not isinstance(raw, str) or not raw:
            raise Fail(400, "send a file or a url")
        try:
            blob = base64.b64decode(raw.split(",", 1)[-1], validate=True)
        except (binascii.Error, ValueError):
            raise Fail(400, "bad file data")
        return await self.profile_run(data, lambda ctx: self.profile.set_picture(ctx, kind, blob))

    def keep_image(self, data, prompt="", mine=False):
        self.gallery.add(data, prompt, mine, "discord")

    def read_file(self, name):
        try:
            return (self.root / FILES[name]).read_text()
        except OSError:
            return ""

    async def images_tab(self, request):
        return self.reply({
            "gallery": self.gallery.list(),
            "look": self.read_file("look"),
            "negative": read_negative(self.root / "services" / "image_server.py"),
            "channels": self.live.text_channels(),
        })

    async def gallery_file(self, request):
        name = request.match_info.get("name")
        blob, kind = self.gallery.read(name)
        return web.Response(body=blob, content_type=kind)

    async def image_make(self, request):
        data = await self.body(request)
        prompt = self.text(data, "prompt", 1, 500)
        mine = self.flag(data, "mine")
        image = getattr(self.tools, "image", None)
        if image is None:
            raise Fail(503, "no image service")
        self.limits.hit("image", 5.0)
        image.warm = "sfw"
        if self.gpu is not None:
            await self.gpu.ensure("image")
        blob = await image.generate(prompt, self_portrait=mine)
        self.tools.last_image = blob
        name = self.gallery.add(blob, prompt, mine)
        return self.reply({"ok": True, "name": name})

    async def image_post(self, request):
        data = await self.body(request)
        blob, _ = self.gallery.read(data.get("name"))
        channel = self.pick_channel(data, ("text", "voice"))
        self.limits.hit("send", 1.0)
        ext = str(data.get("name")).rsplit(".", 1)[1]
        try:
            sent = await self.client.surface.send_image(channel, blob, "image." + ext)
        except ValueError as err:
            raise Fail(400, str(err))
        return self.reply({"ok": True, "id": sid(sent)})

    async def image_use(self, request):
        data = await self.body(request)
        blob, _ = self.gallery.read(data.get("name"))
        kind = data.get("kind")
        if kind not in ("avatar", "banner"):
            raise Fail(400, "kind must be avatar or banner")
        return await self.profile_run(data, lambda ctx: self.profile.set_picture(ctx, kind, blob))

    async def read_training(self):
        state = {"last_ts": 0, "active": []}
        try:
            state.update(json.loads((self.data / "adapters" / "state.json").read_text()))
        except (OSError, ValueError):
            pass
        since = finite(state.get("last_ts")) or 0
        count = self.memory.db.execute(
            "SELECT COUNT(*) FROM messages m JOIN consent c ON c.user_id = m.author_id AND c.opted_in = 1 WHERE m.is_bot = 0 AND m.ts > ?",
            (since,),
        ).fetchone()[0]
        try:
            need = int(os.environ.get("TRAIN_MIN_MESSAGES", "300"))
        except ValueError:
            need = 300
        active = state.get("active") or []
        return {
            "last_run": since or None,
            "active_model": active[-1] if active else getattr(self.config, "local_model", None),
            "trained_models": len(active),
            "new_messages": count,
            "threshold": need,
        }

    def about_names(self, memory):
        out = {}
        for about in memory.fact_counts():
            if about in ("self", "server"):
                out[about] = about
                continue
            try:
                name = self.live.member_name(int(about))
            except (TypeError, ValueError):
                name = None
            out[about] = name or memory.name_of(about) or "someone"
        return out

    def pick_about(self, memory, value):
        value = str(value or "").strip()
        if value in ("", "self", "server"):
            return value or "server"
        for about, name in self.about_names(memory).items():
            if name.lower() == value.lower():
                return about
        found = memory.id_of(value)
        if not found:
            raise Fail(400, "don't know anyone called that")
        return str(found)

    async def memory_tab(self, request):
        memory = self.memory
        query = request.query.get("q", "")[:100]
        labels = self.about_names(memory)
        about = request.query.get("about", "")[:100]
        kind = request.query.get("kind", "")
        weight = request.query.get("weight", "")
        abouts = None
        if about:
            abouts = [a for a, n in labels.items() if n.lower() == about.lower() or a == about]
        facts = memory.list_facts(query, about=abouts, kind=kind if kind in mind.KINDS else None,
                                  weight=int(weight) if weight.isdigit() and 1 <= int(weight) <= 5 else None)
        counts = memory.fact_counts()
        people = {}
        for a, n in counts.items():
            people[labels.get(a, "someone")] = people.get(labels.get(a, "someone"), 0) + n
        reflector = getattr(self.client, "reflector", None)
        chars = memory.db.execute("SELECT COALESCE(SUM(LENGTH(text)), 0) FROM facts").fetchone()[0]
        rows = dict(memory.db.execute("SELECT opted_in, COUNT(*) FROM consent GROUP BY opted_in").fetchall())
        names = []
        for user_id in sorted(memory.opted_in_ids()):
            name = self.live.member_name(user_id)
            if name:
                names.append(name)
        return self.reply({
            "facts": [{"id": f["id"], "text": f["text"], "ts": f["ts"], "about": labels.get(f["about"], "someone"), "kind": f["kind"],
                       "weight": f["weight"], "last_used": f["last_used"], "created": f["created"]} for f in facts],
            "people": [{"name": n, "count": c} for n, c in sorted(people.items(), key=lambda x: -x[1])],
            "kinds": list(mind.KINDS),
            "log": memory.memory_log(100),
            "summaries": [{"channel": str(r["channel_id"]), "name": self.channel_name(r["channel_id"]) or "channel", "text": r["text"], "ts": r["ts"]}
                          for r in memory.summaries()],
            "reflect": reflector.status() if reflector is not None else None,
            "stats": dict(self.memory_info(memory), chars=chars),
            "consent": {"opted_in": rows.get(1, 0), "opted_out": rows.get(0, 0), "names": names},
            "training": await self.training_info.get(),
        })

    async def training_count(self, request):
        from train_export import build_examples
        examples = build_examples(self.memory, self.read_file("persona"))
        return self.reply({"examples": len(examples), "people": len(self.memory.opted_in_ids())})

    def fact_fields(self, data):
        kind = data.get("kind") or "fact"
        if kind not in mind.KINDS:
            raise Fail(400, "kind must be one of " + ", ".join(mind.KINDS))
        weight = data.get("weight", 3)
        if isinstance(weight, bool) or not isinstance(weight, int) or not 1 <= weight <= 5:
            raise Fail(400, "weight must be 1-5")
        return kind, weight

    def safe_text(self, data):
        try:
            return mind.check_text(self.text(data, "text", 1, 500))
        except mind.Refused as err:
            self.memory.log_memory("drop", "dashboard note refused: %s" % err, "dashboard")
            raise Fail(400, "not saved: %s" % err)

    async def fact_add(self, request):
        data = await self.body(request)
        text = self.safe_text(data)
        kind, weight = self.fact_fields(data)
        about = self.pick_about(self.memory, data.get("about"))
        fact_id = self.memory.add_fact(text, about=about, kind=kind, weight=weight)
        self.memory.log_memory("add", text, "dashboard", about=about)
        return self.reply({"ok": True, "id": fact_id})

    def fact_id(self, data):
        value = data.get("id")
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise Fail(400, "bad fact id")
        return value

    async def fact_edit(self, request):
        data = await self.body(request)
        fact_id = self.fact_id(data)
        text = self.safe_text(data)
        kind, weight = self.fact_fields(data)
        kind = kind if "kind" in data else None
        weight = weight if "weight" in data else None
        about = self.pick_about(self.memory, data.get("about")) if data.get("about") else None
        if not self.memory.update_fact(fact_id, text, kind=kind, weight=weight, about=about):
            raise Fail(404, "no such fact")
        self.memory.log_memory("update", text, "dashboard", about=about or self.memory.get_fact(fact_id)["about"])
        return self.reply({"ok": True})

    async def fact_delete(self, request):
        data = await self.body(request)
        fact = self.memory.get_fact(self.fact_id(data))
        if not fact or not self.memory.delete_fact(fact["id"]):
            raise Fail(404, "no such fact")
        self.memory.log_memory("delete", fact["text"], "dashboard", about=fact["about"])
        return self.reply({"ok": True})

    async def summary_edit(self, request):
        data = await self.body(request)
        channel = self.snowflake(data, "channel")
        try:
            text = mind.clean_summary(self.text(data, "text", 1, 600))
        except mind.Refused as err:
            raise Fail(400, "not saved: %s" % err)
        old = self.memory.summary(channel)
        upto = old["upto_message_id"] if old else self.memory.db.execute("SELECT COALESCE(MAX(id), 0) FROM messages WHERE channel_id=?", (channel,)).fetchone()[0]
        self.memory.set_summary(channel, text, upto)
        self.memory.log_memory("summary", "channel %s summary edited" % channel, "dashboard")
        return self.reply({"ok": True})

    async def summary_clear(self, request):
        data = await self.body(request)
        channel = self.snowflake(data, "channel")
        if not self.memory.clear_summary(channel):
            raise Fail(404, "no summary for that channel")
        self.memory.log_memory("summary", "channel %s summary cleared" % channel, "dashboard")
        return self.reply({"ok": True})

    async def reflect_now(self, request):
        await self.body(request)
        reflector = getattr(self.client, "reflector", None)
        if reflector is None:
            raise Fail(409, "reflection isn't running")
        return self.reply({"ok": True, "state": reflector.request()})

    async def fact_wipe(self, request):
        data = await self.body(request)
        if data.get("confirm") != "wipe":
            raise Fail(400, "type wipe to confirm")
        count = self.memory.count("facts")
        self.memory.wipe_facts()
        print("web: wiped %d notes" % count, flush=True)
        return self.reply({"ok": True, "cleared": count})

    def backup_list(self):
        if not self.backups.is_dir():
            return []
        out = []
        for name in sorted(os.listdir(self.backups), reverse=True):
            if BACKUP.match(name):
                out.append({"name": name, "file": name.split("-", 1)[0], "bytes": (self.backups / name).stat().st_size})
        return out[:100]

    def back_up(self, name):
        path = self.root / FILES[name]
        if not path.exists():
            return None
        self.backups.mkdir(parents=True, exist_ok=True)
        now = self.clock()
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + "-%03d" % int(now * 1000 % 1000)
        target = self.backups / ("%s-%s.%s" % (name, stamp, FILES[name].rsplit(".", 1)[1]))
        while target.exists():
            now += 0.001
            stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + "-%03d" % int(now * 1000 % 1000)
            target = self.backups / ("%s-%s.%s" % (name, stamp, FILES[name].rsplit(".", 1)[1]))
        target.write_bytes(path.read_bytes())
        return target.name

    def write_file(self, name, text):
        path = self.root / FILES[name]
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text)
        os.replace(tmp, path)

    def file_name(self, data):
        name = data.get("name")
        if name not in FILES:
            raise Fail(400, "unknown file")
        return name

    async def persona_tab(self, request):
        files = {}
        for name, file in FILES.items():
            path = self.root / file
            try:
                stat = path.stat()
                files[name] = {"file": file, "text": path.read_text(), "bytes": stat.st_size, "mtime": stat.st_mtime}
            except OSError:
                files[name] = {"file": file, "text": "", "bytes": 0, "mtime": None}
        return self.reply({"files": files, "backups": self.backup_list()})

    async def persona_diff(self, request):
        data = await self.body(request)
        name = self.file_name(data)
        text = self.text(data, "text", 0, 400000, strip=False)
        old = self.read_file(name)
        diff = difflib.unified_diff(old.splitlines(), text.splitlines(), "saved", "yours", lineterm="", n=2)
        return self.reply({"diff": "\n".join(diff), "same": old == text})

    async def persona_save(self, request):
        data = await self.body(request)
        name = self.file_name(data)
        text = self.text(data, "text", 1, 400000, strip=False)
        backup = self.back_up(name)
        self.write_file(name, text)
        print("web: saved %s (backup %s)" % (FILES[name], backup), flush=True)
        return self.reply({"ok": True, "backup": backup})

    async def persona_reload(self, request):
        from agent import read_persona
        await self.body(request)
        agent = getattr(self.core, "agent", None)
        if agent is None:
            raise Fail(503, "her brain isn't wired up")
        agent.persona = read_persona(str(self.root / FILES["persona"]))
        print("web: persona reloaded", flush=True)
        return self.reply({"ok": True, "chars": len(agent.persona)})

    async def persona_revert(self, request):
        data = await self.body(request)
        backup = str(data.get("backup") or "")
        if not BACKUP.match(backup) or not (self.backups / backup).is_file():
            raise Fail(404, "no such backup")
        name = backup.split("-", 1)[0]
        saved = self.back_up(name)
        self.write_file(name, (self.backups / backup).read_text())
        print("web: reverted %s to %s" % (FILES[name], backup), flush=True)
        return self.reply({"ok": True, "name": name, "backup": saved})

    def rates(self):
        tools = self.tools
        now = getattr(tools, "clock", time.time)() if tools else time.time()
        out = []
        webtools = getattr(tools, "web", None)
        if webtools is not None:
            from webtools import WEB_PER_MINUTE
            used = sum(sum(1 for t in q if now - t < 60) for q in webtools.calls.values())
            out.append({"name": "web lookups this minute", "value": "%d / %d" % (used, WEB_PER_MINUTE), "busy": used >= WEB_PER_MINUTE})
        if tools is not None:
            from tools import SCREEN_GAP, SELF_IMAGE_GAP
            last = self.memory.last_screen(self.config.allowed_guild_id or 0)
            left = max(0, SCREEN_GAP - (now - last)) if last else 0
            out.append({"name": "screen capture cooldown", "value": "%ds left" % left if left else "ready", "busy": bool(left)})
            for channel_id, at in (getattr(tools, "last_image_at", {}) or {}).items():
                left = max(0, SELF_IMAGE_GAP - (now - at))
                if left:
                    out.append({"name": "unasked picture in #%s" % (self.channel_name(channel_id) or "?"), "value": "%ds left" % left, "busy": True})
        prof = self.profile
        if prof is not None:
            for kind in ("status", "bio", "pronouns", "username", "avatar", "banner"):
                left = prof.wait_left(kind)
                out.append({"name": "profile %s" % kind, "value": "%dm left" % (left // 60 + 1) if left else "ready", "busy": bool(left)})
            out.append({"name": "renames left this hour", "value": str(prof.names_left()), "busy": not prof.names_left()})
        for key, gap in (("send", 1.0), ("typing", 2.0), ("speak", 2.0), ("image", 5.0), ("nudge", 5.0), ("ping", 30.0)):
            left = self.limits.left(key, gap)
            out.append({"name": "dashboard %s" % key, "value": "%.1fs" % left if left else "ready", "busy": bool(left)})
        return out

    async def tools_tab(self, request):
        stats = self.board.tools
        names = sorted(set(getattr(self.tools, "handlers", {}) or {}) | set(stats))
        rows = []
        for name in names:
            s = stats.get(name) or {}
            calls = s.get("calls", 0)
            rows.append({"name": name, "calls": calls, "errors": s.get("errors", 0), "blocked": s.get("blocked", 0),
                         "last_error": s.get("last_error"), "last_at": s.get("last_at"),
                         "avg_ms": round(s.get("ms", 0) / calls) if calls else None})
        screens = [{"ts": r["ts"], "kind": r["kind"], "who": r["user_name"], "channel": self.channel_name(r["channel_id"])}
                   for r in self.memory.screen_entries(20)]
        desk = []
        try:
            from desktop import recent_actions
            for r in recent_actions(self.memory, 30):
                desk.append({"ts": r["ts"], "tool": r["tool"], "outcome": self.board.redact(str(r["outcome"]))[:80],
                             "who": self.live.member_name(r["user_id"]) or "?"})
        except Exception as err:
            self.board.log("web: desktop log failed: %r" % err)
        talk = []
        try:
            from messaging import recent_messages
            for r in recent_messages(self.memory, 30):
                talk.append({"ts": r["ts"], "kind": r["kind"], "who": r["user_name"], "to": r["target_name"], "ok": bool(r["ok"]), "why": r["why"], "text": self.board.redact(str(r["text"]))[:120]})
        except Exception as err:
            self.board.log("web: messaging log failed: %r" % err)
        return self.reply({
            "messaging": talk,
            "desktop": desk,
            "tools": rows,
            "switches": self.switches(self.memory),
            "rates": self.rates(),
            "blocked": list(self.board.blocked),
            "screen_log": screens,
            "web_calls": list(self.board.web_calls),
            "commands": [{"name": n, "what": w, "owner": o} for n, w, o in COMMANDS],
        })

    async def check_slur(self, request):
        from profiles import check_text
        from tools import ROLE_PING, has_slur
        data = await self.body(request)
        text = self.text(data, "text", 1, 2000)
        reason = None
        try:
            check_text(text)
            if has_slur(text):
                reason = "can't use that word"
            elif ROLE_PING.search(text):
                reason = "no role pings"
        except ValueError as err:
            reason = str(err)
        return self.reply({"blocked": bool(reason), "reason": reason})

    async def check_echo(self, request):
        from tools import echoes
        data = await self.body(request)
        text = self.text(data, "text", 1, 2000)
        against = self.text(data, "against", 0, 2000)
        mine = False
        channel = self.snowflake(data, "channel", required=False)
        if channel:
            mine = any(r.get("is_bot") and echoes(text, r["text"]) for r in self.memory.recent(channel, 30))
        return self.reply({"echo": bool(against) and echoes(text, against), "repeats_herself": mine})

    async def logs_tab(self, request):
        return self.reply({"lines": list(self.board.logs), "audit": self.memory.audit_rows(100)})

    async def logs_text(self, request):
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(self.clock()))
        response = web.Response(text="\n".join(self.board.logs) + "\n", content_type="text/plain")
        response.headers["Content-Disposition"] = 'attachment; filename="cinder-%s.log"' % stamp
        return response

    async def read_gpu(self):
        out = {"apps": [], "ollama": [], "apps_error": None, "ollama_error": None}
        try:
            out["apps"] = parse_apps(await self.apps())
        except Exception as err:
            out["apps_error"] = str(err)[:200] or type(err).__name__
        llm = self.llm()
        running = getattr(llm, "running", None)
        if running is not None:
            try:
                found = await asyncio.wait_for(running(), 4)
                for m in (found or {}).get("models", []) or []:
                    out["ollama"].append({"name": m.get("name"), "vram_mb": finite((m.get("size_vram") or 0) / 1048576),
                                          "size_mb": finite((m.get("size") or 0) / 1048576), "until": m.get("expires_at")})
            except Exception as err:
                out["ollama_error"] = self.board.redact(str(err))[:200] or type(err).__name__
        return out

    async def gpu_tab(self, request):
        vram, info = await asyncio.gather(self.vram.get(), self.gpu_info.get())
        llm = self.llm()
        return self.reply(dict(info, cards=vram.get("cards"), error=vram.get("error"),
                               manager=self.gpu.status() if self.gpu is not None else None,
                               model=getattr(self.config, "local_model", None), llm=getattr(llm, "last_stats", None)))

    def gate_changes(self):
        guild = self.guild()
        gate = getattr(self.client, "gate", None)
        everyone = getattr(guild, "id", None)
        crew = None
        if gate is not None and guild is not None:
            try:
                crew = getattr(gate.crew_role(guild), "id", None)
            except Exception:
                crew = None
        by_channel = {}
        for row in self.memory.gate_changes():
            target = "@everyone" if row["target_id"] == everyone else "crew" if row["target_id"] == crew else "role"
            by_channel.setdefault(row["channel_id"], []).append({"target": target, "perm": row["perm"], "before": row["before"]})
        return [{"channel": self.channel_name(c) or "gone", "changes": rows} for c, rows in by_channel.items()]

    async def server_tab(self, request):
        memory = self.memory
        info = self.gate_info(memory)
        guild_info = self.live.guild_info()
        answered = memory.count("consent")
        start = memory.get_state("verify_channel")
        return self.reply({
            "gate": info,
            "funnel": [
                {"name": "people", "value": (guild_info or {}).get("humans")},
                {"name": "verified (crew)", "value": info["crew"]},
                {"name": "answered consent", "value": answered},
                {"name": "opted in", "value": info["opted_in"]},
            ],
            "start_here": {"set": bool(start), "channel": self.channel_name(start) if start else None,
                           "made_by_setup": memory.get_state("start_created") == start if start else False,
                           "post": bool(memory.get_state("verify_message"))},
            "changes": self.gate_changes(),
            "guild": guild_info,
            "ping_hours": getattr(self.config, "ping_hours", 2.0),
        })

    async def server_ping(self, request):
        await self.body(request)
        self.limits.hit("ping", 30.0)
        sent = await self.live.ping_now()
        return self.reply({"ok": True, "pinged": sent})

    async def server_setup(self, request):
        data = await self.body(request)
        if data.get("confirm") != "setup":
            raise Fail(400, "type setup to confirm")
        self.limits.hit("setup", 10.0)
        report = await self.live.run_setup(False)
        return self.reply({"ok": True, "report": str(report)[:4000]})

    async def server_undo(self, request):
        data = await self.body(request)
        if data.get("confirm") != "undo":
            raise Fail(400, "type undo to confirm")
        self.limits.hit("setup", 10.0)
        report = await self.live.run_setup(True)
        return self.reply({"ok": True, "report": str(report)[:4000]})


async def start_web(client, config, live=None):
    dash = Dash(client, config, config.web_key, config.base_path, live=live)
    runner = web.AppRunner(dash.app(), access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, config.web_bind or "127.0.0.1", config.web_port)
    await site.start()
    print("web: dashboard on %s:%s%s/" % (config.web_bind, config.web_port, dash.base), flush=True)
    return runner
