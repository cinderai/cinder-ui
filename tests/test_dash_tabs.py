import asyncio
import base64
import json
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import TestClient, TestServer

import web
from conftest import Clock, FakeImage, FakeSurface
from profiles import Profile
from tools import Tools

KEY = "k" * 40
SECRETS = ("MTIzNDU2Nzg5MDEyMzQ1Njc4.GaBcDe.abcdefghijklmnopqrstuvwxyz12345", "sk-deepseekcanary123456", KEY)
CANARY = "purple-elephant-canary-text"
GENERAL = 123456789012345678
VOICE = 223456789012345678
PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 4000


class FakeService:
    def __init__(self, up=True):
        self.up = up

    async def health(self):
        return self.up


class FakeLLM(FakeService):
    last_stats = {"model": "m", "tokens": 40, "prompt_tokens": 900, "seconds": 1.5, "per_second": 32.0}

    async def running(self):
        return {"models": [{"name": "m", "size_vram": 5 * 1048576 * 1024, "size": 5 * 1048576 * 1024, "expires_at": "2026-12-04T20:00:00Z"}]}


class FakeGpu:
    def __init__(self):
        self.clients = {"llm": FakeLLM(), "whisper": FakeService(False), "tts": FakeService(), "image": FakeService()}
        self.ensured = []

    def status(self):
        return {"resident": ["llm"], "used_mb": 5500, "budget_mb": 16000}

    async def ensure(self, name):
        self.ensured.append(name)

    async def release_all(self):
        pass


class FakeTTS:
    tuning = None

    def __init__(self):
        self.said = []

    async def speak(self, text, tune=None):
        self.said.append((text, tune))
        return b"RIFF" + b"\0" * 40


class FakeVoice:
    def __init__(self):
        self.tts = FakeTTS()
        self.channel_id = None
        self.talking = False
        self.link = None
        self.counts = {}
        self.spoken = []

    @property
    def connected(self):
        return self.channel_id is not None

    async def join_vc(self, channel_id):
        self.channel_id = channel_id

    async def leave_vc(self, reason=""):
        self.channel_id = None

    async def speak(self, text):
        self.spoken.append(text)


class FakeAccount:
    def __init__(self):
        self.calls = []

    async def presence(self, kind, text):
        self.calls.append(("presence", kind, text))

    async def edit(self, **fields):
        self.calls.append(("edit", sorted(fields)))

    async def bio(self, text):
        self.calls.append(("bio", text))

    def names(self):
        return {"mia"}


class FakeCore:
    def __init__(self):
        self.steers = {}
        self.nudged = []
        self.agent = SimpleNamespace(persona="old")

    def steer(self, channel_id, hint):
        if hint:
            self.steers[channel_id] = hint
        else:
            self.steers.pop(channel_id, None)

    async def nudge(self, channel_id, hint):
        self.nudged.append((channel_id, hint))


class FakeGate:
    def __init__(self, memory):
        self.memory = memory

    def enabled(self):
        return True

    def pings_on(self):
        return self.memory.get_state("pings") != "off"

    def set_pings(self, on):
        self.memory.set_state("pings", "on" if on else "off")

    def crew_role(self, guild):
        return SimpleNamespace(id=77, members=[1, 2])

    def unverified(self, guild, role):
        return [3]


class FakeLive:
    def __init__(self):
        self.typed = []
        self.pings = 0
        self.setups = []

    def text_channels(self):
        return [{"id": str(GENERAL), "name": "general", "kind": "text"}]

    def voice_channels(self):
        return [{"id": str(VOICE), "name": "hangout", "kind": "voice", "people": ["mia"]}]

    def voice_people(self, channel_id):
        return [{"name": "mia", "muted": False, "deaf": False}]

    def members(self, query="", limit=10):
        people = [{"id": "111111111111111111", "name": "mia"}, {"id": "222222222222222222", "name": "bo"}]
        return [p for p in people if p["name"].startswith(query.lower())][:limit]

    def member_name(self, user_id):
        return {1: "mia", 2: "bo"}.get(user_id)

    async def typing(self, channel_id, seconds=8):
        self.typed.append(channel_id)

    async def profile(self):
        return {"id": "99", "username": "cinder", "global_name": "Cinder", "avatar": None, "banner": None, "bio": "hi"}

    def forget(self):
        pass

    def guild_info(self):
        return {"name": "friends", "id": "1", "members": 9, "humans": 7, "bots": 2, "text_channels": 1, "voice_channels": 1,
                "roles": 4, "boost_tier": 0, "created": 1600000000.0, "owner": "ned", "icon": None}

    async def ping_now(self):
        self.pings += 1
        return 1

    async def run_setup(self, undo=False):
        self.setups.append(undo)
        return "undid it" if undo else "set it up"


def build(memory, tmp_path, clock=None):
    clock = clock or Clock()
    surface = FakeSurface()
    account = FakeAccount()
    profile = Profile(memory, fetcher=object(), account=account)
    tools = Tools(surface, memory, image=FakeImage(), self_id=99, clock=clock, profile=profile)
    general = SimpleNamespace(id=GENERAL, name="general")
    hangout = SimpleNamespace(id=VOICE, name="hangout")
    guild = SimpleNamespace(id=1, name="friends", member_count=9)
    channels = {GENERAL: general, VOICE: hangout}
    client = SimpleNamespace(
        memory=memory, gpu=FakeGpu(), gate=FakeGate(memory), surface=surface, voice=FakeVoice(), tools=tools,
        core=FakeCore(), user=SimpleNamespace(id=99), latency=0.05, owner_cache=5, is_ready=lambda: True,
        member_name=lambda uid: "ned", get_guild=lambda gid: guild, get_channel=lambda cid: channels.get(cid),
    )
    config = SimpleNamespace(allowed_guild_id=1, owner_id=5, local_model="m", ping_hours=2.0, db_path=str(tmp_path / "data" / "c.db"),
                             discord_token=SECRETS[0], deepseek_api_key=SECRETS[1], web_key=KEY)
    root = tmp_path / "root"
    (root / "services").mkdir(parents=True)
    (root / "persona.md").write_text("you are cinder\n")
    (root / "appearance.md").write_text("gray hair\n")
    (root / "look.txt").write_text("1girl, cat ears\n")
    (root / "services" / "image_server.py").write_text('NEGATIVE = (\n    "lowres, "\n    "bad hands"\n)\n')

    async def smi():
        return "RTX, 6000, 16000, 12\n"

    async def apps():
        return "1234, /usr/bin/ollama, 5000\n"

    d = web.Dash(client, config, KEY, "/cinder", smi=smi, apps=apps, target=web.Board(), live=FakeLive(),
                 root=root, data=tmp_path / "data", clock=clock, mono=clock)

    async def imports(python):
        return {}

    d.import_check = imports
    return d


def run(d, fn):
    async def main():
        client = TestClient(TestServer(d.app()))
        await client.start_server()
        try:
            return await fn(client)
        finally:
            await client.close()

    return asyncio.run(main())


def auth(d, **extra):
    token = d.mint()
    return dict({"X-Cinder-Key": KEY, "X-Cinder-Ask": "1", "X-Cinder-Csrf": token, "Cookie": "cinder_csrf=" + token}, **extra)


async def post(c, d, path, body=None, **extra):
    r = await c.post("/cinder" + path, json=body if body is not None else {}, headers=auth(d, **extra))
    try:
        data = await r.json()
    except Exception:
        data = await r.read()
    return r.status, data


GETS = ["/api/status", "/api/strip", "/api/overview", "/api/chat", "/api/members?q=m", "/api/voice", "/api/profile",
        "/api/images", "/api/memory", "/api/memory?q=cat", "/api/training/count", "/api/persona", "/api/tools",
        "/api/logs", "/api/logs.txt", "/api/gpu", "/api/server", "/api/talk", "/api/session", "/health", "/", "/api/refs",
        "/api/training", "/api/training/check", "/api/favs", "/api/favs?sort=old&page=2&q=x"]


def get_routes(d):
    paths = set()
    for r in d.app().router.routes():
        info = r.resource.get_info() if r.resource else {}
        path = info.get("path") or info.get("formatter")
        if r.method == "GET" and path and path.startswith("/cinder/"):
            paths.add(path[len("/cinder"):])
    return paths


def test_every_get_route_is_listed(memory, tmp_path):
    d = build(memory, tmp_path)
    listed = {p.split("?")[0] for p in GETS} | {"/api/gallery/{name}", "/api/refs/file/{name}", "/api/gallery/thumb/{name}",
                                                      "/api/favs/file/{id}", "/api/favs/thumb/{id}"}
    assert get_routes(d) == listed


def test_every_route_needs_key(memory, tmp_path):
    d = build(memory, tmp_path)

    async def fn(c):
        out = []
        for r in d.app().router.routes():
            path = (r.resource.get_info().get("path") or r.resource.get_info().get("formatter", "")).replace("{name}", "x.png")
            res = await c.request(r.method, path, json={}, headers={"X-Cinder-Ask": "1"})
            out.append(res.status)
        return out

    assert set(run(d, fn)) == {401}


def test_csrf_double_submit(memory, tmp_path):
    d = build(memory, tmp_path)
    good = d.mint()
    other = d.mint()
    forged = "abc.0123456789abcdef0123456789abcdef"

    async def fn(c):
        base = {"X-Cinder-Key": KEY, "X-Cinder-Ask": "1"}
        cases = [
            {},
            {"X-Cinder-Csrf": good},
            {"Cookie": "cinder_csrf=" + good},
            {"X-Cinder-Csrf": good, "Cookie": "cinder_csrf=" + other},
            {"X-Cinder-Csrf": forged, "Cookie": "cinder_csrf=" + forged},
            {"X-Cinder-Csrf": good, "Cookie": "cinder_csrf=" + good},
        ]
        out = []
        for extra in cases:
            r = await c.post("/cinder/api/restart", json={}, headers=dict(base, **extra))
            out.append(r.status)
        return out

    assert run(d, fn) == [403, 403, 403, 403, 403, 200]
    rows = memory.audit_rows()
    assert [r["ok"] for r in rows] == [1, 0, 0, 0, 0, 0]
    assert all(r["action"] == "/api/restart" for r in rows)


def test_page_sets_cookie_and_token(memory, tmp_path):
    d = build(memory, tmp_path)

    async def fn(c):
        r = await c.get("/cinder/", headers={"X-Cinder-Key": KEY, "X-Forwarded-Proto": "https"})
        return r.headers, await r.text()

    headers, body = run(d, fn)
    cookie = headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Secure" in cookie and "Path=/cinder/" in cookie
    token = cookie.split("cinder_csrf=")[1].split(";")[0]
    assert 'data-csrf="%s"' % token in body
    assert body.count("<script") == 1 and "onclick" not in body and "style=" not in body
    assert "media-src 'self' blob:" in headers["Content-Security-Policy"]
    for tab in ("overview", "chat", "voice", "profile", "images", "memory", "persona", "tools", "logs", "server", "training"):
        assert 'id="t-%s"' % tab in body


def test_send_checks(memory, tmp_path):
    d = build(memory, tmp_path)
    memory.log_message(GENERAL, 99, "Cinder", "i love pancakes so much", message_id=5, is_bot=True)
    clock = d.limits.clock

    async def fn(c):
        out = {}
        out["ok"] = await post(c, d, "/api/send", {"channel": str(GENERAL), "text": "hey <@111111111111111111>", "reply_to": "333333333333333333"})
        out["fast"] = await post(c, d, "/api/send", {"channel": str(GENERAL), "text": "another one"})
        for name, body in {
            "everyone": {"channel": str(GENERAL), "text": "hi @everyone"},
            "here": {"channel": str(GENERAL), "text": "yo @ here"},
            "role": {"channel": str(GENERAL), "text": "hi <@&555555555555555555>"},
            "echo": {"channel": str(GENERAL), "text": "I love pancakes so much!"},
            "channel": {"channel": "42", "text": "hi"},
            "long": {"channel": str(GENERAL), "text": "x" * 1901},
            "empty": {"channel": str(GENERAL), "text": "   "},
            "type": {"channel": str(GENERAL), "text": 5},
            "reply": {"channel": str(GENERAL), "text": "ok", "reply_to": "abc"},
        }.items():
            clock.now += 2
            out[name] = await post(c, d, "/api/send", body)
        clock.now += 2
        out["voice_chat"] = await post(c, d, "/api/send", {"channel": str(VOICE), "text": "in the vc chat"})
        return out

    out = run(d, fn)
    assert out["ok"] == (200, {"ok": True, "id": "1001"})
    assert d.client.surface.events[0] == ("send", GENERAL, "hey <@111111111111111111>", 333333333333333333)
    assert out["fast"][0] == 429
    for name in ("everyone", "here", "role", "echo", "channel", "long", "empty", "type", "reply"):
        assert out[name][0] == 400, name
    assert out["voice_chat"][0] == 200


def test_bad_bodies(memory, tmp_path):
    d = build(memory, tmp_path)

    async def fn(c):
        h = auth(d)
        bad_json = await c.post("/cinder/api/facts/add", data="{nope", headers=dict(h, **{"Content-Type": "application/json"}))
        listy = await c.post("/cinder/api/facts/add", json=[1], headers=h)
        huge = await c.post("/cinder/api/facts/add", json={"text": "x" * 70000}, headers=h)
        switch = await c.post("/cinder/api/switch", json={"name": "screen", "on": "yes"}, headers=h)
        unknown = await c.post("/cinder/api/switch", json={"name": "nukes", "on": True}, headers=h)
        fact = await c.post("/cinder/api/facts/edit", json={"id": "1", "text": "x"}, headers=h)
        return bad_json.status, listy.status, huge.status, switch.status, unknown.status, fact.status

    assert run(d, fn) == (400, 400, 413, 400, 400, 400)


def test_privacy_and_secrets(memory, tmp_path):
    d = build(memory, tmp_path)
    memory.log_message(GENERAL, 7, "mia", "my secret is " + CANARY, message_id=11)
    memory.log_message(GENERAL, 99, "Cinder", "her own words here", message_id=12, is_bot=True)
    memory.set_optin(1, True)
    memory.add_fact("mia likes cats")
    d.board.redact = web.Redactor(SECRETS)
    d.board.log("token in a log line %s and %s" % SECRETS[:2])
    d.board.add("decision", author="mia", channel=GENERAL, direct=True, result="answered", tools=["reply_to"], ms=10)
    d.board.tool("send_message", "error: send_message failed: you can't say that word")
    d.gallery.add(PNG, "a cat", False)

    async def fn(c):
        await post(c, d, "/api/check/echo", {"text": "my secret is " + CANARY, "against": "", "channel": str(GENERAL)})
        await post(c, d, "/api/restart")
        out = {}
        for path in GETS:
            r = await c.get("/cinder" + path, headers={"X-Cinder-Key": KEY})
            out[path] = (r.status, await r.text())
        name = d.gallery.names()[0]
        r = await c.get("/cinder/api/gallery/" + name, headers={"X-Cinder-Key": KEY})
        out["gallery"] = (r.status, (await r.read()).decode("latin-1"))
        return out

    out = run(d, fn)
    for path, (status, text) in out.items():
        assert status == 200, path
        assert CANARY not in text, path
        for secret in SECRETS:
            assert secret not in text, path
    assert "her own words here" in out["/api/chat"][1]
    assert "mia likes cats" in out["/api/memory"][1]
    assert json.loads(out["/api/memory"][1])["consent"]["names"] == ["mia"]
    assert json.loads(out["/api/tools"][1])["blocked"][0]["reason"] == "slur filter"


def test_check_endpoints_return_flags_only(memory, tmp_path):
    d = build(memory, tmp_path)
    memory.log_message(GENERAL, 99, "Cinder", "wanna play some minecraft later", message_id=5, is_bot=True)

    async def fn(c):
        return [
            await post(c, d, "/api/check/slur", {"text": "hello friend"}),
            await post(c, d, "/api/check/slur", {"text": "@everyone look"}),
            await post(c, d, "/api/check/echo", {"text": "Wanna play some Minecraft later?", "against": "", "channel": str(GENERAL)}),
            await post(c, d, "/api/check/echo", {"text": "the cake is great", "against": "THE CAKE is great!!"}),
        ]

    ok, mass, mine, echo = run(d, fn)
    assert ok[1] == {"blocked": False, "reason": None}
    assert mass[1]["blocked"] and "everyone" in mass[1]["reason"]
    assert mine[1] == {"echo": False, "repeats_herself": True}
    assert echo[1] == {"echo": True, "repeats_herself": False}


def test_persona_backup_and_revert(memory, tmp_path):
    d = build(memory, tmp_path)
    clock = d.clock

    async def fn(c):
        diff = await post(c, d, "/api/persona/diff", {"name": "persona", "text": "you are cinder\nnew line\n"})
        saved = await post(c, d, "/api/persona/save", {"name": "persona", "text": "you are cinder\nnew line\n"})
        clock.now += 1
        again = await post(c, d, "/api/persona/save", {"name": "persona", "text": "third\n"})
        tab = await (await c.get("/cinder/api/persona", headers={"X-Cinder-Key": KEY})).json()
        reverted = await post(c, d, "/api/persona/revert", {"backup": saved[1]["backup"]})
        bad = [
            await post(c, d, "/api/persona/save", {"name": "../cinder.env", "text": "x"}),
            await post(c, d, "/api/persona/revert", {"backup": "../persona.md"}),
            await post(c, d, "/api/persona/revert", {"backup": "persona-20990101-000000-000.md"}),
        ]
        reload = await post(c, d, "/api/persona/reload")
        return diff, saved, again, tab, reverted, bad, reload

    diff, saved, again, tab, reverted, bad, reload = run(d, fn)
    assert "+new line" in diff[1]["diff"] and diff[1]["same"] is False
    assert saved[0] == 200 and saved[1]["backup"].startswith("persona-")
    backups = tmp_path / "data" / "persona-backups"
    assert (backups / saved[1]["backup"]).read_text() == "you are cinder\n"
    assert (backups / again[1]["backup"]).read_text() == "you are cinder\nnew line\n"
    assert len(tab["backups"]) == 2
    assert reverted[0] == 200
    assert (tmp_path / "root" / "persona.md").read_text() == "you are cinder\n"
    assert len(list(backups.iterdir())) == 3
    assert [b[0] for b in bad] == [400, 404, 404]
    assert reload[0] == 200
    assert d.client.core.agent.persona == "you are cinder\n\n\ngray hair\n"


def test_profile_owner_override(memory, tmp_path):
    d = build(memory, tmp_path)
    memory.set_state("profile_on", "0")
    profile = d.client.tools.profile
    clock = d.client.tools.clock

    async def fn(c):
        out = {}
        out["first"] = await post(c, d, "/api/profile/status", {"kind": "playing", "text": "minecraft"})
        out["again"] = await post(c, d, "/api/profile/status", {"kind": "custom", "text": "napping"})
        out["forced"] = await post(c, d, "/api/profile/status", {"kind": "custom", "text": "napping", "force": True})
        out["slur"] = await post(c, d, "/api/profile/bio", {"text": "hi @everyone"})
        out["kind"] = await post(c, d, "/api/profile/status", {"kind": "streaming", "text": "x"})
        out["name1"] = await post(c, d, "/api/profile/username", {"text": "ashcat"})
        clock.now += 700
        out["name2"] = await post(c, d, "/api/profile/username", {"text": "embercat"})
        out["name3"] = await post(c, d, "/api/profile/username", {"text": "sootcat", "force": True})
        out["close"] = await post(c, d, "/api/profile/username", {"text": "mia", "force": True})
        out["pic"] = await post(c, d, "/api/profile/picture", {"kind": "avatar", "data": "data:image/png;base64," + base64.b64encode(PNG).decode()})
        out["fake"] = await post(c, d, "/api/profile/picture", {"kind": "banner", "data": base64.b64encode(b"GIF89a" + b"\0" * 10).decode()})
        out["junk"] = await post(c, d, "/api/profile/picture", {"kind": "banner", "data": "!!!"})
        out["tab"] = await (await c.get("/cinder/api/profile", headers={"X-Cinder-Key": KEY})).json()
        return out

    out = run(d, fn)
    assert out["first"][0] == 200
    assert out["again"][0] == 409 and "too recently" in out["again"][1]["error"]
    assert out["forced"][0] == 200
    assert out["slur"][0] == 400 and out["kind"][0] == 400
    assert out["name1"][0] == 200 and out["name2"][0] == 200
    assert out["name3"][0] == 409 and "twice an hour" in out["name3"][1]["error"]
    assert out["close"][0] in (400, 409)
    assert out["pic"][0] == 200
    assert out["fake"][0] == 400 and out["junk"][0] == 400
    assert d.client.surface.events == []
    assert [c[0] for c in profile.account.calls].count("presence") == 2
    tab = out["tab"]
    assert tab["self_edit"] is False and tab["names_left"] == 0
    assert tab["history"][0]["user_name"] == "ned (dashboard)"
    assert tab["status"] == {"kind": "custom", "text": "napping"}


def test_tool_still_respects_switch_and_wait(memory, tmp_path):
    from tools import RunContext
    d = build(memory, tmp_path)
    profile = d.client.tools.profile
    ctx = RunContext(channel_id=GENERAL, guild_id=1, author_id=7, author_name="mia", force=True)
    memory.set_state("profile_on", "0")
    assert "off right now" in asyncio.run(profile.set_status(ctx, "hi"))
    memory.set_state("profile_on", "1")
    assert asyncio.run(profile.set_status(ctx, "hi")).startswith("done")
    assert "too recently" in asyncio.run(profile.set_status(ctx, "again"))


def test_gallery_and_images(memory, tmp_path):
    d = build(memory, tmp_path)
    for i in range(35):
        d.clock.now += 1
        d.gallery.add(PNG, "pic %d" % i)
    assert len(d.gallery.names()) == 30
    assert d.gallery.list()[0]["prompt"] == "pic 34"

    async def fn(c):
        out = {}
        out["make"] = await post(c, d, "/api/images/make", {"prompt": "a cat on a roof", "mine": True})
        out["again"] = await post(c, d, "/api/images/make", {"prompt": "x"})
        name = d.gallery.names()[0]
        out["post"] = await post(c, d, "/api/images/post", {"name": name, "channel": str(GENERAL)})
        out["use"] = await post(c, d, "/api/images/use", {"name": name, "kind": "avatar"})
        out["bad"] = await post(c, d, "/api/images/post", {"name": "../../cinder.env", "channel": str(GENERAL)})
        r = await c.get("/cinder/api/gallery/..%2Fc.db", headers={"X-Cinder-Key": KEY})
        out["peek"] = r.status
        out["tab"] = await (await c.get("/cinder/api/images", headers={"X-Cinder-Key": KEY})).json()
        return out

    out = run(d, fn)
    assert out["again"][0] == 429
    assert d.client.tools.image.prompts[-1] == "a cat on a roof" and d.client.tools.image.portraits[-1] is True
    assert "image" in d.client.gpu.ensured
    assert out["post"][0] == 200 and d.client.surface.events[0][0] == "image"
    assert out["bad"][0] == 404 and out["peek"] == 404
    assert out["tab"]["negative"] == "lowres, bad hands"
    assert out["tab"]["look"] == "1girl, cat ears\n"


def test_tool_images_land_in_gallery(memory, tmp_path, ctx):
    d = build(memory, tmp_path)
    d.client.tools.image.generate = lambda prompt, self_portrait=False: asyncio.sleep(0, PNG)
    asyncio.run(d.client.tools.generate_image(ctx, "draw a fox"))
    assert d.gallery.list()[0]["prompt"] == "draw a fox"


def test_voice_endpoints(memory, tmp_path):
    d = build(memory, tmp_path)
    voice = d.client.voice
    clock = d.limits.clock

    async def fn(c):
        out = {}
        out["speak_off"] = await post(c, d, "/api/voice/speak", {"text": "hi"})
        out["join_bad"] = await post(c, d, "/api/voice/join", {"channel": str(GENERAL)})
        out["join"] = await post(c, d, "/api/voice/join", {"channel": str(VOICE)})
        out["speak"] = await post(c, d, "/api/voice/speak", {"text": "hello everyone"})
        await asyncio.sleep(0)
        out["tune"] = await post(c, d, "/api/voice/tune", {"pitch": 9, "tempo": 1.2})
        out["tune_bad"] = await post(c, d, "/api/voice/tune", {"pitch": "high"})
        out["preview"] = await post(c, d, "/api/voice/preview", {"text": "*laughs* ok", "tune": {"pitch": 0.9}})
        out["tags"] = await post(c, d, "/api/voice/tags", {"text": "lol fine *sighs*"})
        out["tab"] = await (await c.get("/cinder/api/voice", headers={"X-Cinder-Key": KEY})).json()
        clock.now += 5
        out["leave"] = await post(c, d, "/api/voice/leave")
        return out

    out = run(d, fn)
    assert out["speak_off"][0] == 409 and out["join_bad"][0] == 400
    assert out["join"][0] == 200 and voice.spoken == ["hello everyone"]
    assert out["tune"][1]["tune"] == {"pitch": 2.0, "tempo": 1.2, "length": 0.92}
    assert json.loads((tmp_path / "data" / "voice.json").read_text())["pitch"] == 2.0
    assert voice.tts.tuning() == {"pitch": 2.0, "tempo": 1.2, "length": 0.92}
    assert out["tune_bad"][0] == 400
    assert out["preview"][0] == 200 and out["preview"][1].startswith(b"RIFF")
    assert voice.tts.said[-1] == ("[laugh] ok", {"pitch": 0.9, "tempo": 1.2, "length": 0.92})
    assert out["tags"][1]["tags"] == ["laugh", "sigh"]
    assert out["tab"]["people"][0]["name"] == "mia"
    assert out["leave"][0] == 200 and not voice.connected


def test_steer_typing_react(memory, tmp_path):
    d = build(memory, tmp_path)
    core = d.client.core

    async def fn(c):
        out = {}
        out["steer"] = await post(c, d, "/api/steer", {"channel": str(GENERAL), "hint": "ask bo about his exam", "now": False})
        out["chat"] = await (await c.get("/cinder/api/chat", headers={"X-Cinder-Key": KEY})).json()
        out["now"] = await post(c, d, "/api/steer", {"channel": str(GENERAL), "hint": "say hi to mia", "now": True})
        await asyncio.sleep(0)
        out["typing"] = await post(c, d, "/api/typing", {"channel": str(GENERAL)})
        out["react"] = await post(c, d, "/api/react", {"channel": str(GENERAL), "message": "333333333333333333", "emoji": "🔥"})
        out["react_bad"] = await post(c, d, "/api/react", {"channel": str(GENERAL), "message": "333333333333333333", "emoji": "a b"})
        out["members"] = await (await c.get("/cinder/api/members?q=b", headers={"X-Cinder-Key": KEY})).json()
        return out

    out = run(d, fn)
    assert core.steers == {GENERAL: "ask bo about his exam"}
    assert out["chat"]["steers"][0]["name"] == "general"
    assert core.nudged == [(GENERAL, "say hi to mia")]
    assert d.live.typed == [GENERAL]
    assert ("react", 333333333333333333, "🔥") in d.client.surface.events
    assert out["react_bad"][0] == 400
    assert out["members"]["members"] == [{"id": "222222222222222222", "name": "bo"}]


def test_facts_crud(memory, tmp_path):
    d = build(memory, tmp_path)

    async def fn(c):
        added = await post(c, d, "/api/facts/add", {"text": "bo has an exam friday"})
        fact_id = added[1]["id"]
        edited = await post(c, d, "/api/facts/edit", {"id": fact_id, "text": "bo passed his exam"})
        missing = await post(c, d, "/api/facts/delete", {"id": 999})
        found = await (await c.get("/cinder/api/memory?q=passed", headers={"X-Cinder-Key": KEY})).json()
        no_wipe = await post(c, d, "/api/facts/wipe", {"confirm": "yes"})
        await post(c, d, "/api/facts/add", {"text": "second"})
        wiped = await post(c, d, "/api/facts/wipe", {"confirm": "wipe"})
        return added, edited, missing, found, no_wipe, wiped

    added, edited, missing, found, no_wipe, wiped = run(d, fn)
    assert added[0] == 200 and edited[0] == 200 and missing[0] == 404
    assert [f["text"] for f in found["facts"]] == ["bo passed his exam"]
    assert no_wipe[0] == 400 and wiped[1]["cleared"] == 2
    assert memory.count("facts") == 0


def test_fact_edit_updates_search(memory):
    fact_id = memory.add_fact("likes dogs")
    memory.update_fact(fact_id, "likes cats")
    assert [f["text"] for f in memory.search_facts("cats")] == ["likes cats"]
    assert memory.search_facts("dogs") == []
    assert memory.list_facts("100%") == []


def test_server_and_switches(memory, tmp_path):
    d = build(memory, tmp_path)
    memory.note_gate_change(GENERAL, 1, "send_messages", "none")
    memory.note_gate_change(GENERAL, 77, "send_messages", "none")

    async def fn(c):
        out = {}
        out["tab"] = await (await c.get("/cinder/api/server", headers={"X-Cinder-Key": KEY})).json()
        out["ping"] = await post(c, d, "/api/server/ping")
        out["ping2"] = await post(c, d, "/api/server/ping")
        out["setup_no"] = await post(c, d, "/api/server/setup", {"confirm": "undo"})
        out["setup"] = await post(c, d, "/api/server/setup", {"confirm": "setup"})
        for name, on in (("web", False), ("profile", False), ("screen", True), ("pings", False)):
            out[name] = await post(c, d, "/api/switch", {"name": name, "on": on})
        return out

    out = run(d, fn)
    changes = out["tab"]["changes"][0]
    assert changes["channel"] == "general" and {x["target"] for x in changes["changes"]} == {"@everyone", "crew"}
    assert out["tab"]["funnel"][0]["value"] == 7
    assert out["ping"][1]["pinged"] == 1 and out["ping2"][0] == 429
    assert out["setup_no"][0] == 400 and out["setup"][1]["report"] == "set it up"
    assert memory.get_state("web_on") == "0" and memory.get_state("profile_on") == "0"
    assert memory.screen_on() and memory.get_state("pings") == "off"


def test_overview_tools_gpu(memory, tmp_path):
    d = build(memory, tmp_path)
    d.board.add("decision", author="mia", channel=GENERAL, result="answered")
    d.board.add("decision", author="bo", channel=GENERAL, result="quiet")
    d.board.add("turn", name="mia", cut=0.5, whisper=0.4, brain=1.2, tts=0.3, total=2.4)
    web.watch_tools(d.client.tools, d.board)

    async def fn(c):
        await d.sample()
        await d.sample()
        from tools import RunContext
        ctx = RunContext(channel_id=GENERAL, guild_id=1)
        await d.client.tools.dispatch("remember", {"fact": "x"}, ctx)
        await d.client.tools.dispatch("nope", {}, ctx)
        h = {"X-Cinder-Key": KEY}
        await c.get("/cinder/api/status", headers=h)
        return [await (await c.get("/cinder" + p, headers=h)).json() for p in ("/api/overview", "/api/tools", "/api/gpu", "/api/strip", "/api/voice")]

    ov, tl, gpu, strip, voice = run(d, fn)
    assert len(ov["vram"]) >= 2 and ov["vram"][0]["used_mb"] == 6000
    assert ov["busiest"] == [{"name": "general", "count": 2}]
    assert ov["totals"]["answered"] == 1 and ov["llm"]["per_second"] == 32.0
    assert {s["name"] for s in ov["services"]} == {"ollama", "whisper", "tts", "image"}
    rows = {t["name"]: t for t in tl["tools"]}
    assert rows["remember"]["calls"] == 1 and rows["nope"]["errors"] == 1
    assert "set_status" in rows and "think" in rows
    assert gpu["apps"][0]["name"] == "ollama" and gpu["ollama"][0]["vram_mb"] == 5120
    assert strip["bot"] is True and strip["whisper"] is False and strip["gpu"] is True
    assert voice["turns"][0]["brain"] == 1200


def test_audit_never_stores_bodies(memory, tmp_path):
    d = build(memory, tmp_path)

    async def fn(c):
        await post(c, d, "/api/facts/add", {"text": CANARY})

    run(d, fn)
    assert memory.audit_rows()[0]["action"] == "/api/facts/add"
    assert CANARY not in json.dumps(memory.audit_rows())


def test_core_steer_and_nudge(memory, surface):
    from agent import Agent
    from conftest import FakeLLM, call
    from core import Cinder, Incoming
    from decide import Decider
    from tools import Tools

    tools = Tools(surface, memory, self_id=99)
    llm = FakeLLM([call("send_message", text="hey mia whats up"), {"role": "assistant", "content": ""},
                   call("reply_to", message_id=9, text="ok fine"), {"role": "assistant", "content": ""}])
    core = Cinder(SimpleNamespace(allowed_guild_id=1, context_messages=15), memory, Agent(llm, tools, "p"), Decider(FakeLLM([]), cooldown=30), surface)
    memory.log_message(10, 7, "mia", "anyone around", message_id=9)
    result = asyncio.run(core.nudge(10, "say hi to mia"))
    assert result.sent and "say hi to mia" in llm.calls[0]["messages"][0]["content"]
    core.steer(10, "bring up pancakes")
    asyncio.run(core.on_message(Incoming(id=12, channel_id=10, guild_id=1, author_id=7, author_name="mia", text="cinder?", mentioned=True)))
    assert "bring up pancakes" in llm.calls[2]["messages"][0]["content"]
    assert core.steers == {}


def test_ollama_stats():
    from llm import OllamaClient
    c = OllamaClient("http://x", "m")
    c.note({"model": "m", "eval_count": 64, "eval_duration": 2_000_000_000, "prompt_eval_count": 500, "total_duration": 3_000_000_000})
    assert c.last_stats == {"model": "m", "tokens": 64, "prompt_tokens": 500, "seconds": 3.0, "per_second": 32.0}
    c.note({"eval_count": "junk"})
    assert c.last_stats["tokens"] == 64


def test_tts_client_sends_tuning():
    from services import TTSClient
    seen = []

    class Client(TTSClient):
        async def request(self, method, path, **kw):
            seen.append(kw["json"])
            return b"RIFF", "audio/wav"

    c = Client("http://x")
    asyncio.run(c.speak("hi"))
    c.tuning = lambda: {"pitch": 1.2, "tempo": 1.0, "length": 0.9}
    asyncio.run(c.speak("hi"))
    asyncio.run(c.speak("hi", {"pitch": 0.8}))
    assert seen == [{"text": "hi"}, {"text": "hi", "pitch": 1.2, "tempo": 1.0, "length": 0.9}, {"text": "hi", "pitch": 0.8}]


def test_discord_live_reads_guild():
    from web_live import DiscordLive
    mia = SimpleNamespace(id=1, bot=False, display_name="mia", name="mia_x", global_name=None, voice=SimpleNamespace(self_mute=True, mute=False, self_deaf=False, deaf=False))
    bot = SimpleNamespace(id=2, bot=True, display_name="robot", name="robot", global_name=None)
    vc = SimpleNamespace(id=5, name="hangout", members=[mia, bot])
    guild = SimpleNamespace(text_channels=[SimpleNamespace(id=4, name="general")], voice_channels=[vc], members=[mia, bot],
                            get_member=lambda uid: {1: mia}.get(uid))
    client = SimpleNamespace(get_guild=lambda gid: guild, get_channel=lambda cid: {5: vc}.get(cid))
    live = DiscordLive(client, SimpleNamespace(allowed_guild_id=1, owner_id=0))
    assert live.text_channels() == [{"id": "4", "name": "general", "kind": "text"}]
    assert live.voice_channels()[0]["people"] == ["mia"]
    assert live.voice_people(5) == [{"name": "mia", "muted": True, "deaf": False}]
    assert live.members("mi") == [{"id": "1", "name": "mia"}] and live.members("ro") == []
    assert live.member_name(1) == "mia"


def test_owner_link_picture_needs_web_switch(memory, tmp_path):
    d = build(memory, tmp_path)
    memory.set_state("web_on", "0")

    async def fn(c):
        link = await post(c, d, "/api/profile/picture", {"kind": "avatar", "url": "https://example.com/a.png"})
        upload = await post(c, d, "/api/profile/picture", {"kind": "avatar", "data": base64.b64encode(PNG).decode()})
        return link, upload

    link, upload = run(d, fn)
    assert link[0] == 409 and "web access is off" in link[1]["error"]
    assert upload[0] == 200
