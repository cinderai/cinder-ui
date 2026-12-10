import base64
import binascii
import math
import re

from aiohttp import web

import refs
from webtools import sniff

REF_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
REF_KINDS = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp"}
UPLOAD_LIMIT = 6 * 1024 * 1024
SELFIE = "a self portrait, looking at the viewer, upper body, simple background"


def fail(status, message):
    from web_api import Fail
    return Fail(status, message)


class RefRoutes:
    @property
    def ref_dir(self):
        return self.data / "refs"

    def call_refs(self, fn, *args, **kw):
        try:
            return fn(*args, **kw)
        except (ValueError, OSError) as err:
            raise fail(400, str(err)[:200] or "bad image")

    def ref_name(self, value):
        name = str(value or "")
        if not REF_NAME.match(name) or ".." in name:
            raise fail(400, "bad name")
        if name not in {r["name"] for r in refs.list_refs(self.ref_dir)}:
            raise fail(404, "no such reference")
        return name

    def ref_state(self):
        found = refs.settings(self.ref_dir)
        return {"refs": [{"name": r["name"], "size": r.get("bytes"), "ts": r.get("mtime")} for r in refs.list_refs(self.ref_dir)],
                "enabled": bool(found.get("enabled")), "scale": found.get("scale"), "max_files": refs.MAX_FILES,
                "max_bytes": refs.MAX_BYTES, "used": refs.USED}

    async def refs_tab(self, request):
        return self.reply(self.ref_state())

    async def ref_file(self, request):
        name = self.ref_name(request.match_info.get("name"))
        blob = self.call_refs(refs.read_ref, name, self.ref_dir)
        kind = REF_KINDS.get(sniff(blob))
        if kind is None:
            raise fail(415, "not a png, jpeg or webp")
        response = web.Response(body=blob, content_type=kind)
        response.headers["Content-Disposition"] = "inline"
        return response

    async def ref_upload(self, request):
        data = await self.body(request)
        raw = data.get("data")
        if not isinstance(raw, str) or not raw:
            raise fail(400, "send a file")
        try:
            blob = base64.b64decode(raw.split(",", 1)[-1], validate=True)
        except (binascii.Error, ValueError):
            raise fail(400, "bad file data")
        if len(blob) > refs.MAX_BYTES:
            raise fail(413, "max 4 MB per picture")
        if sniff(blob) not in REF_KINDS:
            raise fail(415, "png, jpeg or webp only")
        name = self.call_refs(refs.save_ref, blob, self.ref_dir)
        print("web: added reference image %s" % name, flush=True)
        return self.reply(dict(self.ref_state(), ok=True, name=name))

    async def ref_delete(self, request):
        data = await self.body(request)
        name = self.ref_name(data.get("name"))
        self.call_refs(refs.delete_ref, name, self.ref_dir)
        print("web: deleted reference image %s" % name, flush=True)
        return self.reply(dict(self.ref_state(), ok=True))

    async def ref_settings(self, request):
        data = await self.body(request)
        enabled = scale = None
        if "enabled" in data:
            enabled = self.flag(data, "enabled")
        if "scale" in data:
            scale = data["scale"]
            if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not math.isfinite(scale) or not 0 <= scale <= 1:
                raise fail(400, "scale must be a number from 0 to 1")
            scale = round(float(scale), 2)
        if enabled is None and scale is None:
            raise fail(400, "nothing to change")
        self.call_refs(refs.save_settings, enabled=enabled, scale=scale, folder=self.ref_dir)
        print("web: reference settings enabled=%s scale=%s" % (enabled, scale), flush=True)
        return self.reply(dict(self.ref_state(), ok=True))

    async def ref_test(self, request):
        data = await self.body(request)
        extra = self.text(data, "prompt", 0, 300)
        image = getattr(self.tools, "image", None)
        if image is None:
            raise fail(503, "no image service")
        pics = refs.load_refs(self.ref_dir)
        if not pics:
            raise fail(409, "add a reference picture first")
        found = refs.settings(self.ref_dir)
        self.limits.hit("image", 5.0)
        if self.gpu is not None:
            await self.gpu.ensure("image")
        prompt = SELFIE + (", " + extra if extra else "")
        blob = await image.generate(prompt, self_portrait=True, refs=pics, ref_scale=found["scale"])
        if sniff(blob) is None:
            raise fail(502, "the image service didn't send a picture back")
        self.tools.last_image = blob
        name = self.gallery.add(blob, "ref test: " + prompt, True, "test")
        print("web: test render with %d references at %.2f" % (len(pics), found["scale"]), flush=True)
        return self.reply({"ok": True, "name": name, "used": len(pics), "scale": found["scale"], "enabled": found["enabled"]})
