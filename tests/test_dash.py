import asyncio
import io
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import TestClient, TestServer

import web
from config import load
from core import Cinder, Incoming

KEY = "k" * 40
ASK = {"X-Cinder-Key": KEY, "X-Cinder-Ask": "1"}


class FakeGpu:
    def __init__(self):
        self.clients = {"llm": FakeService(True), "whisper": FakeService(False)}
        self.unloaded = 0

    def status(self):
        return {"resident": ["llm"], "used_mb": 5500, "budget_mb": 16000}

    async def release_all(self):
        self.unloaded += 1


class FakeService:
    def __init__(self, up):
        self.up = up

    async def health(self):
        return self.up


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
        return SimpleNamespace(members=[1, 2, 3])

    def unverified(self, guild, role):
        return [4]


class Sender:
    def __init__(self):
        self.sent = []

    async def send(self, channel_id, text, reply_to=None):
        self.sent.append((channel_id, text))
        return 777


def fake_client(memory):
    general = SimpleNamespace(id=123456789012345678, name="general")
    guild = SimpleNamespace(name="friends", member_count=9, text_channels=[general])
    channels = {general.id: general}
    return SimpleNamespace(
        memory=memory,
        gpu=FakeGpu(),
        gate=FakeGate(memory),
        surface=Sender(),
        voice=SimpleNamespace(connected=False, channel_id=None, talking=False, link=None, counts={}),
        user=SimpleNamespace(id=99),
        latency=float("inf"),
        owner_cache=5,
        is_ready=lambda: True,
        member_name=lambda uid: "ned",
        get_guild=lambda gid: guild,
        get_channel=lambda cid: channels.get(cid),
    )


def config(**kw):
    base = dict(allowed_guild_id=1, owner_id=5, local_model="m", ping_hours=2.0, db_path="/nonexistent/x.db")
    base.update(kw)
    return SimpleNamespace(**base)


async def smi():
    return "RTX, 6000, 16000, 12\n"


def dash(memory, base="/cinder", clock=None):
    kw = {"clock": clock} if clock else {}
    return web.Dash(fake_client(memory), config(), KEY, base, smi=smi, target=web.Board(), **kw)


def go(d, fn):
    async def main():
        app = d.app()
        CSRF[id(app)] = d
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            return await fn(client)
        finally:
            await client.close()

    return asyncio.run(main())


CSRF = {}


def csrf_for(d):
    token = d.mint()
    return {"X-Cinder-Csrf": token, "Cookie": "cinder_csrf=" + token}


def post(c, path, body=None, **headers):
    d = CSRF.get(id(c.server.app))
    extra = csrf_for(d) if d is not None else {}
    return c.post(path, json=body or {}, headers=dict(ASK, **extra, **headers))


def test_refuses_without_key(memory):
    with pytest.raises(RuntimeError):
        web.Dash(fake_client(memory), config(), "", "/cinder")
    off = SimpleNamespace(web_key="", base_path="/cinder", web_bind="127.0.0.1", web_port=0)
    with pytest.raises(RuntimeError):
        asyncio.run(web.start_web(fake_client(memory), off))


def test_auth_required(memory):
    async def fn(c):
        out = []
        for headers in ({}, {"X-Cinder-Key": "nope"}, {"X-Cinder-Key": KEY}):
            for path in ("/cinder/health", "/cinder/api/status", "/cinder/"):
                r = await c.get(path, headers=headers)
                out.append(r.status)
        r = await c.post("/cinder/api/restart", json={}, headers={"X-Cinder-Ask": "1"})
        out.append(r.status)
        return out

    assert go(dash(memory), fn) == [401] * 6 + [200] * 3 + [401]


def test_headers_on_every_response(memory):
    async def fn(c):
        bad = await c.get("/cinder/api/status")
        page = await c.get("/cinder/", headers={"X-Cinder-Key": KEY})
        return bad.headers, page.headers, await page.text()

    bad, page, body = go(dash(memory), fn)
    for h in (bad, page):
        assert h["X-Frame-Options"] == "DENY"
        assert h["Cache-Control"] == "no-store"
        assert "default-src 'self'" in h["Content-Security-Policy"]
    nonce = page["Content-Security-Policy"].split("'nonce-")[1].split("'")[0]
    assert body.count('<script nonce="%s">' % nonce) == 1
    assert body.count("<script") == 1
    assert KEY not in body
    assert "onclick" not in body and "style=" not in body


def test_prefix_kept_or_stripped(memory):
    async def fn(c):
        h = {"X-Cinder-Key": KEY}
        a = await c.get("/cinder/health", headers=h)
        b = await c.get("/health", headers=h)
        s = await c.get("/api/status", headers=h)
        bare = await c.get("/cinder", headers=h, allow_redirects=False)
        page = await c.get("/", headers=h)
        return a.status, b.status, s.status, bare.status, bare.headers.get("Location"), await page.text()

    a, b, s, bare, loc, body = go(dash(memory), fn)
    assert (a, b, s, bare, loc) == (200, 200, 200, 302, "/cinder/")
    assert 'data-base="/cinder"' in body


def test_root_mount(memory):
    async def fn(c):
        h = {"X-Cinder-Key": KEY}
        return (await c.get("/health", headers=h)).status, await (await c.get("/", headers=h)).text()

    status, body = go(dash(memory, base=""), fn)
    assert status == 200
    assert 'data-base=""' in body


def test_status_payload(memory):
    memory.add_fact("likes cats")
    memory.set_optin(1, True)
    memory.set_optin(2, False)
    memory.set_optin(3, False)
    memory.set_state("profile_on", "0")
    d = dash(memory)
    d.board.add("decision", author="mia", channel=123456789012345678, direct=True, result="answered", rounds=2, tools=["reply_to"], ms=40)
    d.board.add("heard", "hello cinder", name="mia", ms=900)
    d.board.add("packets", counts={"mia": 50})

    async def fn(c):
        r = await c.get("/cinder/api/status", headers={"X-Cinder-Key": KEY})
        return r.status, await r.text(), await r.json()

    status, raw, s = go(d, fn)
    assert status == 200
    assert "Infinity" not in raw and "NaN" not in raw
    assert s["bot"]["latency_ms"] is None
    assert s["bot"]["owner"] == "ned"
    assert s["services"] == {"ollama": True, "whisper": False}
    assert s["gpu"]["cards"][0]["used_mb"] == 6000
    assert s["gpu"]["manager"]["resident"] == ["llm"]
    assert s["gate"]["crew"] == 3 and s["gate"]["opted_in"] == 1 and s["gate"]["opted_out"] == 2
    assert s["switches"]["profile"] is False and s["switches"]["web"] is True and s["switches"]["screen"] is False
    assert s["memory"]["facts"] == 1
    assert s["channels"] == [{"id": "123456789012345678", "name": "general"}]
    assert s["decisions"][0]["channel_name"] == "general"
    assert "text" not in s["decisions"][0]
    assert s["heard"][0]["text"] == "hello cinder"
    assert s["voice"]["packets"][0]["total"] == 50
    assert len(s["hours"]) == 24


def test_vram_cached():
    calls = []
    now = [0.0]

    async def fetch():
        calls.append(1)
        return len(calls)

    async def main():
        c = web.Cached(fetch, 2, clock=lambda: now[0])
        a = await c.get()
        b = await c.get()
        now[0] = 2.5
        return a, b, await c.get()

    assert asyncio.run(main()) == (1, 1, 2)


def test_redaction():
    r = web.Redactor(["supersecretvalue123"])
    token = "MTIzNDU2Nzg5MDEyMzQ1Njc4.GaBcDe.abcdefghijklmnopqrstuvwxyz12345"
    lines = [
        "login with %s" % token,
        "Authorization: Bot abcdefghijklmnopqrstuvwxyz0123",
        "Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123",
        "DEEPSEEK_API_KEY=sk-abcdef1234567890",
        "url?token=hunter2hunter2&x=1",
        '{"api_key": "abc123xyz"}',
        "\x1b[31mkey is supersecretvalue123\x1b[0m",
    ]
    out = "\n".join(r(x) for x in lines)
    for secret in (token, "abcdefghijklmnopqrstuvwxyz0123", "sk-abcdef", "hunter2", "abc123xyz", "supersecretvalue123", "\x1b"):
        assert secret not in out
    assert r("cinder is up as Cinder#1234") == "cinder is up as Cinder#1234"


def test_tee_captures_and_redacts():
    b = web.Board()
    b.redact = web.Redactor(["topsecret99"])
    stream = io.StringIO()
    tee = web.Tee(stream, b.log)
    tee.write("hello ")
    tee.write("world topsecret99\nsecond")
    assert list(b.logs) == ["hello world [hidden]"]
    tee.write("\n")
    assert list(b.logs)[-1] == "second"
    assert "topsecret99" in stream.getvalue()


def test_rings_capped():
    b = web.Board()
    for i in range(300):
        b.log("line %d" % i)
        b.add("heard", "x%d" % i, name="a")
        b.add("decision", author="a", channel=1, result="quiet")
    assert len(b.logs) == 300 and b.logs[-1] == "line 299"
    assert len(b.heard) == 50
    assert len(b.decisions) == 50
    assert sum(h["quiet"] for h in b.per_hour()) == 300


def test_hours_roll_off():
    now = [100 * 3600.0]
    b = web.Board(clock=lambda: now[0])
    b.add("decision", result="answered")
    now[0] += 30 * 3600
    b.add("decision", result="skipped")
    hours = b.per_hour()
    assert sum(h["answered"] for h in hours) == 0
    assert sum(h["skipped"] for h in hours) == 1
    assert len(b.hours) == 1


def test_controls(memory):
    d = dash(memory)
    cl = d.client

    async def fn(c):
        out = {}
        out["screen"] = (await post(c, "/cinder/api/screen", {"on": True})).status
        out["pings"] = (await post(c, "/cinder/api/pings", {"on": False})).status
        out["unload"] = (await post(c, "/cinder/api/unload")).status
        out["say"] = await (await post(c, "/cinder/api/say", {"channel": "123456789012345678", "text": "hi all"})).json()
        out["say_bad"] = (await post(c, "/cinder/api/say", {"channel": "42", "text": "hi"})).status
        out["restart"] = (await post(c, "/cinder/api/restart")).status
        out["health"] = await (await c.get("/cinder/health", headers={"X-Cinder-Key": KEY})).json()
        return out

    out = go(d, fn)
    assert all(out[k] == 200 for k in ("screen", "pings", "unload", "restart"))
    assert memory.screen_on() is True
    assert memory.get_state("pings") == "off"
    assert cl.gpu.unloaded == 1
    assert cl.surface.sent == [(123456789012345678, "hi all")]
    assert out["say"] == {"ok": True, "id": "777"}
    assert memory.recent(123456789012345678)[-1]["is_bot"] == 1
    assert out["say_bad"] == 400
    assert out["health"]["restart_requested"]


def test_clear_notes_needs_confirm(memory):
    memory.add_fact("a")
    memory.add_fact("b")
    now = [1000.0]
    d = dash(memory, clock=lambda: now[0])

    async def fn(c):
        first = await (await post(c, "/cinder/api/notes/clear")).json()
        assert memory.count("facts") == 2
        wrong = (await post(c, "/cinder/api/notes/clear", {"confirm": "nope"})).status
        assert memory.count("facts") == 2
        again = await (await post(c, "/cinder/api/notes/clear")).json()
        now[0] += 120
        late = (await post(c, "/cinder/api/notes/clear", {"confirm": again["confirm"]})).status
        assert memory.count("facts") == 2
        fresh = await (await post(c, "/cinder/api/notes/clear")).json()
        ok = await (await post(c, "/cinder/api/notes/clear", {"confirm": fresh["confirm"]})).json()
        reuse = (await post(c, "/cinder/api/notes/clear", {"confirm": fresh["confirm"]})).status
        return first, wrong, late, ok, reuse

    first, wrong, late, ok, reuse = go(d, fn)
    assert first["facts"] == 2 and first["confirm"]
    assert wrong == 409 and late == 409 and reuse == 409
    assert ok == {"ok": True, "cleared": 2}
    assert memory.count("facts") == 0


def test_csrf_shape(memory):
    d = dash(memory)

    async def fn(c):
        plain = await c.post("/cinder/api/restart", data="{}", headers={"X-Cinder-Key": KEY, "Content-Type": "text/plain", "X-Cinder-Ask": "1"})
        no_ask = await c.post("/cinder/api/restart", json={}, headers={"X-Cinder-Key": KEY})
        cross = await post(c, "/cinder/api/restart", **{"Sec-Fetch-Site": "cross-site"})
        return plain.status, no_ask.status, cross.status

    assert go(d, fn) == (403, 403, 403)
    assert d.restart is None


def test_core_records_decisions(memory, surface):
    from agent import Agent
    from conftest import FakeLLM, call
    from decide import Decider
    from tools import Tools

    web.board.decisions.clear()
    tools = Tools(surface, memory, self_id=99)
    web.watch_tools(tools)
    agent = Agent(FakeLLM([call("reply_to", message_id=1, text="hey"), {"role": "assistant", "content": ""}]), tools, "p")
    core = Cinder(SimpleNamespace(allowed_guild_id=1, context_messages=15), memory, agent, Decider(FakeLLM([]), cooldown=30), surface)
    msg = Incoming(id=1, channel_id=10, guild_id=1, author_id=7, author_name="mia", text="cinder you there", mentioned=True)
    assert asyncio.run(core.on_message(msg)) == "answered"
    asyncio.run(core.on_message(Incoming(id=2, channel_id=10, guild_id=2, author_id=7, author_name="bo", text="x")))
    first, second = list(web.board.decisions)[-2:]
    assert first["author"] == "mia" and first["direct"] and first["result"] == "answered"
    assert first["rounds"] == 1 and first["tools"] == ["reply_to"]
    assert "cinder you there" not in str(first)
    assert second["result"] == "ignored"


def test_record_event_heard():
    web.board.heard.clear()
    web.record_event("heard", "stop", name="mia", ms=800)
    assert web.board.heard[-1]["text"] == "stop"


def test_config_web(tmp_path):
    env = tmp_path / "x.env"
    env.write_text("")
    c = load(env_path=env, environ={})
    assert (c.web_key, c.web_port, c.web_bind, c.base_path) == ("", 8088, "127.0.0.1", "/cinder")
    c = load(env_path=env, environ={"WEB_KEY": "s", "WEB_PORT": "9000", "WEB_BIND": "0.0.0.0", "BASE_PATH": ""})
    assert (c.web_key, c.web_port, c.web_bind, c.base_path) == ("s", 9000, "0.0.0.0", "")
