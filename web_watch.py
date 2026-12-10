import base64
import binascii
import html
import os
import json
import secrets
from pathlib import Path

from aiohttp import web

import watch
from watch import norm
from web_api import NONCE, Fail

UI = Path(__file__).resolve().parent / "ui"
CAP = watch.MAX_FRAME * 4 // 3 + 2048
QUIET_PATH = "/watch/api/frame"


def page_parts():
    return tuple((UI / n).read_text() for n in ("watch.html", "watch.css", "watch.js"))


def selftest_part():
    return (UI / "watch-selftest.html").read_text()


def user_of(request):
    user = norm(request.headers.get("Remote-User"))
    if not user:
        raise Fail(403, "log in through the gate first")
    return user


async def read_capped(request, cap):
    if request.content_length is not None and request.content_length > cap:
        raise Fail(413, "too big")
    buf = bytearray()
    async for chunk in request.content.iter_chunked(65536):
        buf += chunk
        if len(buf) > cap:
            raise Fail(413, "too big")
    return bytes(buf)


def fail(err):
    return Fail(err.status, err.text)


class Public:
    open_users = True

    def __init__(self, dash, watcher, owner=None):
        self.dash = dash
        self.watcher = watcher
        self.owner_name = owner

    def owner(self, request):
        return norm(request.headers.get("Remote-User")) == (self.owner_name or norm(os.environ.get("WEB_OWNER_USER") or "ned"))

    def who(self, request):
        user = user_of(request)
        if not self.watcher.may(user, self.owner(request)):
            raise Fail(403, "you're not on the watch list, ask the owner to add you")
        return user

    def mount(self, app, prefixes):
        for prefix in prefixes:
            app.router.add_get(prefix + "/watch", self.page, allow_head=False)
            app.router.add_get(prefix + "/watch/", self.page, allow_head=False)
            app.router.add_get(prefix + "/watch/selftest", self.selftest, allow_head=False)
            app.router.add_get(prefix + "/watch/api/me", self.me, allow_head=False)
            app.router.add_get(prefix + "/watch/api/mine", self.mine, allow_head=False)
            app.router.add_get(prefix + "/watch/api/session", self.session, allow_head=False)
            app.router.add_post(prefix + "/watch/api/start", self.start)
            app.router.add_post(prefix + QUIET_PATH, self.frame)
            app.router.add_post(prefix + "/watch/api/stop", self.stop)

    async def page(self, request):
        try:
            user_of(request)
        except Fail as err:
            return web.Response(text="<!doctype html><title>Cinder watch</title><p>%s</p>" % html.escape(err.message), status=err.status, content_type="text/html")
        nonce = secrets.token_urlsafe(18)
        request[NONCE] = nonce
        token = self.dash.mint()
        body, css, js = page_parts()
        base = html.escape(self.dash.base + "/watch", quote=True)
        body = body.replace("__CSS__", css).replace("__JS__", js).replace("__NONCE__", nonce).replace("__BASE__", base).replace("__CSRF__", token)
        response = web.Response(text=body, content_type="text/html")
        self.dash.set_cookie(request, response, token)
        return response

    async def selftest(self, request):
        self.who(request)
        nonce = secrets.token_urlsafe(18)
        request[NONCE] = nonce
        token = self.dash.mint()
        base = html.escape(self.dash.base + "/watch", quote=True)
        body = selftest_part().replace("__NONCE__", nonce).replace("__BASE__", base).replace("__CSRF__", token)
        response = web.Response(text=body, content_type="text/html")
        self.dash.set_cookie(request, response, token)
        return response

    async def me(self, request):
        user = user_of(request)
        allowed = self.watcher.may(user, self.owner(request))
        return self.dash.reply({
            "user": user, "allowed": allowed, "on": self.watcher.on(), "vision": bool(self.watcher.vision),
            "idle": self.watcher.idle, "limit_minutes": round(self.watcher.hard / 60),
            "frame_gap": watch.FRAME_GAP, "max_side": 768, "quality": 0.6, "max_bytes": watch.MAX_FRAME,
        })

    async def session(self, request):
        user_of(request)
        token = self.dash.mint()
        response = self.dash.reply({"csrf": token})
        self.dash.set_cookie(request, response, token)
        return response

    async def mine(self, request):
        user = self.who(request)
        try:
            return self.dash.reply(self.watcher.mine(request.query.get("sid", ""), user))
        except watch.WatchError as err:
            raise fail(err)

    async def start(self, request):
        user = self.who(request)
        data = await self.dash.body(request)
        try:
            s, token = self.watcher.start(user, str(data.get("kind") or ""), data.get("consent"), self.owner(request))
        except watch.WatchError as err:
            raise fail(err)
        return self.dash.reply({"sid": s.sid, "token": token, "kind": s.kind})

    async def frame(self, request):
        user = self.who(request)
        raw = await read_capped(request, CAP)
        try:
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("not an object")
            image = base64.b64decode(str(data.get("frame") or ""), validate=True)
        except (binascii.Error, ValueError):
            raise Fail(400, "bad frame")
        try:
            s = self.watcher.accept(str(data.get("sid") or ""), user, request.headers.get("X-Watch-Token", ""), image)
        except watch.WatchError as err:
            raise fail(err)
        return self.dash.reply({"ok": True, "frames": s.count, "seeing": s.lines[-1][1] if s.lines else ""})

    async def stop(self, request):
        user = user_of(request)
        data = await self.dash.body(request)
        try:
            s = self.watcher.find(str(data.get("sid") or ""), user)
        except watch.WatchError:
            return self.dash.reply({"ok": True, "stopped": 0})
        self.watcher.drop(s.sid)
        return self.dash.reply({"ok": True, "stopped": 1})


class Admin:
    def __init__(self, dash, watcher):
        self.dash = dash
        self.watcher = watcher

    def mount(self, app, prefixes):
        for prefix in prefixes:
            app.router.add_get(prefix + "/api/watch", self.board, allow_head=False)
            app.router.add_post(prefix + "/api/watch/stop_all", self.stop_all)
            app.router.add_post(prefix + "/api/watch/toggle", self.toggle)
            app.router.add_post(prefix + "/api/watch/allow", self.allow)

    async def board(self, request):
        return self.dash.reply(self.watcher.board())

    async def stop_all(self, request):
        await self.dash.body(request)
        return self.dash.reply({"ok": True, "stopped": self.watcher.stop_all()})

    async def toggle(self, request):
        data = await self.dash.body(request)
        self.watcher.set_on(self.dash.flag(data, "on"))
        return self.dash.reply(self.watcher.board())

    async def allow(self, request):
        data = await self.dash.body(request)
        action = data.get("action")
        if action not in ("add", "remove"):
            raise Fail(400, "action must be add or remove")
        try:
            self.watcher.edit(data.get("name"), action == "add")
        except watch.WatchError as err:
            raise fail(err)
        return self.dash.reply(self.watcher.board())


def mount(dash, app, prefixes, watcher=None, owner=None):
    watcher = watcher or watch.watcher
    if watcher.memory is None:
        watcher.attach(dash.memory)
    quiet = dash.audit

    def audit(request, ok):
        if request.path.endswith(QUIET_PATH):
            return None
        return quiet(request, ok)

    dash.audit = audit
    Public(dash, watcher, owner).mount(app, prefixes)
    Admin(dash, watcher).mount(app, prefixes)
    return watcher
