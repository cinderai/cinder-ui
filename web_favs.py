import hashlib
import io
import json
import os
import re
import secrets
import time
from pathlib import Path

from aiohttp import web

from webtools import sniff

try:
    from PIL import Image
except ImportError:
    Image = None

FAV_ID = re.compile(r"^[0-9a-f]{16}$")
FAV_TYPES = {"png": "image/png", "jpg": "image/jpeg"}
PER_PAGE = 60
THUMB = 360
SOURCES = ("discord", "gallery", "test")


def fail(status, message):
    from web_api import Fail
    return Fail(status, message)


def open_image(blob):
    if Image is None:
        raise ValueError("pillow is missing")
    try:
        img = Image.open(io.BytesIO(blob))
        img.load()
    except Exception:
        raise ValueError("can't read that picture")
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGBA")
        flat = Image.new("RGB", img.size, (14, 16, 20))
        flat.paste(img, mask=img.split()[3])
        img = flat
    return img.convert("RGB")


def jpeg(img, quality=70):
    out = io.BytesIO()
    img.save(out, "JPEG", quality=quality, optimize=True)
    return out.getvalue()


def thumb(blob):
    img = open_image(blob)
    img.thumbnail((THUMB, THUMB))
    return jpeg(img)


def clean_copy(blob):
    kind = sniff(blob)
    img = open_image(blob)
    out = io.BytesIO()
    if kind == "jpeg":
        img.save(out, "JPEG", quality=95)
        return out.getvalue(), "jpg"
    img.save(out, "PNG")
    return out.getvalue(), "png"


class Favorites:
    def __init__(self, folder, max_count=500, max_bytes=2 * 1024 ** 3, clock=time.time):
        self.folder = Path(folder)
        self.thumbs = self.folder / "thumbs"
        self.max_count = max_count
        self.max_bytes = max_bytes
        self.clock = clock
        self.items = None

    def load(self):
        if self.items is None:
            try:
                rows = json.loads((self.folder / "index.json").read_text())
                self.items = [r for r in rows if isinstance(r, dict) and FAV_ID.match(str(r.get("id", "")))]
            except (OSError, ValueError):
                self.items = []
        return self.items

    def save(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.folder / ("index.json.%s" % secrets.token_hex(4))
        tmp.write_text(json.dumps(self.items))
        os.replace(tmp, self.folder / "index.json")

    def find(self, fid):
        fid = str(fid or "")
        if FAV_ID.match(fid):
            for it in self.load():
                if it["id"] == fid:
                    return it
        raise fail(404, "no such favorite")

    def used(self):
        return sum(int(it.get("bytes") or 0) for it in self.load())

    def add(self, blob, source, prompt=""):
        sha = hashlib.sha256(blob).hexdigest()
        for it in self.load():
            if it["sha256"] == sha:
                return it, False
        if len(self.items) >= self.max_count:
            raise fail(409, "favorites are full (%d pictures), remove some first" % self.max_count)
        kind = sniff(blob)
        if kind not in ("png", "jpeg"):
            data, ext = clean_copy(blob)
        else:
            open_image(blob)
            data, ext = blob, "jpg" if kind == "jpeg" else "png"
        if self.used() + len(data) > self.max_bytes:
            raise fail(413, "favorites are full (%.0f GB), remove some first" % (self.max_bytes / 1024 ** 3))
        fid = secrets.token_hex(8)
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / (fid + "." + ext)).write_bytes(data)
        it = {"id": fid, "file": fid + "." + ext, "sha256": sha, "source": source if source in SOURCES else "gallery",
              "prompt": str(prompt or "")[:200], "ts": self.clock(), "note": "", "bytes": len(data)}
        self.items.append(it)
        self.save()
        return it, True

    def remove(self, fid):
        it = self.find(fid)
        self.items.remove(it)
        self.save()
        for p in (self.folder / it["file"], self.thumbs / (it["id"] + ".jpg")):
            try:
                p.unlink()
            except FileNotFoundError:
                pass
        return it

    def note(self, fid, text):
        it = self.find(fid)
        it["note"] = text
        self.save()
        return it

    def read(self, it):
        path = self.folder / it["file"]
        if it["file"] not in (it["id"] + ".png", it["id"] + ".jpg") or not path.is_file():
            raise fail(404, "no such favorite")
        return path.read_bytes(), FAV_TYPES[it["file"].rsplit(".", 1)[1]]

    def thumb(self, it):
        path = self.thumbs / (it["id"] + ".jpg")
        if path.is_file():
            return path.read_bytes()
        blob, _ = self.read(it)
        try:
            data = thumb(blob)
        except ValueError:
            raise fail(415, "can't make a preview")
        self.thumbs.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return data

    def page(self, order="new", q="", page=1, per=PER_PAGE):
        rows = list(self.load())
        q = q.strip().lower()
        if q:
            rows = [r for r in rows if q in (r.get("note") or "").lower()]
        rows.sort(key=lambda r: (r["ts"], r["id"]), reverse=order != "old")
        pages = max(1, -(-len(rows) // per))
        return rows[(page - 1) * per:page * per], len(rows), pages


class FavRoutes:
    def fav_setup(self):
        self.favs = Favorites(self.data / "favorites", clock=self.clock)
        self.thumb_cache = {}

    def fav_row(self, it):
        return {"id": it["id"], "source": it["source"], "ts": it["ts"], "note": it.get("note", ""),
                "prompt": it.get("prompt", ""), "bytes": it.get("bytes")}

    async def favs_tab(self, request):
        query = request.query
        order = query.get("sort", "new")
        if order not in ("new", "old"):
            raise fail(400, "bad sort")
        try:
            page = max(1, min(10000, int(query.get("page", "1"))))
        except ValueError:
            raise fail(400, "bad page")
        rows, total, pages = self.favs.page(order, query.get("q", "")[:100], page)
        return self.reply({"items": [self.fav_row(r) for r in rows], "total": total, "page": page, "pages": pages, "per": PER_PAGE,
                           "count": len(self.favs.load()), "used": self.favs.used(),
                           "max_count": self.favs.max_count, "max_bytes": self.favs.max_bytes})

    def picture(self, blob, kind, name=None):
        response = web.Response(body=blob, content_type=kind)
        response.headers["Content-Disposition"] = 'attachment; filename="%s"' % name if name else "inline"
        return response

    async def fav_file(self, request):
        it = self.favs.find(request.match_info.get("id"))
        blob, kind = self.favs.read(it)
        name = "cinder-%s.%s" % (it["id"], it["file"].rsplit(".", 1)[1]) if request.query.get("download") == "1" else None
        return self.picture(blob, kind, name)

    async def fav_thumb(self, request):
        it = self.favs.find(request.match_info.get("id"))
        return self.picture(self.favs.thumb(it), "image/jpeg")

    async def gallery_thumb(self, request):
        name = request.match_info.get("name")
        blob, _ = self.gallery.read(name)
        data = self.thumb_cache.get(name)
        if data is None:
            try:
                data = thumb(blob)
            except ValueError:
                return self.picture(blob, self.gallery.TYPES[name.rsplit(".", 1)[1]])
            if len(self.thumb_cache) >= 120:
                self.thumb_cache.pop(next(iter(self.thumb_cache)))
            self.thumb_cache[name] = data
        return self.picture(data, "image/jpeg")

    async def fav_add(self, request):
        data = await self.body(request)
        name = data.get("name")
        blob, _ = self.gallery.read(name)
        meta = self.gallery.meta(name)
        try:
            it, new = self.favs.add(blob, meta.get("source") or "gallery", meta.get("prompt", ""))
        except ValueError as err:
            raise fail(415, str(err))
        print("web: %s favorite %s" % ("added" if new else "already had", it["id"]), flush=True)
        return self.reply({"ok": True, "new": new, "item": self.fav_row(it), "count": len(self.favs.load())})

    async def fav_remove(self, request):
        data = await self.body(request)
        it = self.favs.remove(data.get("id"))
        print("web: removed favorite %s" % it["id"], flush=True)
        return self.reply({"ok": True, "id": it["id"], "count": len(self.favs.load())})

    async def fav_note(self, request):
        data = await self.body(request)
        note = self.text(data, "note", 0, 300)
        it = self.favs.note(data.get("id"), note)
        return self.reply({"ok": True, "item": self.fav_row(it)})

