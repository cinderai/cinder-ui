import asyncio
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import det
import record


def signal(ev):
    level = ev.get("level", 3000)
    if ev.get("pattern") == "square":
        period = ev.get("period", 48)
        return b"".join(struct.pack("<h", level if (i // period) % 2 == 0 else -level) for i in range(1920))
    return struct.pack("<h", level) * 1920


class Link:
    def __init__(self, log, play_s):
        self.log = log
        self.play_s = play_s
        self.halt = None

    async def play(self, path):
        with open(path, "rb") as f:
            self.log.add({"link": "play", "wav": det.blob(f.read())})
        self.halt = asyncio.Event()
        try:
            await asyncio.wait_for(self.halt.wait(), self.play_s)
        except TimeoutError:
            pass
        self.halt = None

    async def stop(self):
        self.log.add({"link": "stop", "playing": self.halt is not None})
        if self.halt is not None:
            self.halt.set()

    async def disconnect(self):
        self.log.add({"link": "disconnect"})


class Tts:
    def __init__(self, log):
        self.log = log

    async def speak(self, text):
        self.log.add({"tts": "speak", "text": text})
        return b"wav:" + text.encode()


class Whisper:
    def __init__(self, log):
        self.log = log
        self.texts = []

    async def transcribe(self, wav):
        self.log.add({"whisper": "transcribe", "wav": det.blob(wav)})
        return self.texts.pop(0) if self.texts else "hi cinder"


class VoiceRig(record.Rig):
    async def build(self):
        self.whisper = Whisper(self.log)
        self.replies = []
        await super().build()
        import voice
        opts = dict(self.meta.get("voice") or {})
        play_s = opts.pop("play_s", 0.737)
        crowd = opts.pop("crowd", 3)
        names = {int(k): v for k, v in (opts.pop("names", {}) or {}).items()}
        log = self.log

        def record_event(kind, text="", **info):
            log.add({"record": kind, "text": text, "info": det.plain(info)})

        voice.record_event = record_event
        self.link = Link(log, play_s)

        async def connector(channel_id, on_pcm):
            log.add({"link": "connect", "channel": channel_id})
            return self.link

        self.vm = voice.VoiceManager(tts=Tts(log), whisper=self.whisper, connector=connector, tape=False, **opts)
        self.vm.crowd = lambda: crowd
        self.vm.namer = names.get

        async def listener(user_id, name, text, directed, small=False, quiet=False):
            log.add({"voice": "heard", "args": [user_id, name, text, directed, small, quiet]})
            if self.replies:
                asyncio.ensure_future(self.say(self.replies.pop(0)))

        self.vm.set_listener(listener)

    async def say(self, text):
        try:
            await self.vm.speak(text)
        except Exception as err:
            self.log.add({"voice": "speak_failed", "error": repr(err)})

    def apply(self, line):
        if line["kind"] == "whisper":
            self.whisper.texts.append(line["text"])
        elif line["kind"] == "reply":
            self.replies.append(line["text"])
        else:
            super().apply(line)

    async def event(self, ev):
        t = ev["type"]
        if t == "voice_join":
            return await self.vm.join_vc(ev["channel"])
        if t == "voice_leave":
            return await self.vm.leave_vc(ev.get("reason", "asked"))
        if t == "voice_speak":
            if ev.get("wait"):
                return await self.say(ev["text"])
            asyncio.ensure_future(self.say(ev["text"]))
            return None
        if t == "voice_pcm":
            pcm = signal(ev)
            every = ev.get("every", 0.02)
            for _ in range(ev.get("frames", 1)):
                self.vm.on_pcm(ev["user_id"], ev["name"], pcm)
                if every:
                    await asyncio.sleep(every)
            return None
        if t == "voice_state":
            vm = self.vm
            return {"connected": vm.connected, "talking": vm.talking, "stubborn_now": vm.stubborn_now, "seq": vm.seq,
                    "latest": vm.latest, "latest_by": dict(vm.latest_by), "replies": len(vm.replies), "counts": dict(vm.counts)}
        return await super().event(ev)


if __name__ == "__main__":
    record.Rig = VoiceRig
    record.main(sys.argv[1:])
