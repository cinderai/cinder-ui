import base64
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "services"))

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

import image_server
import whisper_server
from lazy_model import LazyModel


@pytest.fixture
def img(monkeypatch):
    seen = []

    def fake_render(pipe, job):
        seen.append(job)
        return b"\x89PNGfake"

    monkeypatch.setattr(image_server, "render", fake_render)
    monkeypatch.setattr(image_server, "lazy", LazyModel(lambda: object(), 60))
    return TestClient(image_server.app), seen


def test_generate_adds_look_and_clamps(img):
    client, seen = img
    res = client.post("/generate", json={"prompt": "eating ramen", "width": 99999, "height": 100, "steps": 500, "self_portrait": True})
    assert res.status_code == 200
    assert res.content == b"\x89PNGfake"
    job = seen[0]
    assert job["prompt"].startswith(image_server.LOOK)
    assert "eating ramen" in job["prompt"]
    assert "nude" in job["negative"]
    assert (job["width"], job["height"], job["steps"]) == (1536, 512, 40)


def test_other_pictures_do_not_get_her_look(img):
    client, seen = img
    client.post("/generate", json={"prompt": "a dog in a hat"})
    assert seen[0]["prompt"] == "a dog in a hat"


def test_blocklist(img):
    client, seen = img
    for bad in ["nude loli", "naked 12 year old girl", "nude photo of taylor swift", "sexy schoolgirl", "shota", "nude cat girl", "a sexy pose"]:
        assert client.post("/generate", json={"prompt": bad}).status_code == 400
    assert client.post("/generate", json={"prompt": "ok", "negative": "naked kid"}).status_code == 400
    assert client.post("/generate", json={"prompt": "  "}).status_code == 400
    assert seen == []
    assert client.post("/generate", json={"prompt": "ok", "negative": "nude, naked"}).status_code == 200


def test_normal_prompts_pass(img):
    client, _ = img
    for ok in ["a cat girl in a sweater", "a woman at the beach", "kid friendly cartoon cat"]:
        assert client.post("/generate", json={"prompt": ok}).status_code == 200


def test_load_unload(img):
    client, _ = img
    assert client.get("/health").json()["loaded"] is False
    client.post("/load")
    assert client.get("/health").json()["loaded"] is True
    client.post("/unload")
    assert client.get("/health").json()["loaded"] is False


def test_transcribe(monkeypatch):
    monkeypatch.setattr(whisper_server, "transcribe", lambda model, wav: "hello there")
    monkeypatch.setattr(whisper_server, "lazy", LazyModel(lambda: object(), 60))
    client = TestClient(whisper_server.app)
    res = client.post("/transcribe", content=b"RIFF" + b"\0" * 100, headers={"Content-Type": "audio/wav"})
    assert res.text == "hello there"
    assert client.post("/transcribe", content=b"x").status_code == 400


def test_idle_unload():
    import asyncio

    async def go():
        lazy = LazyModel(lambda: object(), 0.2)
        await lazy.load()
        assert lazy.loaded
        await asyncio.sleep(0.6)
        return lazy.loaded

    assert asyncio.run(go()) is False


def test_load_tidies_after_loader(monkeypatch):
    import asyncio
    import lazy_model

    calls = []
    monkeypatch.setattr(lazy_model, "tidy", lambda: calls.append("tidy"))

    async def go():
        lazy = LazyModel(lambda: calls.append("load") or object(), 60)
        await lazy.load()
        await lazy.run(lambda m: None)
        await lazy.unload()

    asyncio.run(go())
    assert calls == ["load", "tidy", "tidy"]


def test_tts_speak(monkeypatch):
    import tts_server

    seen = []
    monkeypatch.setattr(tts_server, "speak", lambda text, name, *rest: seen.append((text, name)) or b"RIFFfake")
    client = TestClient(tts_server.app)
    res = client.post("/speak", json={"text": "hi **there** https://x.io/a"})
    assert res.status_code == 200
    assert res.headers["content-type"] == "audio/wav"
    assert res.content == b"RIFFfake"
    assert seen == [("hi there a link", tts_server.VOICE)]
    assert client.post("/speak", json={"text": "  *  "}).status_code == 400
    assert client.post("/speak", json={"text": "x", "voice": "../etc"}).status_code == 400
    assert client.get("/health").json()["ok"] is True


def test_tts_plan_splices_sounds_in_order():
    import random
    import tts_server
    pieces = tts_server.plan("[laugh] ok fine. You win! [aww]", random.Random(3))
    texts = [p["text"] for p in pieces]
    assert texts[0] in tts_server.SOUNDS["laugh"][0] and texts[-1] in tts_server.SOUNDS["aww"][0]
    assert texts[1:3] == ["ok fine.", "You win!"]
    for p in pieces[1:3]:
        assert abs(p["pitch"] / tts_server.PITCH - 1) <= 0.03 and abs(p["tempo"] / tts_server.TEMPO - 1) <= 0.03


def test_tts_sounds_vary():
    import random
    import tts_server
    rng = random.Random(1)
    takes = {(p["text"], round(p["pitch"], 3)) for p in (tts_server.plan("[giggle]", rng)[0] for _ in range(6))}
    assert len(takes) > 3


def test_tts_speak_joins_pieces(monkeypatch, tmp_path):
    import shutil
    import wave
    import tts_server
    calls = []

    def fake_synth(name, text, out, length):
        with wave.open(out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(48000)
            w.writeframes(b"\1\0" * 480)

    def fake_ffmpeg(src, dst, chain):
        calls.append(chain)
        shutil.copy(src, dst)

    monkeypatch.setattr(tts_server, "synth", fake_synth)
    monkeypatch.setattr(tts_server, "ffmpeg", fake_ffmpeg)
    wav = tts_server.speak("hi. [laugh]", "v")
    assert wav[:4] == b"RIFF" and len(calls) == 3 and calls[-1] == tts_server.FINISH
    assert "rubberband" in calls[0]


def test_whisper_drops_junk_only_without_vad():
    import whisper_server
    assert whisper_server.tidy("Thank you.", False) == ""
    assert whisper_server.tidy("Thank you.", True) == "Thank you."
    assert whisper_server.tidy("Cinder, hi", False) == "Cinder, hi"


def test_whisper_falls_back_without_vad(monkeypatch):
    import whisper_server
    seen = []

    def fake_run(model, wav, vad):
        seen.append(vad)
        return "" if vad else "yeah"

    monkeypatch.setattr(whisper_server, "run", fake_run)
    assert whisper_server.transcribe(None, b"") == "yeah" and seen == [True, False]


def test_tts_speak_tuning(monkeypatch):
    import random
    import tts_server

    seen = []
    monkeypatch.setattr(tts_server, "speak", lambda text, name, rng=None, tune=None: seen.append(tune) or b"RIFFfake")
    client = TestClient(tts_server.app)
    assert client.post("/speak", json={"text": "hi", "pitch": 9, "tempo": 0.8}).status_code == 200
    assert client.post("/speak", json={"text": "hi", "length": "fast"}).status_code == 400
    assert seen == [{"pitch": 2.0, "tempo": 0.8}]
    piece = tts_server.plan("hello there.", random.Random(1), pitch=1.5, tempo=1.0, length=1.1)[0]
    assert abs(piece["pitch"] / 1.5 - 1) <= 0.03 and piece["length"] == 1.1


def pic(kind="PNG", size=(800, 600)):
    from PIL import Image
    import io
    import base64

    out = io.BytesIO()
    Image.new("RGB", size, (90, 90, 90)).save(out, kind)
    return base64.b64encode(out.getvalue()).decode()


@pytest.fixture
def with_adapter(img, monkeypatch):
    pytest.importorskip("PIL")
    monkeypatch.setattr(image_server, "adapter_downloaded", lambda: True)
    return img


def test_refs_reach_render_resized(with_adapter):
    client, seen = with_adapter
    res = client.post("/generate", json={"prompt": "me", "self_portrait": True, "refs": [pic(), "data:image/webp;base64," + pic("WEBP", (300, 1400))], "ref_scale": 3})
    assert res.status_code == 200
    job = seen[0]
    assert [r.size for r in job["refs"]] == [(512, 384), (110, 512)]
    assert job["ref_scale"] == 1.0
    assert job["prompt"].startswith(image_server.LOOK)
    assert "nude" in job["negative"]


def test_ref_scale_default_and_no_refs(with_adapter):
    client, seen = with_adapter
    client.post("/generate", json={"prompt": "me", "refs": [pic("JPEG")]})
    client.post("/generate", json={"prompt": "a dog"})
    assert seen[0]["ref_scale"] == 0.6
    assert seen[1]["refs"] == []
    assert (seen[1]["width"], seen[1]["height"]) == (832, 1216)


def test_bad_refs(with_adapter):
    client, seen = with_adapter
    big = base64.b64encode(b"\x89PNG" + b"0" * (image_server.MAX_REF_BYTES + 10)).decode()
    for bad in ([pic()] * 5, ["not base64!!"], [pic("GIF")], [pic("BMP")], [big], [base64.b64encode(b"\x89PNGjunk").decode()]):
        assert client.post("/generate", json={"prompt": "me", "refs": bad}).status_code == 400
    assert seen == []


def test_refs_never_bypass_blocklist(with_adapter):
    client, seen = with_adapter
    assert client.post("/generate", json={"prompt": "nude loli", "refs": [pic()]}).status_code == 400
    assert client.post("/generate", json={"prompt": "ok", "negative": "naked kid", "refs": [pic()]}).status_code == 400
    assert seen == []


def test_refs_need_download(img, monkeypatch):
    pytest.importorskip("PIL")
    client, seen = img
    monkeypatch.setattr(image_server, "adapter_downloaded", lambda: False)
    assert client.post("/generate", json={"prompt": "me", "refs": [pic()]}).status_code == 503
    assert client.get("/refs/status").json() == {"adapter_downloaded": False, "loaded": False}
    assert seen == []


def test_big_sizes_shrink_to_budget():
    w, h = image_server.fit(1536, 1536)
    assert w * h <= image_server.MAX_PIXELS and w == h
    assert image_server.fit(832, 1216) == (832, 1216)


def test_image_client_sends_refs():
    import asyncio
    from services import ImageClient

    class Fake(ImageClient):
        async def request(self, method, path, **kw):
            self.sent = kw["json"]
            return b"png", "image/png"

    c = Fake("http://x")
    asyncio.run(c.generate("hi", self_portrait=True, refs=["a"] * 6, ref_scale=0.3))
    assert c.sent["refs"] == ["a"] * 4 and c.sent["ref_scale"] == 0.3
    asyncio.run(c.generate("hi"))
    assert "refs" not in c.sent and (c.sent["width"], c.sent["height"]) == (832, 1216)


def test_refs_skipped_when_ram_is_low(monkeypatch):
    class Pipe:
        image_encoder = None

    monkeypatch.setattr(image_server, "free_mb", lambda: 100)
    assert image_server.usable_refs(Pipe(), ["x"]) == []
    Pipe.image_encoder = object()
    assert image_server.usable_refs(Pipe(), ["x"]) == ["x"]
    monkeypatch.setattr(image_server, "free_mb", lambda: 99999)
    Pipe.image_encoder = None
    assert image_server.usable_refs(Pipe(), ["x"]) == ["x"]
