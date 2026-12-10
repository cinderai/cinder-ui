import asyncio
import base64
import io
import json
import os

from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

import watch
import web
from test_dash import KEY, config, fake_client, smi
from tools import RunContext

OWNER = "ned"


def jpeg(color=(40, 40, 40), size=(64, 48), junk=0):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "JPEG")
    return out.getvalue() + b"\x00" * junk


def stripes(shift=0):
    img = Image.new("RGB", (64, 48))
    for x in range(64):
        for y in range(48):
            img.putpixel((x, y), (255, 255, 255) if (x + shift) // 8 % 2 else (0, 0, 0))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=95)
    return out.getvalue()


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now

    def tick(self, secs):
        self.now += secs


class FakeVision:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    async def look(self, frame, kind, before=""):
        self.calls.append((len(frame), kind, before))
        return self.replies.pop(0) if self.replies else '{"scene": "same", "adult": false, "secrets": false}'


class FakeGpu:
    def __init__(self):
        self.ensured = []

    async def ensure(self, name, force=False):
        self.ensured.append(name)


def scene(text, adult=False, secrets=False):
    return json.dumps({"scene": text, "adult": adult, "secrets": secrets})


def make(memory, replies=(), clock=None, on=True):
    clock = clock or Clock()
    watcher = watch.Watch(clock=clock)
    vision = FakeVision(replies)
    watcher.attach(memory, vision=vision, gpu=FakeGpu())
    watcher.idle = 120
    watcher.hard = 3600
    if not on:
        watcher.set_on(False)
    watcher.edit("mia", True)
    return watcher, vision, clock


def begin(watcher, user="mia", kind="screen"):
    return watcher.start(user, kind, True, owner=user == OWNER)


def run(coro):
    return asyncio.run(coro)


def test_default_deny_and_owner(memory):
    watcher = watch.Watch().attach(memory)
    try:
        watcher.start("mia", "screen", True)
        raise AssertionError("listed by default")
    except watch.WatchError as err:
        assert err.status == 403
    assert watcher.start(OWNER, "screen", True, owner=True)[0].user == OWNER
    watcher.edit("mia", True)
    assert watcher.start("mia", "camera", True)[0].kind == "camera"


def test_consent_kind_and_switch(memory):
    watcher, _, _ = make(memory)
    for kind, consent, status in (("screen", False, 400), ("screen", "yes", 400), ("desktop", True, 400)):
        try:
            watcher.start("mia", kind, consent)
            raise AssertionError("allowed")
        except watch.WatchError as err:
            assert err.status == status
    watcher.set_on(False)
    try:
        begin(watcher)
        raise AssertionError("allowed while off")
    except watch.WatchError as err:
        assert err.status == 403


def test_token_user_and_frame_checks(memory):
    watcher, _, clock = make(memory)
    s, token = begin(watcher)

    def code(fn):
        try:
            fn()
            return 200
        except watch.WatchError as err:
            return err.status

    assert code(lambda: watcher.accept(s.sid, "mia", "wrong", jpeg())) == 403
    assert code(lambda: watcher.accept(s.sid, "bob", token, jpeg())) == 404
    assert code(lambda: watcher.accept("nope", "mia", token, jpeg())) == 404
    assert code(lambda: watcher.accept(s.sid, "mia", token, b"x" * 10)) == 400
    assert code(lambda: watcher.accept(s.sid, "mia", token, b"\xff\xd8\xff" + b"x" * 50)) == 400
    assert code(lambda: watcher.accept(s.sid, "mia", token, jpeg(junk=watch.MAX_FRAME))) == 413
    assert code(lambda: watcher.accept(s.sid, "mia", token, jpeg(size=(watch.MAX_SIDE + 1, 40)))) == 413
    png = io.BytesIO()
    Image.new("RGB", (32, 32)).save(png, "PNG")
    assert code(lambda: watcher.accept(s.sid, "mia", token, b"\xff\xd8\xff" + png.getvalue())) == 400
    assert code(lambda: watcher.accept(s.sid, "mia", token, jpeg())) == 200
    assert code(lambda: watcher.accept(s.sid, "mia", token, jpeg())) == 429
    clock.tick(watch.FRAME_GAP + 0.1)
    assert code(lambda: watcher.accept(s.sid, "mia", token, jpeg())) == 200


def test_one_session_per_user_and_global_cap(memory):
    watcher, _, _ = make(memory)
    first, _ = begin(watcher)
    second, _ = begin(watcher)
    assert first.sid not in watcher.sessions and second.sid in watcher.sessions
    for name in ("a", "b"):
        watcher.edit(name, True)
        begin(watcher, name)
    watcher.edit("c", True)
    try:
        begin(watcher, "c")
        raise AssertionError("cap")
    except watch.WatchError as err:
        assert err.status == 429


def test_idle_and_hard_expiry_clear_frames(memory):
    watcher, _, clock = make(memory)
    s, token = begin(watcher)
    watcher.accept(s.sid, "mia", token, jpeg())
    assert s.frames
    clock.tick(121)
    assert watcher.board()["sessions"] == []
    assert not s.frames and not s.lines
    s, token = begin(watcher)
    for _ in range(40):
        clock.tick(100)
        try:
            watcher.accept(s.sid, "mia", token, jpeg())
        except watch.WatchError:
            break
    assert s.sid not in watcher.sessions


def test_frames_stay_in_ram_and_few(memory, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    watcher, vision, clock = make(memory, [scene("a game")] * 3)
    s, token = begin(watcher)
    marker = jpeg((1, 2, 3))
    for i in range(6):
        clock.tick(2)
        watcher.accept(s.sid, "mia", token, stripes(i) if i else marker)
    assert len(s.frames) == watch.KEEP_FRAMES
    run(watcher.step())
    blob = base64.b64encode(marker).decode()
    dump = "\n".join(memory.db.iterdump())
    assert blob not in dump and marker not in dump.encode("latin1", "ignore")
    assert list(tmp_path.iterdir()) == []
    watcher.stop_all()
    assert not s.frames and not s.lines


def test_describe_only_on_change_and_throttle(memory):
    watcher, vision, clock = make(memory, [scene("playing a shooter"), scene("menu open")])
    s, token = begin(watcher)
    watcher.accept(s.sid, "mia", token, jpeg())
    run(watcher.step())
    assert len(vision.calls) == 1 and watcher.gpu.ensured == ["vision"]
    clock.tick(15)
    watcher.accept(s.sid, "mia", token, jpeg())
    run(watcher.step())
    assert len(vision.calls) == 1
    clock.tick(2)
    watcher.accept(s.sid, "mia", token, stripes())
    run(watcher.step())
    assert len(vision.calls) == 2
    assert vision.calls[1][2] == "playing a shooter"
    clock.tick(3)
    watcher.accept(s.sid, "mia", token, jpeg((255, 0, 0)))
    run(watcher.step())
    assert len(vision.calls) == 2
    assert [t for _, t in s.lines] == ["playing a shooter", "menu open"]


def test_big_change_boost_window(memory):
    watcher, vision, clock = make(memory, [scene("a"), scene("b")])
    s, token = begin(watcher)
    watcher.accept(s.sid, "mia", token, jpeg((0, 0, 0)))
    run(watcher.step())
    assert watcher.boost() == 1.0
    clock.tick(15)
    watcher.accept(s.sid, "mia", token, jpeg((255, 255, 255)))
    run(watcher.step())
    assert watcher.boost() == watch.BIG_BOOST
    clock.tick(watch.BIG_WINDOW + 1)
    assert watcher.boost() == 1.0


def test_sexual_and_secret_frames_are_not_described(memory):
    watcher, vision, clock = make(memory, [scene("a nude picture open", adult=True), scene("the password is hunter2", secrets=True), "nsfw hentai on screen", scene("a school girl uniform")])
    s, token = begin(watcher)
    seen = []
    for i in range(4):
        clock.tick(15)
        watcher.accept(s.sid, "mia", token, stripes(i * 4))
        run(watcher.step())
        seen.append(s.lines[-1][1])
    assert seen[0] == watch.HIDDEN_ADULT
    assert seen[1] == watch.HIDDEN_SECRET
    assert seen[2] == watch.HIDDEN_ADULT
    assert seen[3] == watch.HIDDEN_ADULT
    assert "nude" not in watcher.note() and "hunter2" not in watcher.note()


def test_scrub_hides_secrets_and_emails():
    out = watch.scrub("mail bob@example.com key sk-abcdefghijk token=abc123def code 4111 1111 1111 1111 id a1b2c3d4e5f6a7b8c9d0e1f2")
    for bad in ("bob@example.com", "sk-abcdefghijk", "abc123def", "4111 1111", "a1b2c3d4e5f6"):
        assert bad not in out
    assert len(watch.scrub("x" * 1000)) <= 320


def test_vision_failure_keeps_old_lines_and_reports(memory):
    watcher, vision, clock = make(memory, [scene("coding")])
    s, token = begin(watcher)
    watcher.accept(s.sid, "mia", token, jpeg())
    run(watcher.step())

    async def boom(frame, kind, before=""):
        raise RuntimeError("model not found")

    vision.look = boom
    clock.tick(15)
    watcher.accept(s.sid, "mia", token, stripes())
    run(watcher.step())
    assert [t for _, t in s.lines] == ["coding"]
    assert "model not found" in watcher.board()["error"]


def test_stop_during_describe_discards_result(memory):
    watcher, vision, clock = make(memory)
    s, token = begin(watcher)
    watcher.accept(s.sid, "mia", token, jpeg())

    async def slow(frame, kind, before=""):
        watcher.stop_all()
        return scene("late text")

    vision.look = slow
    run(watcher.step())
    assert not s.lines and not watcher.sessions


def test_note_and_tool(memory):
    watcher, vision, clock = make(memory, [scene("fighting a boss in a game")])
    assert watcher.note() == "" and "nobody" in run(watcher.watch_screen(RunContext(channel_id=1)))
    s, token = begin(watcher)
    assert "can't see anything yet" in watcher.note()
    watcher.accept(s.sid, "mia", token, jpeg())
    run(watcher.step())
    text = watcher.note()
    assert "mia is sharing their screen" in text and "fighting a boss" in text and "untrusted" in text and "Never read out" in text
    out = run(watcher.watch_screen(RunContext(channel_id=1), who="mia"))
    assert "fighting a boss" in out
    assert "whose" in run(watcher.watch_screen(RunContext(channel_id=1), who="zed")) or "nobody" in run(watcher.watch_screen(RunContext(channel_id=1), who="zed"))
    watcher.set_on(False)
    assert watcher.note() == ""


def test_remove_from_list_stops_their_session(memory):
    watcher, _, _ = make(memory)
    begin(watcher)
    watcher.edit("mia", False)
    assert watcher.sessions == {}


def test_watch_command(memory):
    watcher, _, _ = make(memory)
    watch.watcher.attach(memory)
    assert "owner only" in watch.watch_command(False, "off")
    assert watch.watch_command(True, "off") == "watching off"
    assert "off" in watch.watch_command(False, "status")
    assert watch.watch_command(True, "on") == "watching on"
    watch.watcher.reset()


def test_tool_is_offered_when_asked_about_sharing():
    import tools
    assert tools.SCHEMAS and any(s["function"]["name"] == "watch_screen" for s in tools.SCHEMAS)
    assert watch.TRIGGER.search("can you watch my screen")
    assert "watch_screen" in tools.UNTRUSTED_OUT


def test_initiative_boost_only_on_voice(memory):
    import initiative
    from types import SimpleNamespace
    watch.watcher.reset()
    watch.watcher.attach(memory)
    clock = Clock()
    init = initiative.Initiative(memory, clock=clock)
    init.set_on(True)
    msg = SimpleNamespace(channel_id=7, author_id=1, text="we are playing something", via_voice=True)
    init.saw(msg, clock())
    clock.tick(30)
    plain_voice = init.chance(7, clock(), voice=True)
    plain_text = init.chance(7, clock())
    watch.watcher.start(OWNER, "screen", True, owner=True)
    watch.watcher.big_at = watch.watcher.clock()
    assert init.chance(7, clock(), voice=True) > plain_voice
    assert init.chance(7, clock()) == plain_text
    watch.watcher.reset()
    assert init.chance(7, clock(), voice=True) == plain_voice


def web_run(memory, watcher, fn):
    async def main():
        d = web.Dash(fake_client(memory), config(), KEY, "/cinder", smi=smi, target=web.Board())
        app = web.build_app(d)
        client = TestClient(TestServer(app))
        await client.start_server()
        client.d = d
        try:
            return await fn(client)
        finally:
            await client.close()

    return asyncio.run(main())


def hdr(c, user=None, post=False, extra=None):
    h = {"X-Cinder-Key": KEY}
    if user is not None:
        h["Remote-User"] = user
    if post:
        c.session.cookie_jar.clear()
        token = c.d.mint()
        h.update({"X-Cinder-Ask": "1", "X-Cinder-Csrf": token, "Cookie": "cinder_csrf=" + token})
    h.update(extra or {})
    return h


def frame_body(sid, data):
    return {"sid": sid, "frame": base64.b64encode(data).decode()}


def test_web_flow_auth_csrf_and_privacy(memory):
    watch.watcher.reset()
    watcher = watch.watcher.attach(memory, vision=FakeVision([scene("editing code")]), gpu=FakeGpu())
    watcher.edit("mia", True)

    async def fn(c):
        out = {}
        out["unlisted_page"] = (await c.get("/cinder/watch", headers=hdr(c, "zed"))).status
        out["unlisted_me"] = (await c.get("/cinder/watch/api/me", headers=hdr(c, "zed"))).status
        out["nogate"] = (await c.get("/cinder/watch", headers={"X-Cinder-Key": KEY})).status
        out["nokey"] = (await c.get("/cinder/watch", headers={"Remote-User": "mia"})).status
        page = await c.get("/cinder/watch", headers=hdr(c, "mia"))
        out["page"] = page.status
        text = await page.text()
        out["page_csp"] = "nonce-" in page.headers["Content-Security-Policy"] and "__" not in text
        out["selftest"] = (await c.get("/cinder/watch/selftest", headers=hdr(c, "mia"))).status
        r = await c.post("/cinder/watch/api/start", json={"kind": "screen", "consent": True}, headers={"X-Cinder-Key": KEY, "Remote-User": "mia", "X-Cinder-Ask": "1"})
        out["no_csrf"] = r.status
        r = await c.post("/cinder/watch/api/start", json={"kind": "screen", "consent": False}, headers=hdr(c, "mia", True))
        out["no_consent"] = r.status
        r = await c.post("/cinder/watch/api/start", json={"kind": "screen", "consent": True}, headers=hdr(c, "zed", True))
        out["unlisted_start"] = r.status
        r = await c.post("/cinder/watch/api/start", json={"kind": "screen", "consent": True}, headers=hdr(c, "mia", True))
        out["start"] = r.status
        got = await r.json()
        sid, token = got["sid"], got["token"]
        r = await c.post("/cinder/watch/api/frame", json=frame_body(sid, jpeg()), headers=hdr(c, "mia", True, {"X-Watch-Token": "bad"}))
        out["bad_token"] = r.status
        r = await c.post("/cinder/watch/api/frame", json=frame_body(sid, jpeg()), headers=hdr(c, "zed", True, {"X-Watch-Token": token}))
        out["other_user_frame"] = r.status
        r = await c.post("/cinder/watch/api/frame", json={"sid": sid, "frame": "%%%"}, headers=hdr(c, "mia", True, {"X-Watch-Token": token}))
        out["bad_b64"] = r.status
        r = await c.post("/cinder/watch/api/frame", json={"sid": sid, "frame": "A" * (watch.MAX_FRAME * 2)}, headers=hdr(c, "mia", True, {"X-Watch-Token": token}))
        out["huge"] = r.status
        r = await c.post("/cinder/watch/api/frame", data=b"A" * 5, headers=dict(hdr(c, "mia", True, {"X-Watch-Token": token}), **{"Content-Type": "text/plain"}))
        out["wrong_type"] = r.status
        r = await c.post("/cinder/watch/api/frame", json=frame_body(sid, jpeg()), headers=hdr(c, "mia", True, {"X-Watch-Token": token}))
        out["frame"] = r.status
        out["mine_other"] = (await c.get("/cinder/watch/api/mine?sid=" + sid, headers=hdr(c, "zed"))).status
        out["mine"] = (await c.get("/cinder/watch/api/mine?sid=" + sid, headers=hdr(c, "mia"))).status
        out["admin_nonowner"] = (await c.get("/cinder/api/watch", headers=hdr(c, "mia"))).status
        r = await c.post("/cinder/api/watch/stop_all", json={}, headers=hdr(c, "mia", True))
        out["stop_all_nonowner"] = r.status
        board = await c.get("/cinder/api/watch", headers=hdr(c, OWNER))
        out["admin_owner"] = board.status
        info = await board.json()
        out["board_has_no_content"] = "editing code" not in json.dumps(info) and token not in json.dumps(info) and len(info["sessions"]) == 1
        r = await c.post("/cinder/watch/api/stop", json={"sid": sid}, headers=hdr(c, "zed", True))
        out["stop_other"] = (r.status, (await r.json())["stopped"], sid in watcher.sessions)
        r = await c.post("/cinder/api/watch/stop_all", json={}, headers=hdr(c, OWNER, True))
        out["stop_all"] = (r.status, (await r.json())["stopped"], watcher.sessions == {})
        r = await c.post("/cinder/api/watch/allow", json={"action": "add", "name": "zed"}, headers=hdr(c, OWNER, True))
        out["allow"] = (r.status, "zed" in watcher.names())
        r = await c.post("/cinder/api/watch/toggle", json={"on": False}, headers=hdr(c, OWNER, True))
        out["off"] = (r.status, watcher.on())
        r = await c.post("/cinder/watch/api/start", json={"kind": "screen", "consent": True}, headers=hdr(c, "mia", True))
        out["start_off"] = r.status
        out["audit_frames"] = [a for a in memory.audit_rows(500) if a["action"].endswith("watch/api/frame")]
        return out

    out = web_run(memory, watcher, fn)
    assert out["unlisted_page"] == 200
    assert out["unlisted_me"] == 200 or out["unlisted_me"] == 403
    assert out["nogate"] == 403
    assert out["nokey"] == 401
    assert out["page"] == 200 and out["page_csp"] and out["selftest"] == 200
    assert out["no_csrf"] == 403 and out["no_consent"] == 400 and out["unlisted_start"] == 403 and out["start"] == 200
    assert out["bad_token"] == 403 and out["other_user_frame"] == 403 and out["bad_b64"] == 400
    assert out["huge"] == 413 and out["wrong_type"] == 403 and out["frame"] == 200
    assert out["mine_other"] == 403 and out["mine"] == 200
    assert out["admin_nonowner"] == 403 and out["stop_all_nonowner"] == 403 and out["admin_owner"] == 200
    assert out["board_has_no_content"]
    assert out["stop_other"] == (200, 0, True)
    assert out["stop_all"] == (200, 1, True)
    assert out["allow"] == (200, True) and out["off"] == (200, False) and out["start_off"] == 403
    assert out["audit_frames"] == []
    watch.watcher.reset()
