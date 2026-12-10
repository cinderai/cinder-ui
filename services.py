import json

import aiohttp


class ServiceError(Exception):
    def __init__(self, text, status=0):
        super().__init__(text)
        self.status = status


class Service:
    name = "service"

    def __init__(self, url, session=None):
        self.url = url.rstrip("/")
        self.session = session

    async def request(self, method, path, wait=300, **kwargs):
        if self.session is None:
            self.session = aiohttp.ClientSession()
        try:
            async with self.session.request(
                method, self.url + path, timeout=aiohttp.ClientTimeout(total=wait), **kwargs
            ) as res:
                data = await res.read()
                if res.status >= 400:
                    raise ServiceError("%s %s: %s" % (self.name, res.status, data[:200]), res.status)
                return data, res.content_type
        except aiohttp.ClientError as err:
            raise ServiceError("%s unreachable: %s" % (self.name, err))

    async def health(self):
        try:
            await self.request("GET", "/health")
            return True
        except ServiceError:
            return False

    async def load(self):
        await self.request("POST", "/load")

    async def unload(self):
        await self.request("POST", "/unload")

    async def close(self):
        if self.session is not None:
            await self.session.close()


class ImageClient(Service):
    name = "image"
    warm = "sfw"

    async def load(self):
        await self.request("POST", "/load", json={"tier": self.warm})

    async def generate(self, prompt, width=832, height=1216, self_portrait=False, refs=None, ref_scale=None):
        body = {"prompt": prompt, "width": width, "height": height, "self_portrait": self_portrait}
        if refs:
            body["refs"] = list(refs)[:4]
            if ref_scale is not None:
                body["ref_scale"] = float(ref_scale)
        data, _ = await self.request("POST", "/generate", json=body)
        return data

    async def progress(self):
        try:
            data, _ = await self.request("GET", "/progress", wait=3)
        except ServiceError as err:
            if err.status == 404:
                return None
            raise
        return json.loads(data)

    async def refs_status(self):
        data, _ = await self.request("GET", "/refs/status")
        return json.loads(data)


class WhisperClient(Service):
    name = "whisper"

    async def transcribe(self, wav_bytes):
        data, _ = await self.request(
            "POST", "/transcribe", data=wav_bytes, headers={"Content-Type": "audio/wav"}
        )
        return data.decode("utf-8", "replace").strip()


class TTSClient(Service):
    name = "tts"
    tuning = None

    async def speak(self, text, tune=None):
        body = {"text": text}
        tune = tune if tune is not None else (self.tuning() if self.tuning else None)
        for key in ("pitch", "tempo", "length"):
            if tune and tune.get(key) is not None:
                body[key] = float(tune[key])
        data, _ = await self.request("POST", "/speak", json=body)
        return data
