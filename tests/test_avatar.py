import asyncio
import io
import json
import math
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image, ImageDraw

import avatar
import vibe
import web
import web_avatar
from test_dash import KEY, csrf_for, dash
from test_voice import LOUD, FakeLink, make
from conftest import Clock

HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "fixtures" / "avatar"
W, H = 360, 480


def box(folder, name, size, color):
    Image.new("RGBA", tuple(size), color).save(folder / name)


def build_atlas(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    base = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(base)
    d.polygon([(250, 330), (330, 250), (345, 160), (320, 150), (300, 240), (240, 310)], fill=(30, 30, 36, 255))
    d.rectangle((110, 300, 250, 470), fill=(60, 60, 80, 255))
    d.ellipse((90, 90, 270, 290), fill=(250, 225, 210, 255))
    d.polygon([(100, 130), (110, 40), (160, 100)], fill=(30, 30, 36, 255))
    d.polygon([(200, 100), (250, 40), (260, 130)], fill=(30, 30, 36, 255))
    d.chord((85, 80, 275, 200), 180, 360, fill=(170, 170, 180, 255))
    base.save(folder / "base.png")
    mouth = [155, 230, 50, 28]
    left, right = [120, 170, 44, 26], [196, 170, 44, 26]
    colors = {"closed": (200, 90, 90, 255), "a": (120, 20, 30, 255), "i": (170, 60, 60, 255), "o": (140, 30, 40, 255),
              "e": (160, 50, 50, 255), "smile": (220, 110, 110, 255), "sad": (150, 80, 90, 255), "laugh": (110, 10, 20, 255)}
    for k, c in colors.items():
        box(folder, "mouth_%s.png" % k, mouth[2:], c)
    eye = {"open": (40, 60, 160, 255), "half": (60, 80, 150, 255), "closed": (90, 70, 70, 255), "wide": (30, 50, 200, 255),
           "happy": (100, 80, 60, 255), "sad": (70, 70, 130, 255)}
    for k, c in eye.items():
        box(folder, "eye_%s_l.png" % k, left[2:], c)
        box(folder, "eye_%s_r.png" % k, right[2:], c)
    box(folder, "blush.png", [140, 24], (255, 120, 150, 140))
    atlas = {
        "version": 1, "size": [W, H], "base": "base.png", "anchor": [180, 290],
        "mouth": {"rect": mouth, "feather": 4, "visemes": {k: "mouth_%s.png" % k for k in colors}},
        "eyes": {"rects": {"left": left, "right": right}, "feather": 3, "split": True,
                 "states": {k: {"left": "eye_%s_l.png" % k, "right": "eye_%s_r.png" % k} for k in eye}},
        "blush": {"rect": [110, 200, 140, 24], "file": "blush.png"},
        "ears": {"left": {"poly": [[100, 130], [110, 40], [160, 100]], "pivot": [130, 115]},
                 "right": {"poly": [[200, 100], [250, 40], [260, 130]], "pivot": [230, 115]}},
        "tail": {"poly": [[250, 330], [330, 250], [345, 160], [320, 150], [300, 240], [240, 310]], "pivot": [245, 320], "segments": 4},
        "hair": {"poly": [[85, 140], [275, 140], [275, 80], [85, 80]], "pivot": [180, 90]},
    }
    eyes_mask = Image.new("L", tuple(left[2:]), 255)
    ImageDraw.Draw(eyes_mask).rectangle((0, 0, 43, 6), fill=0)
    eyes_mask.save(folder / "eyes_mask.png")
    mouth_mask = Image.new("L", tuple(mouth[2:]), 0)
    ImageDraw.Draw(mouth_mask).ellipse((2, 2, 47, 25), fill=255)
    mouth_mask.save(folder / "mouth_mask.png")
    atlas["eyes"]["mask"] = "eyes_mask.png"
    atlas["mouth"]["mask"] = "mouth_mask.png"
    (folder / "atlas.json").write_text(json.dumps(atlas, indent=1))
    return atlas


def tone(seconds, rate=48000, amp=12000, freq=440, channels=2):
    n = int(seconds * rate)
    frames = b"".join(struct.pack("<h", int(amp * math.sin(2 * math.pi * freq * i / rate))) * channels for i in range(n))
    return frames


def wav(*parts, rate=48000, channels=2):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(parts))
    return out.getvalue()


def silence(seconds, rate=48000, channels=2):
    return bytes(int(seconds * rate) * 2 * channels)


@pytest.fixture
def bus(monkeypatch):
    h = avatar.Bus()
    monkeypatch.setattr(avatar, "bus", h)
    return h


def test_envelope_follows_the_audio():
    env = avatar.envelope(wav(silence(0.5), tone(1.0), silence(0.5)))
    assert 98 <= len(env) <= 102
    assert all(0 <= x <= 1 for x in env)
    assert max(env[:24]) == 0
    assert min(env[30:70]) > 0.9
    assert max(env[-10:]) < 0.05


def test_envelope_smooths_and_handles_junk():
    env = avatar.envelope(wav(tone(0.2)))
    assert env[0] < env[3]
    assert avatar.envelope(b"not a wav") == []
    assert avatar.envelope(wav(silence(0.2))) == [0.0] * 10
    assert len(avatar.envelope(wav(tone(0.5, rate=16000, channels=1), rate=16000, channels=1))) == 25


def test_guess_is_bounded():
    env = avatar.guess(40)
    assert len(env) == 136 and all(0 <= x <= 1 for x in env)
    assert len(avatar.guess(0)) == 25
    assert len(avatar.guess(10 ** 6)) == avatar.MAX_ENV


def test_emotion_from_tags_then_mood():
    assert avatar.feel("haha [laugh] ok") == ("laugh", "laugh")
    assert avatar.feel("[giggle] hi") == ("happy", "giggle")
    assert avatar.feel("[sigh] fine") == ("sad", "sigh")
    assert avatar.feel("[gasp] no way") == ("surprised", "gasp")
    assert avatar.feel("[hmm] maybe") == ("smug", "hmm")
    assert avatar.feel("[aww] cute") == ("happy", "aww")
    assert avatar.feel("plain", "sleepy") == ("sleepy", None)
    assert avatar.feel("plain", "curious") == ("neutral", None)
    assert avatar.feel("plain") == ("neutral", None)
    assert avatar.plain_len("[laugh] hi  there") == 8


def test_clean_whitelists_everything():
    assert avatar.clean({"type": "speak", "emotion": "evil", "env": [2, -1, 0.5]})["emotion"] == "neutral"
    assert avatar.clean({"type": "speak", "env": [2, -1, 0.5]})["env"] == [1.0, 0.0, 0.5]
    assert avatar.clean({"type": "speak", "env": [0.1] * 99999})["env"].__len__() == avatar.MAX_ENV
    assert avatar.clean({"type": "mood", "mood": "evil"}) is None
    assert avatar.clean({"type": "nope"}) is None
    assert avatar.clean("x") is None
    assert avatar.clean({"type": "listening", "who": "<b>mia\n" + "x" * 99})["who"] == "bmia" + "x" * 28
    assert len(avatar.clean({"type": "react", "emoji": "🔥" * 40})["emoji"]) == 16
    assert avatar.clean({"type": "react", "emoji": ""}) is None
    assert avatar.clean({"type": "emotion", "emotion": "happy", "ms": 10 ** 9})["ms"] == 15000
    assert set(avatar.clean({"type": "speak", "text_len": 3, "secret": "x"})) == {"t", "type", "text_len", "env", "emotion", "start_ms"}


def test_sse_format():
    raw = avatar.sse({"type": "idle", "t": 5})
    assert raw.startswith(b"data: ") and raw.endswith(b"\n\n") and b"\n" not in raw[:-2]
    assert json.loads(raw[6:]) == {"type": "idle", "t": 5}


def test_bus_is_a_noop_without_viewers(bus):
    assert bus.publish({"type": "mood", "mood": "smug"}) is False
    assert bus.mood == "smug"
    assert avatar.speaking(b"junk", "hi") is None
    assert bus.last is None


def test_bus_replays_and_drops_slow_clients():
    async def body():
        h = avatar.Bus(size=3)
        h.publish({"type": "mood", "mood": "hyper"})
        h.publish({"type": "thinking"})
        a = h.subscribe()
        assert [a.q.get_nowait()["type"] for _ in range(2)] == ["mood", "thinking"]
        b = h.subscribe()
        assert b.q.qsize() == 2
        for _ in range(3):
            h.publish({"type": "idle"})
        assert b not in h.subs and b.dead
        assert b.q.get_nowait() is None
        assert a in h.subs and a.q.qsize() == 3
        h.close()
        assert not h.subs
        while a.q.qsize() > 1:
            a.q.get_nowait()
        assert a.q.get_nowait() is None
    asyncio.run(body())


def test_replay_skips_finished_speech():
    async def body():
        clock = Clock()
        h = avatar.Bus(clock=clock)
        h.publish({"type": "speak", "env": [0.5] * 50, "start_ms": 1000 * 1000, "t": 1000 * 1000})
        clock.now = 1000.5
        again = h.replay()
        assert [e["type"] for e in again] == ["speak"]
        assert again[0]["t"] == 1000500 > again[0]["start_ms"]
        assert h.last["t"] == 1000000
        clock.now = 1002
        assert h.replay() == []
    asyncio.run(body())


def test_hooks_skip_listening_without_viewers(bus):
    assert avatar.listening("mia") is False
    avatar.mood("soft")
    assert bus.mood == "soft"
    assert avatar.mood("soft") is False


def test_atlas_check_passes_and_catches_problems(tmp_path):
    build_atlas(tmp_path)
    assert avatar.check(tmp_path) == []
    assert avatar.main(["avatar.py", "check", str(tmp_path)]) == 0
    atlas = json.loads((tmp_path / "atlas.json").read_text())
    del atlas["mouth"]["visemes"]["laugh"]
    atlas["eyes"]["states"]["wide"] = {"left": "eye_wide_l.png", "right": "../x.png"}
    atlas["tail"]["segments"] = 0
    (tmp_path / "atlas.json").write_text(json.dumps(atlas))
    box(tmp_path, "mouth_a.png", [10, 10], (1, 2, 3, 255))
    Image.new("RGB", (50, 28)).save(tmp_path / "mouth_o.png")
    (tmp_path / "mouth_e.png").unlink()
    bad = "\n".join(avatar.check(tmp_path))
    for part in ("mouth.visemes.laugh missing", "mouth_a.png is 10x10", "mouth_o.png has no alpha", "mouth_e.png missing",
                 "bad file name '../x.png'", "tail.segments"):
        assert part in bad
    assert avatar.main(["avatar.py", "check", str(tmp_path)]) == 1
    assert avatar.check(tmp_path / "nothing")[0].startswith("atlas.json")
    assert avatar.main(["avatar.py"]) == 2


def test_atlas_check_eye_layouts(tmp_path):
    atlas = build_atlas(tmp_path)
    atlas["eyes"]["split"] = False
    atlas["eyes"]["states"] = {k: "eyes_%s.png" % k for k in avatar.EYES}
    for k in avatar.EYES:
        box(tmp_path, "eyes_%s.png" % k, [120, 26], (9, 9, 9, 255))
    del atlas["blush"], atlas["ears"], atlas["tail"], atlas["hair"], atlas["eyes"]["mask"]
    (tmp_path / "atlas.json").write_text(json.dumps(atlas))
    assert avatar.check(tmp_path) == []
    Image.new("L", (120, 26), 255).save(tmp_path / "eyes_mask.png")
    atlas["eyes"]["mask"] = "eyes_mask.png"
    (tmp_path / "atlas.json").write_text(json.dumps(atlas))
    assert avatar.check(tmp_path) == []
    assert "eyes_mask.png" in avatar.files(atlas)
    Image.new("L", (100, 26), 255).save(tmp_path / "eyes_mask.png")
    assert any(p.startswith("eyes.mask") for p in avatar.check(tmp_path))
    Image.new("L", (120, 26), 255).save(tmp_path / "eyes_mask.png")
    atlas["eyes"]["split"] = True
    (tmp_path / "atlas.json").write_text(json.dumps(atlas))
    assert any("44x26" in p for p in avatar.check(tmp_path))


def test_files_whitelist_only_named_pngs():
    atlas = {"base": "base.png", "mouth": {"visemes": {"a": "a.png", "b": "../c.png"}},
             "eyes": {"states": {"open": {"left": "l.png", "right": "r.png"}}}, "blush": {"file": "b.txt"}}
    assert avatar.files(atlas) == {"base.png", "a.png", "l.png", "r.png"}


def test_cli_runs(tmp_path):
    build_atlas(tmp_path)
    out = subprocess.run([sys.executable, "-I", str(HERE.parent / "avatar.py"), "check", str(tmp_path)],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0 and out.stdout.strip().endswith("ok")


def test_fixture_folder_is_valid():
    if not FIXTURE.exists():
        build_atlas(FIXTURE)
    assert avatar.check(FIXTURE) == []


def serve(memory, tmp_path, monkeypatch, fn, token=None):
    build_atlas(tmp_path)
    (tmp_path / "secret.png").write_bytes((tmp_path / "base.png").read_bytes())
    monkeypatch.setenv("AVATAR_DIR", str(tmp_path))
    if token:
        monkeypatch.setenv("WEB_AVATAR_TOKEN", token)
    else:
        monkeypatch.delenv("WEB_AVATAR_TOKEN", raising=False)
    d = dash(memory)

    async def main():
        app = web.build_app(d)
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            return await fn(client, d)
        finally:
            await client.close()

    return asyncio.run(main())


def ask(d):
    return dict({"X-Cinder-Key": KEY, "X-Cinder-Ask": "1"}, **csrf_for(d))


async def get_token(c):
    info = await (await c.get("/cinder/api/avatar", headers={"X-Cinder-Key": KEY})).json()
    return info, info["url"].split("token=")[1].split("&")[0]


def test_token_only_opens_the_three_routes(memory, tmp_path, monkeypatch, bus):
    async def fn(c, d):
        out = {}
        info, tok = await get_token(c)
        out["info"] = info
        out["tok"] = tok
        q = "?token=" + tok
        for p in ("/cinder/avatar", "/cinder/avatar/assets/atlas.json", "/cinder/avatar/assets/base.png", "/avatar/assets/mouth_a.png"):
            r = await c.get(p + q)
            out[p] = (r.status, r.headers.get("Content-Type"), r.headers.get("X-Content-Type-Options"))
        page = await c.get("/cinder/avatar" + q)
        out["csp"] = page.headers["Content-Security-Policy"]
        out["xfo"] = page.headers["X-Frame-Options"]
        out["body"] = await page.text()
        for p in ("/cinder/api/status", "/cinder/", "/cinder/api/avatar", "/cinder/api/logs", "/cinder/api/memory"):
            out["other " + p] = (await c.get(p + q)).status
        out["post"] = (await c.post("/cinder/api/avatar/test" + q, json={"kind": "idle"}, headers={"X-Cinder-Ask": "1"})).status
        out["post_token"] = (await c.post("/cinder/api/avatar/token" + q, json={}, headers={"X-Cinder-Ask": "1"})).status
        for p in ("/cinder/avatar", "/cinder/avatar/events", "/cinder/avatar/assets/atlas.json"):
            out["bad " + p] = (await c.get(p + "?token=" + "x" * len(tok))).status
            out["empty " + p] = (await c.get(p + "?token=")).status
            out["none " + p] = (await c.get(p)).status
            out["unicode " + p] = (await c.get(p + "?token=%C3%A9")).status
        out["gate user"] = (await c.get("/cinder/avatar" + q, headers={"Remote-User": "mia"})).status
        out["key page"] = (await c.get("/cinder/avatar", headers={"X-Cinder-Key": KEY})).status
        out["key bad token"] = (await c.get("/cinder/avatar?token=nope", headers={"X-Cinder-Key": KEY})).status
        return out

    out = serve(memory, tmp_path, monkeypatch, fn)
    tok = out["tok"]
    assert len(tok) >= 60 and memory.get_state("avatar_token") == tok
    assert out["info"]["url"].startswith("http://198.51.100.140:")
    assert out["info"]["problems"] == [] and out["info"]["fixed"] is False
    assert out["/cinder/avatar"][0] == 200 and out["/cinder/avatar"][1].startswith("text/html")
    assert out["/cinder/avatar/assets/atlas.json"] == (200, "application/json", "nosniff")
    assert out["/cinder/avatar/assets/base.png"] == (200, "image/png", "nosniff")
    assert out["/avatar/assets/mouth_a.png"][0] == 200
    assert "frame-ancestors 'self'" in out["csp"] and "script-src 'nonce-" in out["csp"] and out["xfo"] == "SAMEORIGIN"
    assert "__" not in out["body"] and "AvatarCore" in out["body"] and "<script nonce=" in out["body"]
    for k, v in out.items():
        if k.startswith(("other ", "bad ", "empty ", "none ", "unicode ")):
            assert v == 401, k
    assert out["post"] == 401 and out["post_token"] == 401
    assert out["gate user"] == 403
    assert out["key page"] == 200 and out["key bad token"] == 401


def test_assets_whitelist_and_traversal(memory, tmp_path, monkeypatch, bus):
    async def fn(c, d):
        h = {"X-Cinder-Key": KEY}
        names = ("secret.png", "..%2fcinder.env", "%2e%2e%2fatlas.json", ".hidden.png", "base.png%00", "atlas.json.bak", "BASE.PNG")
        out = {n: (await c.get("/cinder/avatar/assets/" + n, headers=h)).status for n in names}
        out["deep"] = (await c.get("/cinder/avatar/assets/../../api/status", headers=h)).status
        out["ok"] = (await c.get("/cinder/avatar/assets/blush.png", headers=h)).status
        return out

    out = serve(memory, tmp_path, monkeypatch, fn)
    assert out.pop("ok") == 200
    assert out.pop("deep") in (200, 404)
    assert all(v == 404 for v in out.values()), out


def test_traversal_does_not_leak_via_token(memory, tmp_path, monkeypatch, bus):
    async def fn(c, d):
        _, tok = await get_token(c)
        r = await c.get("/cinder/avatar/assets/../../api/status?token=" + tok)
        return r.status, await r.text()

    status, text = serve(memory, tmp_path, monkeypatch, fn)
    assert status in (401, 404) and "uptime" not in text


def test_new_token_kills_the_old_one(memory, tmp_path, monkeypatch, bus):
    async def fn(c, d):
        _, old = await get_token(c)
        r = await c.post("/cinder/api/avatar/token", json={}, headers=ask(d))
        new = (await r.json())["url"].split("token=")[1].split("&")[0]
        return old, new, (await c.get("/cinder/avatar?token=" + old)).status, (await c.get("/cinder/avatar?token=" + new)).status

    old, new, a, b = serve(memory, tmp_path, monkeypatch, fn)
    assert old != new and a == 401 and b == 200


def test_fixed_token_from_env(memory, tmp_path, monkeypatch, bus):
    fixed = "f" * 64

    async def fn(c, d):
        r = await c.post("/cinder/api/avatar/token", json={}, headers=ask(d))
        return r.status, (await c.get("/cinder/avatar?token=" + fixed)).status, (await get_token(c))[1]

    status, ok, shown = serve(memory, tmp_path, monkeypatch, fn, token=fixed)
    assert status == 400 and ok == 200 and shown == fixed
    assert memory.get_state("avatar_token") is None


async def read_events(resp, n):
    got = []
    buf = b""
    while len(got) < n:
        line = await asyncio.wait_for(resp.content.readline(), 5)
        if not line:
            break
        buf += line
        if line == b"\n":
            for row in buf.decode().splitlines():
                if row.startswith("data: "):
                    got.append(json.loads(row[6:]))
            buf = b""
    return got


def test_sse_stream_replays_and_gets_test_events(memory, tmp_path, monkeypatch, bus):
    bus.publish({"type": "mood", "mood": "smug"})

    async def fn(c, d):
        _, tok = await get_token(c)
        resp = await c.get("/cinder/avatar/events?token=" + tok)
        assert resp.headers["Content-Type"].startswith("text/event-stream")
        first = await read_events(resp, 1)
        r = await c.post("/cinder/api/avatar/test", json={"kind": "speak", "text": "[laugh] hey chat"}, headers=ask(d))
        sent = await r.json()
        bad = (await c.post("/cinder/api/avatar/test", json={"kind": "mood", "mood": "evil"}, headers=ask(d))).status
        await c.post("/cinder/api/avatar/test", json={"kind": "react", "emoji": "🔥"}, headers=ask(d))
        more = await read_events(resp, 2)
        bus.close()
        tail = await asyncio.wait_for(resp.content.read(), 5)
        return first, sent, bad, more, tail

    first, sent, bad, more, tail = serve(memory, tmp_path, monkeypatch, fn)
    assert first == [{"t": first[0]["t"], "type": "mood", "mood": "smug"}]
    assert sent == {"sent": True, "viewers": 1}
    assert bad == 400
    assert more[0]["type"] == "speak" and more[0]["emotion"] == "laugh" and more[0]["tag"] == "laugh" and more[0]["text_len"] == 8
    assert more[0]["env"] and more[0]["start_ms"] >= more[0]["t"]
    assert more[1] == {"t": more[1]["t"], "type": "react", "emoji": "🔥"}
    assert tail == b""
    assert not bus.subs


def test_voice_publishes_speech_right_before_playback(bus):
    async def body():
        sub = bus.subscribe()
        vm, link, clock = make()
        vm.hold = 0
        vm.tts.speak = fake_tts
        await vm.join_vc(5)
        seen = []
        inner = link.play

        async def play(path):
            seen.append([e for e in drain(sub)])
            link.release.set()
            await inner(path)

        link.play = play
        await vm.speak("haha that is so funny [laugh] okay. second bit here!")
        after = drain(sub)
        await vm.leave_vc()
        return seen, after

    seen, after = asyncio.run(body())
    first = seen[0]
    assert [e["type"] for e in first] == ["speak"]
    assert first[0]["emotion"] == "laugh" and first[0]["tag"] == "laugh"
    assert len(first[0]["env"]) > 20 and max(first[0]["env"]) > 0.9
    assert abs(first[0]["start_ms"] - avatar.now_ms()) < 5000
    assert all(e["type"] == "speak" for e in seen[1])
    assert [e["type"] for e in after] == ["idle"]


async def fake_tts(text):
    return wav(tone(0.4), silence(0.1))


def drain(sub):
    out = []
    while not sub.q.empty():
        out.append(sub.q.get_nowait())
    return out


def test_barge_in_publishes_idle(bus):
    async def body():
        sub = bus.subscribe()
        vm, link, clock = make()
        vm.hold = 0
        vm.tts.speak = fake_tts
        await vm.join_vc(5)
        task = asyncio.create_task(vm.speak("one thing. and another thing after that one."))
        for _ in range(50):
            await asyncio.sleep(0.01)
            if link.played:
                break
        vm.shut_up()
        await asyncio.wait_for(task, 5)
        out = [e["type"] for e in drain(sub)]
        await vm.leave_vc()
        return out, len(link.played)

    types, played = asyncio.run(body())
    assert played == 1
    assert types == ["speak", "idle"]


def test_voice_listening_on_new_speaker(bus):
    async def body():
        sub = bus.subscribe()
        vm, link, clock = make()
        await vm.join_vc(5)
        vm.on_pcm(7, "mia", LOUD)
        vm.on_pcm(7, "mia", LOUD)
        out = drain(sub)
        await vm.leave_vc()
        return out

    out = asyncio.run(body())
    assert [(e["type"], e["who"]) for e in out] == [("listening", "mia")]


def test_mood_hook_publishes_changes(bus, memory):
    import random
    vibe.current_mood(memory, 1000.0, random.Random(3))
    name = memory.get_state("mood")
    assert bus.mood == name
    vibe.current_mood(memory, 1001.0, random.Random(3))
    assert bus.mood == name


def test_core_thinks_before_the_llm(bus, memory, surface):
    from test_core import build, msg
    from conftest import call, say
    seen = []

    async def body():
        sub = bus.subscribe()
        core, _ = build(memory, surface, [call("send_message", text="sup"), say("")])
        inner = core.agent.run

        async def run(*a, **kw):
            seen.extend(e["type"] for e in drain(sub))
            return await inner(*a, **kw)

        core.agent.run = run
        out = await core.on_message(msg("hey cinder", mentioned=True))
        drained.extend(drain(sub))
        return out

    drained = []
    assert asyncio.run(body()) == "answered"
    assert seen[-1:] == ["thinking"] and set(seen) <= {"mood", "thinking"}
    assert [e["type"] for e in drained] == ["idle"]


def test_react_tool_sends_emote(bus, tools, ctx):
    async def body():
        sub = bus.subscribe()
        await tools.dispatch("react", {"message_id": 500, "emoji": "🔥"}, ctx)
        return drain(sub)

    out = asyncio.run(body())
    assert [(e["type"], e["emoji"]) for e in out] == [("react", "🔥")]


def test_hooks_never_raise(bus, monkeypatch):
    async def body():
        bus.subscribe()
        monkeypatch.setattr(avatar, "envelope", lambda w: 1 / 0)
        assert avatar.speaking(b"x", "hi") is None
        monkeypatch.setattr(bus, "publish", lambda ev: 1 / 0)
        assert avatar.done() is False
        assert avatar.react("x") is False
    asyncio.run(body())


def test_page_parts_have_placeholders():
    page, css, core, menu, js = web_avatar.page_parts()
    for k in ("__CSS__", "__CORE__", "__MENU__", "__JS__", "__NONCE__"):
        assert k in page
    for part in (page, css, core, menu, js):
        assert "https://" not in part and "http://" not in part


@pytest.mark.skipif(shutil.which("node") is None, reason="no node")
def test_js_core_with_node():
    out = subprocess.run(["node", "--test", str(HERE / "avatar_core.test.js")], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stdout + out.stderr


def test_core_does_not_idle_over_speech(bus, memory, surface):
    from test_core import build, msg
    from conftest import call, say

    async def body():
        sub = bus.subscribe()
        core, _ = build(memory, surface, [call("send_message", text="sup"), say("")])
        inner = core.agent.run

        async def run(*a, **kw):
            bus.publish({"type": "speak", "env": [0.5] * 100})
            return await inner(*a, **kw)

        core.agent.run = run
        await core.on_message(msg("hey cinder", mentioned=True, via_voice=False))
        return [e["type"] for e in drain(sub)]

    types = asyncio.run(body())
    assert types[-1] == "speak" and "idle" not in types


def test_masks_are_checked_and_served(tmp_path):
    atlas = build_atlas(tmp_path)
    assert avatar.check(tmp_path) == []
    assert {"eyes_mask.png", "mouth_mask.png"} <= avatar.files(atlas)
    Image.new("L", (10, 10)).save(tmp_path / "eyes_mask.png")
    atlas["mouth"]["mask"] = "gone.png"
    atlas["eyes"]["mask"] = {"left": "eyes_mask.png", "right": "mouth_mask.png"}
    (tmp_path / "atlas.json").write_text(json.dumps(atlas))
    bad = "\n".join(avatar.check(tmp_path))
    assert "eyes_mask.png is 10x10, wanted 44x26" in bad
    assert "mouth_mask.png is 50x28, wanted 44x26" in bad
    assert "mouth.mask: gone.png missing" in bad
    del atlas["eyes"]["mask"], atlas["mouth"]["mask"]
    (tmp_path / "atlas.json").write_text(json.dumps(atlas))
    assert avatar.check(tmp_path) == []


def test_union_eye_mask_size(tmp_path):
    atlas = build_atlas(tmp_path)
    atlas["eyes"]["split"] = False
    atlas["eyes"]["states"] = {k: "eyes_%s.png" % k for k in avatar.EYES}
    for k in avatar.EYES:
        box(tmp_path, "eyes_%s.png" % k, [120, 26], (9, 9, 9, 255))
    (tmp_path / "atlas.json").write_text(json.dumps(atlas))
    assert any("eyes_mask.png is 44x26, wanted 120x26" in p for p in avatar.check(tmp_path))
    Image.new("L", (120, 26), 255).save(tmp_path / "eyes_mask.png")
    assert avatar.check(tmp_path) == []
