import asyncio
import audioop
import contextvars
import io
import logging
import os
import random
import re
import sys
import tempfile
import time
import wave

import avatar
from web import record_event


class VoiceUnavailable(Exception):
    pass


def log(*parts):
    print("voice:", *parts, flush=True)


HUSH = ("secret_key", "token", "WebSocket Event")


def debug_logging(env=os.environ, stream=None):
    if env.get("VOICE_DEBUG") != "1":
        return False
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(logging.Formatter("voice-debug %(name)s: %(message)s"))
    handler.addFilter(lambda r: not any(h in r.getMessage() for h in HUSH))
    for name in ("discord.gateway", "discord.voice_state", "discord.ext.voice_recv.gateway"):
        logger = logging.getLogger(name)
        logger.setLevel(logging.DEBUG)
        logger.addHandler(handler)
        logger.propagate = False
    return True


ops_seen = {}


def count_dave_ops(cls, seen=ops_seen):
    if getattr(cls, "cinder_counting", False):
        return
    json_in = cls.received_message
    binary_in = cls.received_binary_message

    async def received_message(self, msg):
        op = msg.get("op")
        if isinstance(op, int) and op >= 21:
            seen[op] = seen.get(op, 0) + 1
        return await json_in(self, msg)

    async def received_binary_message(self, msg):
        if len(msg) > 2:
            seen[msg[2]] = seen.get(msg[2], 0) + 1
        return await binary_in(self, msg)

    cls.received_message = received_message
    cls.received_binary_message = received_binary_message
    cls.cinder_counting = True


class Every:
    def __init__(self, gap, clock=time.monotonic):
        self.gap = gap
        self.clock = clock
        self.last = None

    def ready(self):
        now = self.clock()
        if self.last is None or now - self.last >= self.gap:
            self.last = now
            return True
        return False


RATE = 48000
WIDTH = 2
CHANNELS = 2
FRAME = RATE * WIDTH * CHANNELS // 50


def ms_of(pcm):
    return len(pcm) * 1000 // (RATE * WIDTH * CHANNELS)


class Segmenter:
    def __init__(self, threshold=500, silence_ms=550, min_ms=300, max_ms=30000, preroll_ms=300):
        self.threshold = threshold
        self.silence = silence_ms / 1000
        self.min_bytes = self.ms_to_bytes(min_ms)
        self.max_bytes = self.ms_to_bytes(max_ms)
        self.preroll = self.ms_to_bytes(preroll_ms)
        self.users = {}
        self.tails = {}

    @staticmethod
    def ms_to_bytes(ms):
        return int(RATE * WIDTH * CHANNELS * ms / 1000)

    def feed(self, user_id, name, pcm, now):
        loud = self.loud(pcm)
        state = self.users.get(user_id)
        started = False
        if state is None:
            if not loud:
                if self.preroll:
                    tail = self.tails.setdefault(user_id, bytearray())
                    tail += pcm
                    del tail[:max(0, len(tail) - self.preroll)]
                return False
            tail = self.tails.pop(user_id, bytearray())
            state = self.users[user_id] = {"name": name, "buf": bytearray(tail), "pre": len(tail), "last": now}
            started = True
        state["buf"] += pcm
        if loud:
            state["last"] = now
        return started

    def speaking(self):
        return bool(self.users)

    def loud(self, pcm):
        return audioop.rms(pcm, WIDTH) >= self.threshold

    def poll(self, now):
        done = []
        for user_id, state in list(self.users.items()):
            quiet = now - state["last"] >= self.silence
            if quiet or len(state["buf"]) >= self.max_bytes:
                del self.users[user_id]
                if len(state["buf"]) - state["pre"] >= self.min_bytes:
                    done.append((user_id, state["name"], bytes(state["buf"])))
        return done

    def clear(self):
        self.users.clear()
        self.tails.clear()


URGENT = ("stop", "wait", "hold on", "shut up", "be quiet", "quiet", "listen", "help", "emergency", "urgent")
EMOJI = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U00002B00-\U00002BFF\U0001F1E6-\U0001F1FF️‍⃣]")
NAME = re.compile(r"\b(cinder|sinder|synder|snyder|cinda|sinda|sindar|cindr)\b", re.I)
TAG = re.compile(r"\[(laugh|giggle|sigh|gasp|hmm|aww)(?:s|ing)?\]", re.I)
ACTS = [
    (re.compile(r"\*\s*(?:laughs?|laughing|cackles?)\s*\*", re.I), "[laugh]"),
    (re.compile(r"\*\s*(?:giggles?|giggling|snickers?)\s*\*", re.I), "[giggle]"),
    (re.compile(r"\*\s*sighs?\s*\*", re.I), "[sigh]"),
    (re.compile(r"\*\s*gasps?\s*\*", re.I), "[gasp]"),
    (re.compile(r"\*\s*(?:hmm+|thinks?)\s*\*", re.I), "[hmm]"),
    (re.compile(r"\*\s*aw+\s*\*", re.I), "[aww]"),
    (re.compile(r"\b(?:a?(?:ha){2,}h?|lol+|lmf?ao+|rofl)\b", re.I), "[laugh]"),
    (re.compile(r"\b(?:he){2,}h?\b", re.I), "[giggle]"),
]
SPOKEN_TAGS = 2
STALE_AFTER = 20


def plain(text):
    text = TAG.sub(" ", text)
    text = re.sub(r"[ \t]+([!?.,;:])", r"\1", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def tagged(text):
    for pattern, tag in ACTS:
        text = pattern.sub(" %s " % tag, text)
    text = TAG.sub(lambda m: " [%s] " % m.group(1).lower(), text)
    text = re.sub(r"(\[\w+\])(\s*\1)+", r"\1", text)
    seen = [0]

    def cap(m):
        seen[0] += 1
        return m.group(0) if seen[0] <= SPOKEN_TAGS else " "

    return TAG.sub(cap, text)


def speakable(text, namer=None):
    def mention(m):
        name = namer(int(m.group(1))) if namer else None
        return " %s " % name if name else " "

    text = re.sub(r"<@!?(\d+)>", mention, text)
    text = re.sub(r"<a?:\w+:\d+>|<[#@]&?\d+>", " ", text)
    text = re.sub(r"https?://\S+|www\.\S+", " link ", text)
    text = EMOJI.sub(" ", text)
    text = tagged(text)
    text = re.sub(r"[*_`~|]+", " ", text)
    text = re.sub(r"^\s*[#>]+\s*", "", text, flags=re.M)
    text = re.sub(r"([!?.,;:-])[!?.,;:-]{2,}", r"\1", text)
    text = re.sub(r"\s+([!?.,;:])", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text if re.search(r"\w", text) else ""


def sentences(text, rest=220):
    parts = []
    for bit in re.split(r"(?<=[.!?])\s+", text):
        if not bit.strip():
            continue
        if parts and (len(parts) == 1 and len(parts[0]) < 12 or len(parts) > 1 and len(parts[-1]) + len(bit) < rest):
            parts[-1] += " " + bit
        else:
            parts.append(bit)
    return parts


def urgent(text, name="cinder"):
    low = text.lower()
    return bool(NAME.search(low)) or any(re.search(r"\b%s\b" % w, low) for w in URGENT)


def addressed(text, since_spoke, recent=12):
    return bool(NAME.search(text)) or since_spoke < recent


OUT_RATE = 16000


def to_wav(pcm, pad_ms=250, ceiling=0.7, boost=20.0):
    mono = audioop.tomono(pcm, WIDTH, 0.5, 0.5)
    mono, _ = audioop.ratecv(mono, WIDTH, 1, RATE, OUT_RATE, None)
    peak = audioop.max(mono, WIDTH) if mono else 0
    if peak:
        mono = audioop.mul(mono, WIDTH, min(boost, ceiling * 32767 / peak))
    pad = bytes(OUT_RATE * WIDTH * pad_ms // 1000)
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(WIDTH)
        w.setframerate(OUT_RATE)
        w.writeframes(pad + mono + pad)
    return out.getvalue()


class Tape:
    def __init__(self, folder, keep=8, clock=time.time):
        self.folder = folder
        self.keep = keep
        self.clock = clock

    def save(self, name, wav, text):
        try:
            os.makedirs(self.folder, exist_ok=True)
            stem = "%d-%s" % (int(self.clock() * 1000), re.sub(r"[^\w-]+", "_", name)[:24])
            path = os.path.join(self.folder, stem)
            with open(path + ".wav", "wb") as f:
                f.write(wav)
            with open(path + ".txt", "w") as f:
                f.write(text or "")
            stems = sorted({f.rsplit(".", 1)[0] for f in os.listdir(self.folder) if f.endswith((".wav", ".txt"))})
            for old in stems[:-self.keep]:
                for ext in (".wav", ".txt"):
                    try:
                        os.unlink(os.path.join(self.folder, old + ext))
                    except FileNotFoundError:
                        pass
            return path + ".wav"
        except OSError as err:
            log("couldn't save debug wav: %r" % err)
            return None


def make_tape(env=os.environ):
    if env.get("VOICE_DEBUG") != "1":
        return None
    return Tape(env.get("VOICE_DEBUG_DIR", "/srv/cinder/tmp/voice-debug"))


TURN = contextvars.ContextVar("voice_turn", default=None)


class VoiceManager:
    def __init__(self, tts=None, whisper=None, gpu=None, connector=None, stubborn=0.25, rng=random.random,
                 clock=time.monotonic, segmenter=None, tick=0.1, barge_ms=900, grace_ms=400, gap_ms=300,
                 hold_ms=4000, recent_s=12, tape=None, gap_after_ms=700, short_ms=1200, max_replies=3, window_s=60):
        self.tts = tts
        self.whisper = whisper
        self.gpu = gpu
        self.connector = connector
        self.stubborn = stubborn
        self.rng = rng
        self.clock = clock
        self.segmenter = segmenter or Segmenter(silence_ms=int(float(os.environ.get("VOICE_SILENCE_MS") or 550)))
        self.tick = tick
        self.channel_id = None
        self.link = None
        self.listener = None
        self.talking = False
        self.speak_lock = asyncio.Lock()
        self.stubborn_now = False
        self.task = None
        self.counts = {}
        self.report = Every(5, clock)
        self.barge_ms = barge_ms
        self.grace = grace_ms / 1000
        self.gap = gap_ms / 1000
        self.hold = hold_ms / 1000
        self.recent = recent_s
        self.gap_after = gap_after_ms / 1000
        self.short_ms = short_ms
        self.max_replies = max_replies
        self.window = window_s
        self.replies = []
        self.said = []
        self.last_loud = float("-inf")
        self.voiced = {}
        self.started_at = 0.0
        self.namer = None
        self.crowd = None
        self.tape = tape if tape is not None else make_tape()
        self.last_spoke = float("-inf")
        self.seq = 0
        self.latest = 0
        self.latest_by = {}
        self.ticket = 0
        self.cut = False

    @property
    def connected(self):
        return self.channel_id is not None

    def set_listener(self, callback):
        self.listener = callback

    async def join_vc(self, channel_id):
        if self.connector is None:
            raise VoiceUnavailable("voice isn't wired up")
        if self.connected:
            await self.leave_vc("switching to %s" % channel_id)
        self.counts.clear()
        self.report.last = None
        self.link = await self.connector(channel_id, self.on_pcm)
        self.channel_id = channel_id
        self.task = asyncio.create_task(self.listen_loop())

    async def leave_vc(self, reason="asked"):
        if not self.connected:
            raise VoiceUnavailable("not in a voice channel")
        log("leaving %s (%s)" % (self.channel_id, reason))
        if self.task is not None:
            self.task.cancel()
            self.task = None
        link, self.link, self.channel_id = self.link, None, None
        self.segmenter.clear()
        await link.stop()
        await link.disconnect()

    def on_pcm(self, user_id, name, pcm):
        self.counts[name] = self.counts.get(name, 0) + 1
        now = self.clock()
        if self.segmenter.feed(user_id, name, pcm, now):
            avatar.listening(name)
        if self.segmenter.loud(pcm):
            self.last_loud = now
        if self.talking:
            self.barge(user_id, name, pcm, now)

    def shut_up(self):
        self.cut = True
        asyncio.ensure_future(self.link.stop())

    def barge(self, user_id, name, pcm, now):
        if self.stubborn_now or now - self.started_at < self.grace or not self.segmenter.loud(pcm):
            return
        total, last = self.voiced.get(user_id, (0, now))
        if now - last > self.gap:
            total = 0
        total += len(pcm) * 1000 / (RATE * WIDTH * CHANNELS)
        self.voiced[user_id] = (total, now)
        if total < self.barge_ms:
            return
        self.voiced.clear()
        if self.rng() < self.stubborn:
            self.stubborn_now = True
            log("%s talked over me for %d ms, staying stubborn" % (name, total))
        else:
            log("%s talked over me for %d ms, shutting up" % (name, total))
            self.shut_up()

    def flush_counts(self):
        if not self.counts or not self.report.ready():
            return
        parts = ["%s=%d" % kv for kv in sorted(self.counts.items())]
        dave = getattr(self.link, "dave", None)
        if dave is not None:
            parts.append(dave.summary())
        log("packets", " ".join(parts))
        record_event("packets", counts=dict(self.counts))
        self.counts.clear()

    def humans(self):
        try:
            return self.crowd() if self.crowd else 0
        except Exception:
            return 0

    def stale(self, turn):
        if turn is None:
            return False
        if turn["seq"] < self.latest_by.get(turn["name"], 0):
            return True
        if len({u for s, u in self.said if s > turn["seq"] and u != turn.get("user")}) >= 2:
            return True
        return self.clock() - turn["heard"] > STALE_AFTER

    def busy(self):
        now = self.clock()
        self.replies = [t for t in self.replies if now - t < self.window]
        return len(self.replies) >= self.max_replies

    async def hold_for_quiet(self):
        for _ in range(max(1, int(self.hold / self.tick))):
            if not self.segmenter.speaking() and self.clock() - self.last_loud >= self.gap_after:
                return
            await asyncio.sleep(self.tick)

    async def speak(self, text):
        if not self.connected:
            raise VoiceUnavailable("not in a voice channel")
        if self.tts is None:
            raise VoiceUnavailable("no tts service")
        turn = TURN.get()
        if turn is not None:
            turn["asked"] = self.clock()
        parts = sentences(speakable(text, self.namer))
        if not parts:
            log("nothing speakable, skipping")
            return
        self.ticket += 1
        mine = self.ticket
        async with self.speak_lock:
            if mine != self.ticket:
                log("a newer reply is waiting, dropping this one")
                return
            if self.stale(turn):
                log("reply to %s is stale, someone said something newer" % turn["name"])
                return
            await self.hold_for_quiet()
            if self.stale(turn):
                log("reply to %s went stale while waiting" % turn["name"])
                return
            if self.gpu is not None:
                await self.gpu.ensure("tts")
            self.cut = False
            log("tts start, %d chars in %d parts" % (sum(map(len, parts)), len(parts)))
            pending = asyncio.ensure_future(self.tts.speak(parts[0]))
            try:
                for i in range(len(parts)):
                    wav = await pending
                    pending = asyncio.ensure_future(self.tts.speak(parts[i + 1])) if i + 1 < len(parts) else None
                    if i == 0:
                        log("tts done, %d bytes" % len(wav))
                        self.timing(turn)
                        self.replies.append(self.clock())
                    if self.cut or not self.connected:
                        break
                    avatar.speaking(wav, parts[i])
                    await self.play(wav)
                    if self.cut:
                        break
            finally:
                if pending is not None:
                    pending.cancel()
                self.last_spoke = self.clock()
                avatar.done()

    def timing(self, turn):
        if turn is None:
            return
        now = self.clock()
        record_event("turn", name=turn["name"], cut=turn["cut"] - turn["end"], whisper=turn["heard"] - turn["cut"],
                     brain=turn.get("asked", now) - turn["heard"], tts=now - turn.get("asked", now), total=now - turn["end"])
        log("turn %s: speech end->cut %.2fs, whisper %.2fs, brain %.2fs, tts %.2fs, total %.2fs" % (
            turn["name"], turn["cut"] - turn["end"], turn["heard"] - turn["cut"],
            turn.get("asked", now) - turn["heard"], now - turn.get("asked", now), now - turn["end"]))

    async def play(self, wav):
        fd, path = tempfile.mkstemp(suffix=".wav")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(wav)
            self.talking = True
            self.stubborn_now = False
            self.voiced.clear()
            self.started_at = self.clock()
            self.last_spoke = self.started_at
            log("playing")
            await self.link.play(path)
            log("done playing")
        finally:
            self.talking = False
            self.stubborn_now = False
            os.unlink(path)

    async def handle(self, user_id, name, pcm, end=None):
        if self.whisper is None or self.listener is None:
            return
        cut = self.clock()
        if self.gpu is not None:
            await self.gpu.ensure("whisper")
        wav = to_wav(pcm)
        text = await self.whisper.transcribe(wav)
        heard = self.clock()
        log("whisper heard %s: %r (%.2fs)" % (name, text, heard - cut))
        record_event("heard", text, name=name, ms=len(pcm) * 1000 // (RATE * WIDTH * CHANNELS), whisper_ms=int((heard - cut) * 1000))
        if self.tape:
            self.tape.save(name, wav, text)
        if not text:
            return
        if self.talking and urgent(text):
            log("%s said something urgent, shutting up" % name)
            self.cut = True
            await self.link.stop()
        named = bool(NAME.search(text))
        directed = addressed(text, heard - self.last_spoke, self.recent)
        quiet = not named and (ms_of(pcm) < self.short_ms or self.busy())
        if quiet:
            directed = False
        small = 0 < self.humans() <= 2
        self.seq += 1
        self.said = self.said[-20:] + [(self.seq, user_id)]
        turn = {"seq": self.seq, "name": name, "user": user_id, "end": cut if end is None else end, "cut": cut, "heard": heard}
        if directed:
            self.latest = self.seq
            self.latest_by[name] = self.seq
        TURN.set(turn)
        await self.listener(user_id, name, text, directed, small=small, quiet=quiet)

    async def listen_loop(self):
        while self.connected:
            await asyncio.sleep(self.tick)
            self.flush_counts()
            now = self.clock()
            for user_id, name, pcm in self.segmenter.poll(now):
                log("utterance from %s, %d ms" % (name, ms_of(pcm)))
                asyncio.create_task(self.safe_handle(user_id, name, pcm, now - self.segmenter.silence))

    async def safe_handle(self, user_id, name, pcm, end=None):
        try:
            await self.handle(user_id, name, pcm, end)
        except Exception as err:
            log("utterance failed: %r" % err)


SILENCE = b"\xf8\xff\xfe"


MARKER = b"\xfa\xfa"


def unpad(payload):
    count = payload[-1] if payload else 0
    if 0 < count <= len(payload):
        return payload[:-count]
    return payload


class Dave:
    def __init__(self, conn, ids, audio, clock=time.monotonic, debug=False):
        self.conn = conn
        self.ids = ids
        self.audio = audio
        self.ok = 0
        self.plain = 0
        self.failed = 0
        self.bad_opus = 0
        self.unpadded = 0
        self.raw = 0
        self.raw_small = 0
        self.per_user = {}
        self.debug = debug
        self.samples = 0
        self.warn = Every(5, clock)
        self.opus_warn = Every(5, clock)
        self.was_ready = False

    def summary(self):
        session = self.conn.dave_session
        status = getattr(getattr(session, "status", None), "name", None)
        ops = ",".join("%d:%d" % kv for kv in sorted(ops_seen.items())) or "none"
        users = ",".join("%s:%d" % kv for kv in sorted(self.per_user.items())) or "none"
        return ("dave v%s ready=%s status=%s epoch=%s pending=%d ops=%s ok=%d plain=%d failed=%d bad_opus=%d "
                "unpadded=%d raw=%d raw_small=%d failed_by_user=%s") % (
            self.conn.dave_protocol_version, bool(session and session.ready), status,
            getattr(session, "epoch", None), len(getattr(self.conn, "dave_pending_transitions", {}) or {}),
            ops, self.ok, self.plain, self.failed, self.bad_opus, self.unpadded, self.raw, self.raw_small, users)

    def opus_failed(self, err):
        self.bad_opus += 1
        if self.opus_warn.ready():
            log("opus decode failed (%d so far): %r" % (self.bad_opus, err))

    def fail(self, why, user_id=None):
        self.failed += 1
        if user_id is not None:
            self.per_user[user_id] = self.per_user.get(user_id, 0) + 1
        if self.warn.ready():
            log("dave decrypt failed (%d so far): %s" % (self.failed, why))
        return SILENCE

    def sample(self, packet, payload):
        if not self.debug or self.samples >= 20:
            return
        self.samples += 1
        log("raw frame ssrc=%s len=%d pad=%s ext=%s head=%s tail=%s" % (
            getattr(packet, "ssrc", packet), len(payload), getattr(packet, "padding", None),
            getattr(packet, "extended", None), payload[:4].hex(), payload[-4:].hex()))

    def __call__(self, packet, payload):
        ssrc = getattr(packet, "ssrc", packet)
        session = self.conn.dave_session
        if payload == SILENCE or not self.conn.dave_protocol_version:
            self.plain += 1
            return payload
        if session is None or not session.ready:
            return self.fail("session not ready yet")
        if not self.was_ready:
            self.was_ready = True
            log("dave ready, decrypting")
        user_id = self.ids.get(ssrc)
        if user_id is None:
            return self.fail("no user for ssrc %s" % ssrc)
        if getattr(packet, "padding", False) and not payload.endswith(MARKER):
            trimmed = unpad(payload)
            if trimmed.endswith(MARKER):
                self.unpadded += 1
                payload = trimmed
        if not payload.endswith(MARKER):
            self.raw += 1
            if len(payload) <= 8:
                self.raw_small += 1
            self.sample(packet, payload)
            return payload
        try:
            out = session.decrypt(user_id, self.audio, payload)
        except Exception as err:
            return self.fail(repr(err), user_id)
        self.ok += 1
        return out


QUIET_FRAME = bytes(3840)


def guard_decode(cls, hook):
    cls.cinder_hook = hook
    if getattr(cls, "cinder_guarded", False):
        return
    inner = cls._decode_packet

    def decode(self, packet):
        try:
            return inner(self, packet)
        except Exception as err:
            cls.cinder_hook(err)
            return packet, QUIET_FRAME

    cls._decode_packet = decode
    cls.cinder_guarded = True


def patch_dave(client, dave):
    decryptor = client._reader.decryptor
    inner = decryptor.decrypt_rtp
    decryptor.decrypt_rtp = lambda packet: dave(packet, inner(packet))


class DiscordLink:
    def __init__(self, client, loop, dave=None):
        self.client = client
        self.loop = loop
        self.dave = dave

    async def play(self, path):
        import discord

        done = self.loop.create_future()

        def after(err):
            if err:
                log("playback error: %r" % err)
            self.loop.call_soon_threadsafe(lambda: done.done() or done.set_result(err))

        self.client.play(discord.FFmpegPCMAudio(path), after=after)
        await done

    async def stop(self):
        if self.client.is_playing():
            self.client.stop_playing()

    async def disconnect(self):
        if self.client.is_listening():
            self.client.stop_listening()
        await self.client.disconnect()


async def shutdown_voice(voice, timeout=5):
    if not voice.connected:
        return
    try:
        await asyncio.wait_for(voice.leave_vc("shutting down"), timeout)
    except Exception as err:
        log("leave on shutdown failed: %r" % err)


async def drop_stale_voice(guild, voice):
    me = guild.me if guild else None
    state = getattr(me, "voice", None)
    if not state or not state.channel or guild.voice_client is not None or voice.connected:
        return False
    log("stale voice state in %s, leaving" % state.channel.name)
    await guild.change_voice_state(channel=None)
    return True


def discord_connector(bot):
    async def connect(channel_id, on_pcm):
        import davey
        from discord.ext import voice_recv
        from discord.ext.voice_recv.opus import PacketDecoder
        from discord.gateway import DiscordVoiceWebSocket

        count_dave_ops(DiscordVoiceWebSocket)

        channel = bot.get_channel(channel_id) or await bot.fetch_channel(channel_id)
        loop = asyncio.get_running_loop()
        client = await channel.connect(cls=voice_recv.VoiceRecvClient)
        conn = client._connection
        strangers = Every(10)

        def got(user, data):
            if user is None:
                if strangers.ready():
                    log("audio from an ssrc with no user yet")
                return
            if user.bot or not data.pcm:
                return
            loop.call_soon_threadsafe(on_pcm, user.id, user.display_name, data.pcm)

        def stopped(err):
            log("stopped listening: %r" % err)

        dave = Dave(conn, client._ssrc_to_id, davey.MediaType.audio, debug=os.environ.get("VOICE_DEBUG") == "1")
        guard_decode(PacketDecoder, dave.opus_failed)
        client.listen(voice_recv.BasicSink(got), after=stopped)
        patch_dave(client, dave)
        session = conn.dave_session
        log("joined %s (%s), dave %s, ready %s, mode %s, davey %s" % (
            channel.name, channel_id, conn.dave_protocol_version or "off",
            bool(session and session.ready), client.mode, davey.__version__))
        if not davey.__version__.startswith("0.1."):
            log("davey %s needs prepare/execute_transition that discord.py 2.7 never calls, dave will never get ready, pin davey 0.1.x" % davey.__version__)
        return DiscordLink(client, loop, dave)

    return connect
