import asyncio
import base64
import json
import os

import pytest

import refs

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 20
JPG = b"\xff\xd8\xff\xe0" + b"y" * 20
WEBP = b"RIFF\x10\x00\x00\x00WEBPVP8 " + b"z" * 20


def run(coro):
    return asyncio.run(coro)


def test_save_list_load_delete(tmp_path):
    names = []
    for i, data in enumerate((PNG, JPG, WEBP)):
        names.append(refs.save_ref(data, tmp_path))
        os.utime(tmp_path / names[-1], (1000 + i, 1000 + i))
    listed = [r["name"] for r in refs.list_refs(tmp_path)]
    assert listed == names[::-1]
    assert [base64.b64decode(b) for b in refs.load_refs(tmp_path)] == [WEBP, JPG, PNG]
    assert refs.read_ref(names[0], tmp_path) == PNG
    assert refs.delete_ref(names[0], tmp_path) is True
    assert refs.delete_ref(names[0], tmp_path) is False
    assert len(refs.list_refs(tmp_path)) == 2


def test_newest_four_only(tmp_path):
    for i in range(6):
        name = refs.save_ref(PNG + bytes([i]), tmp_path)
        os.utime(tmp_path / name, (2000 + i, 2000 + i))
    got = [base64.b64decode(b)[-1] for b in refs.load_refs(tmp_path)]
    assert got == [5, 4, 3, 2]


def test_limits(tmp_path):
    with pytest.raises(ValueError):
        refs.save_ref(b"GIF89a" + b"x" * 10, tmp_path)
    with pytest.raises(ValueError):
        refs.save_ref(b"", tmp_path)
    with pytest.raises(ValueError):
        refs.save_ref(PNG + b"x" * refs.MAX_BYTES, tmp_path)
    with pytest.raises(ValueError):
        refs.save_ref(b"RIFF\x00\x00\x00\x00WAVE", tmp_path)
    for bad in ("../x.png", ".png", "a/b.png", "x.txt", "", None):
        with pytest.raises(ValueError):
            refs.delete_ref(bad, tmp_path)
    (tmp_path / "fake.png").write_bytes(b"not a png")
    (tmp_path / "big.png").write_bytes(PNG + b"x" * refs.MAX_BYTES)
    assert refs.load_refs(tmp_path) == []
    assert refs.load_refs(tmp_path / "missing") == []


def test_too_many_files(tmp_path, monkeypatch):
    monkeypatch.setattr(refs, "MAX_FILES", 2)
    refs.save_ref(PNG, tmp_path)
    refs.save_ref(PNG, tmp_path)
    with pytest.raises(ValueError):
        refs.save_ref(PNG, tmp_path)


def test_settings(tmp_path):
    assert refs.settings(tmp_path) == {"enabled": True, "scale": 0.6}
    assert refs.save_settings(enabled=False, scale=3, folder=tmp_path) == {"enabled": False, "scale": 1.0}
    assert refs.settings(tmp_path) == {"enabled": False, "scale": 1.0}
    (tmp_path / "settings.json").write_text(json.dumps({"enabled": "yes", "scale": "x"}))
    assert refs.settings(tmp_path) == {"enabled": True, "scale": 0.6}
    (tmp_path / "settings.json").write_text("{broken")
    assert refs.settings(tmp_path) == {"enabled": True, "scale": 0.6}


def test_self_portrait_sends_refs(tools, ctx, tmp_path):
    tools.refs_dir = tmp_path
    refs.save_ref(PNG, tmp_path)
    refs.save_settings(scale=0.4, folder=tmp_path)
    ctx.trigger_text = "draw a selfie"
    ctx.pictures = 0
    run(tools.dispatch("generate_image", {"prompt": "me at the beach", "of_myself": True}, ctx))
    sent, scale = tools.image.refs[-1]
    assert [base64.b64decode(b) for b in sent] == [PNG]
    assert scale == 0.4


def test_other_pictures_and_disabled_send_none(tools, ctx, tmp_path):
    tools.refs_dir = tmp_path
    refs.save_ref(PNG, tmp_path)
    ctx.trigger_text = "draw a dog"
    ctx.pictures = 0
    run(tools.dispatch("generate_image", {"prompt": "a dog"}, ctx))
    assert tools.image.refs[-1] == (None, None)
    refs.save_settings(enabled=False, folder=tmp_path)
    tools.clock.now += 100
    ctx.trigger_text = "draw a selfie"
    ctx.pictures = 0
    run(tools.dispatch("generate_image", {"prompt": "me waving", "of_myself": True}, ctx))
    assert tools.image.portraits[-1] is True
    assert tools.image.refs[-1] == (None, None)


def test_no_refs_still_draws(tools, ctx, tmp_path):
    tools.refs_dir = tmp_path / "none"
    ctx.trigger_text = "draw a selfie"
    ctx.pictures = 0
    out = run(tools.dispatch("generate_image", {"prompt": "me reading", "of_myself": True}, ctx))
    assert out.startswith("image posted")
    assert tools.image.refs[-1] == (None, None)
