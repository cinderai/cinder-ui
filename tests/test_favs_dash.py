import hashlib
import io
import json

from PIL import Image

from web_favs import Favorites
from test_dash_tabs import KEY, PNG, build, post, run

H = {"X-Cinder-Key": KEY}


def pic(color=(200, 40, 40), size=(800, 600), fmt="PNG"):
    out = io.BytesIO()
    img = Image.new("RGB", size, color)
    img.paste((255, 255, 255), (0, 0, size[0] // 2, size[1]))
    img.save(out, fmt)
    return out.getvalue()


async def fetch(c, path):
    r = await c.get("/cinder" + path, headers=H)
    return r.status, r.headers, await r.read()


def test_heart_dedupe_sources_and_thumbs(memory, tmp_path):
    d = build(memory, tmp_path)
    a = pic((10, 120, 200))
    d.keep_image(a, "a fox in snow " + "x" * 400, False)
    d.clock.now += 1
    name_test = d.gallery.add(pic((0, 200, 0), fmt="JPEG"), "ref test: selfie", True, "test")
    name_a = d.gallery.names()[1]

    async def fn(c):
        out = {"a": await post(c, d, "/api/favs/add", {"name": name_a})}
        out["again"] = await post(c, d, "/api/favs/add", {"name": name_a})
        out["test"] = await post(c, d, "/api/favs/add", {"name": name_test})
        fid = out["a"][1]["item"]["id"]
        out["thumb"] = await fetch(c, "/api/favs/thumb/" + fid)
        out["file"] = await fetch(c, "/api/favs/file/" + fid)
        out["dl"] = await fetch(c, "/api/favs/file/%s?download=1" % fid)
        out["list"] = await (await c.get("/cinder/api/favs", headers=H)).json()
        out["gthumb"] = await fetch(c, "/api/gallery/thumb/" + name_a)
        return out

    out = run(d, fn)
    item = out["a"][1]["item"]
    assert out["a"][1]["new"] is True and out["again"][1]["new"] is False and out["again"][1]["item"]["id"] == item["id"]
    assert item["source"] == "discord" and out["test"][1]["item"]["source"] == "test"
    assert item["prompt"].startswith("a fox in snow") and len(item["prompt"]) == 200
    assert out["list"]["count"] == 2 and out["list"]["total"] == 2
    index = json.loads((tmp_path / "data" / "favorites" / "index.json").read_text())
    assert index[0]["sha256"] == hashlib.sha256(a).hexdigest() and len({r["sha256"] for r in index}) == 2
    assert all("file" not in r and "sha256" not in r for r in out["list"]["items"])
    status, headers, body = out["thumb"]
    assert status == 200 and headers["Content-Type"] == "image/jpeg" and headers["X-Content-Type-Options"] == "nosniff"
    img = Image.open(io.BytesIO(body))
    assert img.format == "JPEG" and max(img.size) == 360
    assert (tmp_path / "data" / "favorites" / "thumbs" / (item["id"] + ".jpg")).is_file()
    assert out["file"][0] == 200 and out["file"][2] == a and out["file"][1]["Content-Type"] == "image/png"
    assert out["file"][1]["Content-Disposition"] == "inline"
    assert out["dl"][1]["Content-Disposition"] == 'attachment; filename="cinder-%s.png"' % item["id"]
    assert out["gthumb"][0] == 200 and max(Image.open(io.BytesIO(out["gthumb"][2])).size) == 360


def test_undecodable_refused(memory, tmp_path):
    d = build(memory, tmp_path)
    d.gallery.add(PNG, "fake")

    async def fn(c):
        return await post(c, d, "/api/favs/add", {"name": d.gallery.names()[0]})

    status, data = run(d, fn)
    assert status == 415 and not (tmp_path / "data" / "favorites" / "index.json").exists()


def test_caps(memory, tmp_path):
    d = build(memory, tmp_path)
    for i in range(3):
        d.clock.now += 1
        d.gallery.add(pic((i * 60, 10, 10), size=(64, 64)), "p%d" % i)
    names = d.gallery.names()
    d.favs.max_count = 2

    async def fn(c):
        out = [await post(c, d, "/api/favs/add", {"name": n}) for n in names]
        out.append(await post(c, d, "/api/favs/add", {"name": names[0]}))
        d.favs.max_count = 10
        d.favs.max_bytes = d.favs.used() + 10
        out.append(await post(c, d, "/api/favs/add", {"name": names[2]}))
        return out

    out = run(d, fn)
    assert [s for s, _ in out] == [200, 200, 409, 200, 413]
    assert "full" in out[2][1]["error"] and "500" not in out[2][1]["error"] and "GB" in out[4][1]["error"]
    assert out[3][1]["new"] is False and len(d.favs.load()) == 2


def test_default_caps(memory, tmp_path):
    d = build(memory, tmp_path)
    assert d.favs.max_count == 500 and d.favs.max_bytes == 2 * 1024 ** 3


def test_traversal_and_bad_ids(memory, tmp_path):
    d = build(memory, tmp_path)
    d.gallery.add(pic(), "ok")
    (tmp_path / "data" / "c.db").write_text("secret")

    async def fn(c):
        fid = (await post(c, d, "/api/favs/add", {"name": d.gallery.names()[0]}))[1]["item"]["id"]
        out = {"fid": fid}
        for path in ("..%2Findex.json", "index.json", "..%2F..%2Fc.db", fid.upper(), fid + ".png", "0" * 16, "%00" + fid, "thumbs"):
            out["f" + path] = (await fetch(c, "/api/favs/file/" + path))[0]
            out["t" + path] = (await fetch(c, "/api/favs/thumb/" + path))[0]
        out["gt"] = (await fetch(c, "/api/gallery/thumb/..%2Fc.db"))[0]
        out["add"] = (await post(c, d, "/api/favs/add", {"name": "../../c.db"}))[0]
        out["add2"] = (await post(c, d, "/api/favs/add", {"name": ["x"]}))[0]
        out["rm"] = (await post(c, d, "/api/favs/remove", {"id": "../index.json"}))[0]
        out["rm2"] = (await post(c, d, "/api/favs/remove", {"id": 5}))[0]
        out["note"] = (await post(c, d, "/api/favs/note", {"id": "../x", "note": "hi"}))[0]
        out["badp"] = (await fetch(c, "/api/favs?page=abc"))[0]
        out["bads"] = (await fetch(c, "/api/favs?sort=size"))[0]
        return out

    out = run(d, fn)
    for k, v in out.items():
        if k[0] in "ft" and k != "fid":
            assert v in (404, 400), k
    assert out["gt"] == 404 and out["add"] == 404 and out["add2"] == 404
    assert out["rm"] == 404 and out["rm2"] == 404 and out["note"] == 404
    assert out["badp"] == 400 and out["bads"] == 400
    assert (tmp_path / "data" / "c.db").read_text() == "secret" and len(d.favs.load()) == 1


def test_pages_sort_search(memory, tmp_path):
    d = build(memory, tmp_path)
    for i in range(130):
        d.clock.now += 1
        it, _ = d.favs.add(pic((i, 255 - i, i % 7), size=(8, 8)), "gallery", "pic %d" % i)
        if i % 10 == 3:
            d.favs.note(it["id"], "Beach day %d" % i)

    async def get(c, q):
        return await (await c.get("/cinder/api/favs" + q, headers=H)).json()

    async def fn(c):
        return {"p1": await get(c, ""), "p3": await get(c, "?page=3"), "p9": await get(c, "?page=9"), "old": await get(c, "?sort=old"),
                "q": await get(c, "?q=beach"), "qn": await get(c, "?q=DAY%2013")}

    out = run(d, fn)
    assert len(out["p1"]["items"]) == 60 and out["p1"]["pages"] == 3 and out["p1"]["total"] == 130 and out["p1"]["per"] == 60
    assert len(out["p3"]["items"]) == 10 and out["p9"]["items"] == []
    ts = [r["ts"] for r in out["p1"]["items"]]
    assert ts == sorted(ts, reverse=True)
    assert out["old"]["items"][0]["prompt"] == "pic 0" and out["old"]["items"][1]["prompt"] == "pic 1" and out["p1"]["items"][0]["prompt"] == "pic 129"
    assert out["q"]["total"] == 13 and out["qn"]["total"] == 1 and out["qn"]["items"][0]["note"] == "Beach day 13"


def test_note_remove_and_csrf(memory, tmp_path):
    d = build(memory, tmp_path)
    d.gallery.add(pic(), "ok")
    folder = tmp_path / "data" / "favorites"

    async def fn(c):
        fid = (await post(c, d, "/api/favs/add", {"name": d.gallery.names()[0]}))[1]["item"]["id"]
        await fetch(c, "/api/favs/thumb/" + fid)
        out = {"fid": fid, "refused": []}
        for path, body in (("/api/favs/add", {"name": d.gallery.names()[0]}), ("/api/favs/remove", {"id": fid}),
                           ("/api/favs/note", {"id": fid, "note": "x"})):
            r = await c.post("/cinder" + path, json=body, headers={"X-Cinder-Key": KEY, "X-Cinder-Ask": "1", "X-Cinder-Csrf": "a.b", "Cookie": "cinder_csrf=a.b"})
            r2 = await c.post("/cinder" + path, json=body, headers={"X-Cinder-Key": KEY})
            r3 = await c.post("/cinder" + path, json=body, headers={"X-Cinder-Key": "nope", "X-Cinder-Ask": "1"})
            out["refused"].append((r.status, r2.status, r3.status))
        out["note"] = await post(c, d, "/api/favs/note", {"id": fid, "note": "  sunset one  "})
        out["long"] = await post(c, d, "/api/favs/note", {"id": fid, "note": "x" * 301})
        out["clear"] = await post(c, d, "/api/favs/note", {"id": fid, "note": ""})
        out["rm"] = await post(c, d, "/api/favs/remove", {"id": fid})
        out["rm2"] = await post(c, d, "/api/favs/remove", {"id": fid})
        out["file"] = (await fetch(c, "/api/favs/file/" + fid))[0]
        return out

    out = run(d, fn)
    assert out["refused"] == [(403, 403, 401)] * 3
    assert out["note"][1]["item"]["note"] == "sunset one" and out["long"][0] == 400 and out["clear"][1]["item"]["note"] == ""
    assert out["rm"][0] == 200 and out["rm2"][0] == 404 and out["file"] == 404
    assert list(folder.glob("*.png")) == [] and list((folder / "thumbs").iterdir()) == []
    assert json.loads((folder / "index.json").read_text()) == []
    rows = [(r["action"], r["ok"]) for r in memory.audit_rows(200)]
    assert rows.count(("/api/favs/add", 0)) == 2 and rows.count(("/api/favs/add", 1)) == 1
    assert rows.count(("/api/favs/note", 1)) == 2 and rows.count(("/api/favs/note", 0)) == 3
    assert rows.count(("/api/favs/remove", 1)) == 1 and rows.count(("/api/favs/remove", 0)) == 3


def test_favorites_survive_gallery_trim(memory, tmp_path):
    d = build(memory, tmp_path)
    blob = pic((5, 5, 5))
    d.gallery.add(blob, "dark one", False)

    async def fn(c):
        return await post(c, d, "/api/favs/add", {"name": d.gallery.names()[0]})

    fid = run(d, fn)[1]["item"]["id"]
    d.gallery.keep = 0
    assert d.gallery.list() == []
    again = Favorites(tmp_path / "data" / "favorites")
    assert again.read(again.find(fid))[0] == blob
