import asyncio
import sys
import threading
import time
from pathlib import Path

import pytest

import progress
from services import ImageClient, ServiceError
from tests.conftest import FakeImage

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "services"))


def run(coro):
    return asyncio.run(coro)


class Tick:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_progress_object(tmp_path):
    image_server = pytest.importorskip("image_server")
    clock = Tick()
    p = image_server.Progress(tmp_path / "t.json", clock)
    assert p.snap()["phase"] == "idle"
    p.start("loading", "sfw", key="sfw")
    p.plan(200)
    p.add(84)
    clock.now = 3
    s = p.snap()
    assert (s["phase"], s["tier"], s["percent"], s["elapsed"]) == ("loading", "sfw", 42, 3)
    p.add(200)
    assert p.snap()["percent"] == 99
    clock.now = 10
    p.stop()
    assert p.snap()["phase"] == "idle" and p.snap()["percent"] == 100
    assert p.last("sfw") == 10
    p.start("loading", "sfw", key="sfw")
    clock.now = 15
    assert p.snap()["percent"] == 50
    clock.now = 99
    assert p.snap()["percent"] == 99
    p.stop(False)
    assert p.last("sfw") == 10
    p.start("generating", "sfw", 12)
    p.step(6, 12)
    s = p.snap()
    assert (s["phase"], s["step"], s["steps"], s["percent"]) == ("generating", 6, 12, 48)
    p.step(12, 12)
    assert p.snap()["percent"] == 97


def test_progress_endpoint_answers_during_load(monkeypatch, tmp_path):
    image_server = pytest.importorskip("image_server")
    from fastapi.testclient import TestClient
    from lazy_model import LazyModel

    p = image_server.Progress(tmp_path / "t.json")
    monkeypatch.setattr(image_server, "prog", p)
    go = threading.Event()

    def slow():
        p.plan(10)
        p.add(3)
        go.wait(10)
        return object()

    monkeypatch.setattr(image_server, "lazy", LazyModel(image_server.tracked("sfw", slow), 60))
    client = TestClient(image_server.app)
    done = []
    t = threading.Thread(target=lambda: done.append(client.post("/load", json={"tier": "sfw"}).status_code))
    t.start()
    try:
        seen = None
        for _ in range(100):
            began = time.monotonic()
            seen = client.get("/progress").json()
            assert time.monotonic() - began < 1
            if seen["phase"] == "loading":
                break
            time.sleep(0.02)
        assert seen["phase"] == "loading" and seen["percent"] == 30 and seen["tier"] == "sfw"
        assert not done
    finally:
        go.set()
        t.join(10)
    assert done == [200]
    assert client.get("/progress").json()["phase"] == "idle"


class Edits:
    def __init__(self):
        self.edits = []
        self.fail = False

    async def edit_status(self, channel_id, message_id, text):
        self.edits.append(text)
        if self.fail:
            raise RuntimeError("discord down")


class Feed:
    def __init__(self, snaps):
        self.snaps = list(snaps)
        self.calls = 0

    async def progress(self):
        self.calls += 1
        snap = self.snaps.pop(0) if len(self.snaps) > 1 else self.snaps[0]
        if isinstance(snap, Exception):
            raise snap
        return snap


def load(pct):
    return {"phase": "loading", "tier": "sfw", "percent": pct}


def gen(pct):
    return {"phase": "generating", "tier": "sfw", "percent": pct}


def test_poller_edits_only_on_change():
    s = Edits()
    feed = Feed([load(10), load(10), RuntimeError("blip"), load(42), gen(57), gen(57), {"phase": "idle", "percent": 100}])

    async def go():
        async with progress.watch(s, 1, 5, feed, "sfw", gap=0.01):
            await asyncio.sleep(0.15)

    run(go())
    assert s.edits == ["Loading sfw image model... 10%", "Loading sfw image model... 42%", "Generating sfw image... 57%"]


def test_poller_never_edits_faster_than_gap():
    s = Edits()
    n = iter(range(1000))
    stamps = []

    class Live:
        async def progress(self):
            return gen(next(n))

    async def go():
        async def edit(c, m, text):
            stamps.append(time.monotonic())
        s.edit_status = edit
        async with progress.watch(s, 1, 5, Live(), "sfw", gap=0.05):
            await asyncio.sleep(0.4)

    run(go())
    assert 3 <= len(stamps) <= 9
    assert all(b - a >= 0.045 for a, b in zip(stamps, stamps[1:]))


def test_poller_swallows_edit_errors_and_stops():
    s = Edits()
    s.fail = True
    feed = Feed([gen(1), gen(2), gen(3)])

    async def go():
        async with progress.watch(s, 1, 5, feed, "sfw", gap=0.01):
            await asyncio.sleep(0.05)
        calls = feed.calls
        await asyncio.sleep(0.05)
        return calls

    calls = run(go())
    assert s.edits and feed.calls == calls


def test_poller_404_falls_back_quietly():
    s = Edits()
    feed = Feed([None])

    async def go():
        async with progress.watch(s, 1, 5, feed, "sfw", gap=0.01):
            await asyncio.sleep(0.08)

    run(go())
    assert s.edits == [] and feed.calls == 1


def test_poller_skips_without_placeholder():
    s = Edits()
    feed = Feed([gen(5)])

    async def go():
        async with progress.watch(s, 1, None, feed, "sfw", gap=0.01) as poll:
            await asyncio.sleep(0.03)
        return poll

    assert run(go()) is None and feed.calls == 0


def test_image_client_progress():
    class Fake(ImageClient):
        def __init__(self, answer):
            super().__init__("http://x")
            self.answer = answer

        async def request(self, method, path, wait=300, **kw):
            assert (method, path) == ("GET", "/progress") and wait <= 5
            if isinstance(self.answer, Exception):
                raise self.answer
            return b'{"phase": "loading", "percent": 3}', "application/json"

    assert run(Fake(None).progress())["percent"] == 3
    assert run(Fake(ServiceError("image 404", 404)).progress()) is None
    with pytest.raises(ServiceError):
        run(Fake(ServiceError("image 500", 500)).progress())


class SlowImage(FakeImage):
    def __init__(self, snaps, fail=False):
        super().__init__()
        self.feed = Feed(snaps)
        self.fail = fail
        self.polls_at_end = None

    async def progress(self):
        return await self.feed.progress()

    async def generate(self, prompt, **kw):
        await asyncio.sleep(0.12)
        self.polls_at_end = self.feed.calls
        if self.fail:
            raise RuntimeError("cuda oom")
        return await super().generate(prompt, **kw)


def test_render_shows_live_progress_then_picture(tools, surface, ctx, monkeypatch):
    real = progress.watch
    monkeypatch.setattr(progress, "watch", lambda *a, **k: real(*a, **dict(k, gap=0.01)))
    tools.image = SlowImage([load(20), gen(50), gen(97)])
    ctx.trigger_text = "draw a cup of tea"

    async def go():
        out = await tools.generate_image(ctx, "a cup of tea")
        await asyncio.sleep(0.05)
        return out

    assert "image posted" in run(go())
    kinds = [e for e in surface.events if e[0] in ("status", "edit_status", "image", "replaced")]
    assert kinds[0] == ("status", 10, "Generating sfw image...")
    texts = [e[2] for e in kinds if e[0] == "edit_status"]
    assert texts == ["Loading sfw image model... 20%", "Generating sfw image... 50%", "Generating sfw image... 97%"]
    assert kinds[-2][0] == "image" and kinds[-1][0] == "replaced"
    assert tools.image.feed.calls == tools.image.polls_at_end


def test_render_failure_stops_poller(tools, surface, ctx, monkeypatch):
    real = progress.watch
    monkeypatch.setattr(progress, "watch", lambda *a, **k: real(*a, **dict(k, gap=0.01)))
    monkeypatch.setattr("tools.asyncio.sleep", lambda s: real_sleep(0 if s >= 1 else s))
    tools.image = SlowImage([gen(10)], fail=True)
    ctx.trigger_text = "draw a cup of tea"

    async def go():
        with pytest.raises(ValueError):
            await tools.generate_image(ctx, "a cup of tea")
        calls = tools.image.feed.calls
        await real_sleep(0.05)
        return calls

    calls = run(go())
    assert tools.image.feed.calls == calls
    assert surface.events[-1][0] == "edit_status" and "Couldn't make" in surface.events[-1][2]


real_sleep = asyncio.sleep


def test_placeholder_never_has_prompt():
    assert progress.line(load(42), "sfw") == "Loading sfw image model... 42%"
    assert progress.line(gen(57), "sfw") == "Generating sfw image... 57%"
    assert progress.line({"phase": "loading", "percent": 3, "prompt": "secret words"}, "sfw") == "Loading sfw image model... 3%"
    assert progress.line({"phase": "idle"}, "sfw") is None
    assert progress.line({"phase": "loading", "percent": 250}, "sfw").endswith("100%")


class Ctx:
    def __init__(self, channel_id, force=True, via_voice=False):
        self.channel_id = channel_id
        self.force = force
        self.via_voice = via_voice


class Status(Edits):
    def __init__(self):
        super().__init__()
        self.sent = []

    async def send_status(self, channel_id, text):
        self.sent.append(text)
        return 77


def test_wake_message_for_slow_llm_reload(monkeypatch):
    monkeypatch.setattr(progress, "WOKE", {})
    s = Status()

    async def slow():
        await asyncio.sleep(0.12)
        return ["image"]

    out = run(progress.wake(s, Ctx(3), slow(), after=0.03, gap=0.03))
    assert out == ["image"]
    assert s.sent == ["Waking up my brain... 0s"]
    assert s.edits[-1].startswith("Brain's awake")
    s2 = Status()
    run(progress.wake(s2, Ctx(3), slow(), after=0.03, gap=0.03))
    assert s2.sent == []


def test_wake_quiet_when_fast_or_not_direct(monkeypatch):
    monkeypatch.setattr(progress, "WOKE", {})
    s = Status()

    async def fast():
        return []

    async def slow():
        await asyncio.sleep(0.08)
        return []

    run(progress.wake(s, Ctx(4), fast(), after=0.03))
    run(progress.wake(s, Ctx(5, force=False), slow(), after=0.03))
    run(progress.wake(s, Ctx(6, via_voice=True), slow(), after=0.03))
    assert s.sent == [] and s.edits == []


def test_agent_wakes_brain_on_slow_direct_ping(tools, surface, ctx, monkeypatch):
    from agent import Agent
    from tests.conftest import FakeLLM, say

    monkeypatch.setattr(progress, "WOKE", {})
    real = progress.wake
    monkeypatch.setattr(progress, "wake", lambda s, c, job: real(s, c, job, after=0.03, gap=0.03))

    class Gpu:
        async def ensure(self, name):
            await asyncio.sleep(0.1)
            return []

    ctx.force = True
    ctx.trigger_text = "cinder you there"
    run(Agent(FakeLLM([say("yeah im here, was napping")]), tools, "persona", gpu=Gpu()).run(ctx, "mia: cinder you there"))
    assert ("status", 10, "Waking up my brain... 0s") in surface.events
    assert any(e[0] == "edit_status" and e[2].startswith("Brain's awake") for e in surface.events)
