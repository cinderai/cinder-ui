import base64

import refs
from test_dash_tabs import KEY, build, post, run

PNG = b"\x89PNG\r\n\x1a\n" + b"p" * 3000
JPEG = b"\xff\xd8\xff\xe0" + b"j" * 3000
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"w" * 3000
GIF = b"GIF89a" + b"g" * 3000


def b64(data, url=False):
    raw = base64.b64encode(data).decode()
    return "data:image/png;base64," + raw if url else raw


class Drawer:
    def __init__(self):
        self.calls = []

    async def generate(self, prompt, width=832, height=1216, self_portrait=False, refs=None, ref_scale=None):
        self.calls.append({"prompt": prompt, "self_portrait": self_portrait, "refs": refs, "ref_scale": ref_scale})
        return PNG


def test_upload_validation_and_listing(memory, tmp_path):
    d = build(memory, tmp_path)
    folder = tmp_path / "data" / "refs"

    async def fn(c):
        out = {}
        out["png"] = await post(c, d, "/api/refs/upload", {"filename": "../../me.png", "data": b64(PNG, url=True)})
        out["jpeg"] = await post(c, d, "/api/refs/upload", {"data": b64(JPEG)})
        out["webp"] = await post(c, d, "/api/refs/upload", {"data": b64(WEBP)})
        out["gif"] = await post(c, d, "/api/refs/upload", {"data": b64(GIF)})
        out["junk"] = await post(c, d, "/api/refs/upload", {"data": b64(b"<script>alert(1)</script>" * 10)})
        out["notb64"] = await post(c, d, "/api/refs/upload", {"data": "!!!"})
        out["nodata"] = await post(c, d, "/api/refs/upload", {})
        out["wrongtype"] = await post(c, d, "/api/refs/upload", {"data": 5})
        out["big"] = await post(c, d, "/api/refs/upload", {"data": b64(PNG + b"x" * (4 * 1024 * 1024))})
        out["huge"] = await post(c, d, "/api/refs/upload", {"data": "A" * (7 * 1024 * 1024)})
        r = await c.get("/cinder/api/refs", headers={"X-Cinder-Key": KEY})
        out["list"] = await r.json()
        return out

    out = run(d, fn)
    assert [out[k][0] for k in ("png", "jpeg", "webp")] == [200, 200, 200]
    assert out["gif"][0] == 415 and out["junk"][0] == 415
    assert out["notb64"][0] == 400 and out["nodata"][0] == 400 and out["wrongtype"][0] == 400
    assert out["big"][0] == 413 and out["huge"][0] == 413
    saved = sorted(p.name for p in folder.iterdir() if p.suffix != ".json")
    assert len(saved) == 3 and not (tmp_path / "me.png").exists()
    listed = out["list"]
    assert sorted(r["name"] for r in listed["refs"]) == saved
    assert listed["max_files"] == refs.MAX_FILES and all(r["size"] > 0 for r in listed["refs"])
    rows = [(r["action"], r["ok"]) for r in memory.audit_rows()]
    assert rows.count(("/api/refs/upload", 1)) == 3 and rows.count(("/api/refs/upload", 0)) == 7


def test_upload_stops_when_full(memory, tmp_path):
    d = build(memory, tmp_path)
    for _ in range(refs.MAX_FILES):
        refs.save_ref(PNG, tmp_path / "data" / "refs")

    async def fn(c):
        return await post(c, d, "/api/refs/upload", {"data": b64(PNG)})

    status, data = run(d, fn)
    assert status == 400 and "delete one" in data["error"]


def test_file_serving_and_traversal(memory, tmp_path):
    d = build(memory, tmp_path)
    folder = tmp_path / "data" / "refs"
    name = refs.save_ref(JPEG, folder)
    (folder / "sneaky.png").write_bytes(b"<html>hi</html>")
    (tmp_path / "data" / "c.db").write_text("secret")

    async def fn(c):
        out = {}
        for key, path in (("ok", name), ("dots", "..%2Fc.db"), ("dots2", "..."), ("hidden", ".env"), ("missing", "nope.png"),
                          ("sniffed", "sneaky.png"), ("settings", "settings.json")):
            r = await c.get("/cinder/api/refs/file/" + path, headers={"X-Cinder-Key": KEY})
            out[key] = (r.status, r.headers, await r.read())
        r = await c.get("/cinder/api/refs/file/" + name)
        out["nokey"] = r.status
        out["del_bad"] = await post(c, d, "/api/refs/delete", {"name": "../refs/" + name})
        out["del_missing"] = await post(c, d, "/api/refs/delete", {"name": "nope.png"})
        out["del"] = await post(c, d, "/api/refs/delete", {"name": name})
        return out

    out = run(d, fn)
    status, headers, body = out["ok"]
    assert status == 200 and body == JPEG and headers["Content-Type"] == "image/jpeg"
    assert headers["X-Content-Type-Options"] == "nosniff" and headers["Cache-Control"] == "no-store"
    assert out["dots"][0] in (400, 404) and out["dots2"][0] == 400 and out["hidden"][0] == 400
    assert out["missing"][0] == 404 and out["sniffed"][0] == 415 and out["settings"][0] == 404 and out["nokey"] == 401
    assert out["del_bad"][0] == 400 and out["del_missing"][0] == 404
    assert out["del"][0] == 200 and not (folder / name).exists() and (tmp_path / "data" / "c.db").exists()


def test_settings(memory, tmp_path):
    d = build(memory, tmp_path)

    async def fn(c):
        out = []
        for body in ({"enabled": False}, {"scale": 0.35}, {"enabled": "yes"}, {"scale": 1.5}, {"scale": -0.1}, {"scale": True},
                     {"scale": "0.5"}, {}, {"enabled": True, "scale": 1}):
            out.append(await post(c, d, "/api/refs/settings", body))
        return out

    out = run(d, fn)
    assert [s for s, _ in out] == [200, 200, 400, 400, 400, 400, 400, 400, 200]
    assert out[1][1]["scale"] == 0.35 and out[1][1]["enabled"] is False
    assert refs.settings(tmp_path / "data" / "refs") == {"enabled": True, "scale": 1.0}


def test_test_render(memory, tmp_path):
    d = build(memory, tmp_path)
    drawer = Drawer()
    d.tools.image = drawer
    folder = tmp_path / "data" / "refs"

    async def fn(c):
        out = {"empty": await post(c, d, "/api/refs/test", {}), "calls_before": len(drawer.calls)}
        refs.save_ref(PNG, folder)
        refs.save_settings(enabled=False, scale=0.4, folder=folder)
        out["ok"] = await post(c, d, "/api/refs/test", {"prompt": "waving"})
        out["fast"] = await post(c, d, "/api/refs/test", {})
        return out

    out = run(d, fn)
    assert out["empty"][0] == 409 and out["calls_before"] == 0
    status, data = out["ok"]
    assert status == 200 and data["used"] == 1 and data["scale"] == 0.4 and data["enabled"] is False
    call = drawer.calls[0]
    assert call["self_portrait"] and call["ref_scale"] == 0.4 and "waving" in call["prompt"]
    assert base64.b64decode(call["refs"][0]) == PNG
    assert d.client.gpu.ensured == ["image"]
    assert d.gallery.list()[0]["name"] == data["name"] and d.gallery.list()[0]["mine"]
    assert out["fast"][0] == 429
