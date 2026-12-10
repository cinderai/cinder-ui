import asyncio
import hmac
import json
import os
import secrets
from pathlib import Path

from aiohttp import web

import avatar
from web_api import NONCE

UI = Path(__file__).resolve().parent / "ui"
TYPES = {".png": "image/png", ".json": "application/json"}
MAX_FILE = 16 * 1024 * 1024
MAX_SUBS = 8
TESTS = ("speak", "emotion", "react", "idle", "thinking", "listening", "mood")


def page_parts():
    return tuple((UI / n).read_text() for n in ("avatar.html", "avatar.css", "avatar-core.js", "avatar-menu.js", "avatar.js"))


class Face:
    def __init__(self, dash, bus=None, env=None, beat=15):
        self.dash = dash
        self.bus = bus or avatar.bus
        self.env = os.environ if env is None else env
        self.beat = beat
        self.seen = None
        self.allowed = {"atlas.json"}

    @property
    def memory(self):
        return self.dash.memory

    def folder(self):
        given = self.env.get("AVATAR_DIR", "").strip()
        if given:
            return Path(given)
        local = Path(self.dash.data) / "avatar"
        return local if local.is_dir() else Path("/srv/cinder/avatar")

    def token(self):
        fixed = self.env.get("WEB_AVATAR_TOKEN", "").strip()
        if fixed:
            return fixed
        held = self.memory.get_state("avatar_token")
        if not held:
            held = self.renew_token()
        return held

    def renew_token(self):
        held = secrets.token_urlsafe(48)
        self.memory.set_state("avatar_token", held)
        return held

    def token_ok(self, given):
        if not given:
            return False
        try:
            want = self.token()
        except Exception:
            return False
        return bool(want) and hmac.compare_digest(given.encode("utf-8", "replace"), want.encode("utf-8", "replace"))

    def open(self, handler):
        return getattr(handler, "__self__", None) is self and getattr(handler, "__func__", None) in (Face.page, Face.events, Face.asset)

    @web.middleware
    async def gate(self, request, handler):
        try:
            matched = request.match_info.handler
        except Exception:
            matched = None
        if self.open(matched) and "token" in request.query:
            if request.method == "GET" and self.token_ok(request.query.get("token", "")):
                return await matched(request)
            return web.json_response({"error": "unauthorized"}, status=401)
        return await handler(request)

    async def headers(self, request, response):
        try:
            matched = request.match_info.handler
        except Exception:
            return
        if not self.open(matched):
            return
        csp = response.headers.get("Content-Security-Policy", "")
        if csp:
            response.headers["Content-Security-Policy"] = csp.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["X-Content-Type-Options"] = "nosniff"

    def mount(self, app, prefixes):
        for prefix in prefixes:
            app.router.add_get(prefix + "/avatar", self.page, allow_head=False)
            app.router.add_get(prefix + "/avatar/events", self.events, allow_head=False)
            app.router.add_get(prefix + "/avatar/assets/{name}", self.asset, allow_head=False)
            app.router.add_get(prefix + "/api/avatar", self.info, allow_head=False)
            app.router.add_post(prefix + "/api/avatar/token", self.renew)
            app.router.add_post(prefix + "/api/avatar/test", self.test)
        app.middlewares.insert(0, self.gate)
        app.on_response_prepare.append(self.headers)
        app.on_shutdown.append(self.close)

    async def close(self, app):
        self.bus.close()

    async def page(self, request):
        nonce = secrets.token_urlsafe(18)
        request[NONCE] = nonce
        body, css, core, menu, js = page_parts()
        body = body.replace("__SCENE__", (UI / "avatar-scene.js").read_text()).replace("__CSS__", css).replace("__CORE__", core).replace("__MENU__", menu).replace("__JS__", js).replace("__NONCE__", nonce)
        return web.Response(text=body, content_type="text/html")

    def whitelist(self, folder):
        path = folder / "atlas.json"
        try:
            stamp = (str(path), path.stat().st_mtime_ns)
        except OSError:
            return {"atlas.json"}
        if stamp != self.seen:
            try:
                self.allowed = {"atlas.json"} | avatar.files(json.loads(path.read_text()))
            except (OSError, ValueError):
                self.allowed = {"atlas.json"}
            self.seen = stamp
        return self.allowed

    async def asset(self, request):
        name = request.match_info.get("name", "")
        folder = self.folder()
        if name not in self.whitelist(folder) or "/" in name or "\\" in name or name.startswith("."):
            raise web.HTTPNotFound()
        kind = TYPES.get(os.path.splitext(name)[1].lower())
        root = folder.resolve()
        path = (folder / name).resolve()
        if kind is None or path.parent != root or not path.is_file() or path.stat().st_size > MAX_FILE:
            raise web.HTTPNotFound()
        response = web.Response(body=path.read_bytes(), content_type=kind)
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    async def events(self, request):
        if len(self.bus.subs) >= MAX_SUBS:
            return web.json_response({"error": "too many viewers"}, status=429)
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream", "X-Accel-Buffering": "no"})
        await response.prepare(request)
        sub = self.bus.subscribe()
        try:
            await response.write(b"retry: 2000\n\n")
            while not sub.dead or not sub.q.empty():
                try:
                    ev = await asyncio.wait_for(sub.q.get(), self.beat)
                except asyncio.TimeoutError:
                    await response.write(b": beat\n\n")
                    continue
                if ev is None:
                    break
                await response.write(avatar.sse(ev))
        except (ConnectionResetError, RuntimeError):
            pass
        finally:
            self.bus.drop(sub)
        return response

    def lan_url(self):
        config = self.dash.config
        host = self.env.get("AVATAR_LAN_HOST", "").strip() or getattr(config, "web_bind", "") or ""
        if host in ("", "0.0.0.0", "::", "127.0.0.1", "localhost"):
            host = "198.51.100.140"
        port = getattr(config, "web_port", 8088)
        return "http://%s:%s%s/avatar?token=%s&transparent=1" % (host, port, self.dash.base, self.token())

    async def info(self, request):
        folder = self.folder()
        return self.dash.reply({
            "url": self.lan_url(),
            "preview": self.dash.base + "/avatar",
            "fixed": bool(self.env.get("WEB_AVATAR_TOKEN", "").strip()),
            "dir": str(folder),
            "problems": avatar.check(folder),
            "viewers": len(self.bus.subs),
            "mood": self.bus.mood,
            "emotions": list(avatar.EMOTIONS),
            "moods": list(avatar.MOODS),
        })

    async def renew(self, request):
        if self.env.get("WEB_AVATAR_TOKEN", "").strip():
            return self.dash.reply({"error": "the token is fixed by WEB_AVATAR_TOKEN"}, 400)
        self.renew_token()
        self.bus.close()
        return self.dash.reply({"url": self.lan_url()})

    async def test(self, request):
        data = await self.dash.body(request)
        kind = data.get("kind")
        if kind not in TESTS:
            return self.dash.reply({"error": "kind must be one of " + ", ".join(TESTS)}, 400)
        if kind == "speak":
            text = str(data.get("text") or "hey chat, this is me testing my face")[:300]
            emotion = data.get("emotion") if data.get("emotion") in avatar.EMOTIONS else avatar.feel(text, self.bus.mood)[0]
            n = avatar.plain_len(text)
            ev = {"type": "speak", "text_len": n, "emotion": emotion, "env": avatar.guess(n), "start_ms": avatar.now_ms() + 300}
            tag = avatar.feel(text)[1]
            if tag:
                ev["tag"] = tag
        else:
            ev = {"type": kind, "emotion": data.get("emotion"), "emoji": data.get("emoji"), "mood": data.get("mood"), "who": "ned"}
        if avatar.clean(ev) is None:
            return self.dash.reply({"error": "bad %s" % kind}, 400)
        sent = self.bus.publish(ev)
        return self.dash.reply({"sent": sent, "viewers": len(self.bus.subs)})


def mount(dash, app, prefixes, **kw):
    face = Face(dash, **kw)
    face.mount(app, prefixes)
    return face
