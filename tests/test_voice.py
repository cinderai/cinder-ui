import asyncio
import struct

import io
import logging

import wave

from voice import count_dave_ops, debug_logging, drop_stale_voice, shutdown_voice, speakable, urgent, QUIET_FRAME, SILENCE, Dave, Segmenter, VoiceManager, guard_decode, patch_dave, to_wav, addressed, plain, sentences, unpad, Tape, make_tape, TURN

MAGIC = b"\xfa\xfa"

LOUD = struct.pack("<h", 3000) * 1920
QUIET = struct.pack("<h", 0) * 1920


class FakeLink:
    def __init__(self):
        self.played = []
        self.stops = 0
        self.gone = False
        self.release = asyncio.Event()

    async def play(self, path):
        self.played.append(open(path, "rb").read())
        await self.release.wait()

    async def stop(self):
        self.stops += 1
        self.release.set()

    async def disconnect(self):
        self.gone = True


class FakeTTS:
    async def speak(self, text):
        return b"wav:" + text.encode()


class FakeWhisper:
    def __init__(self, text="hi cinder"):
        self.text = text
        self.got = []

    async def transcribe(self, wav):
        self.got.append(wav)
        return self.text


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def make(rng=lambda: 0.9, whisper=None):
    link = FakeLink()
    clock = Clock()

    async def connector(channel_id, on_pcm):
        link.on_pcm = on_pcm
        return link

    vm = VoiceManager(tts=FakeTTS(), whisper=whisper, connector=connector, rng=rng, clock=clock, tick=0.01, tape=False)
    return vm, link, clock


def test_segmenter_cuts_after_silence():
    seg = Segmenter(min_ms=100)
    assert seg.feed(1, "mia", LOUD * 10, 0.0) is True
    assert seg.feed(1, "mia", LOUD * 10, 0.2) is False
    assert seg.poll(0.5) == []
    out = seg.poll(1.0)
    assert len(out) == 1 and out[0][0] == 1 and out[0][1] == "mia"
    assert not seg.speaking()


def test_segmenter_ignores_quiet_and_blips():
    seg = Segmenter(min_ms=300)
    assert seg.feed(1, "mia", QUIET * 50, 0.0) is False
    seg.feed(1, "mia", LOUD, 0.0)
    assert seg.poll(1.0) == []


def test_to_wav_is_mono_wav():
    data = to_wav(LOUD)
    assert data[:4] == b"RIFF"


def test_join_leave():
    asyncio.run(join_leave_body())


async def join_leave_body():
    vm, link, _ = make()
    await vm.join_vc(5)
    assert vm.connected and vm.channel_id == 5
    await vm.leave_vc()
    assert not vm.connected and link.gone


def test_speak_plays_tts():
    asyncio.run(speak_plays_tts_body())


async def speak_plays_tts_body():
    vm, link, _ = make()
    await vm.join_vc(5)
    task = asyncio.create_task(vm.speak("hello"))
    await asyncio.sleep(0.05)
    assert link.played == [b"wav:hello"] and vm.talking
    link.release.set()
    await task
    assert not vm.talking
    await vm.leave_vc()


def talk(link, clock, user_id, name, ms, start=0.5, frame=LOUD):
    clock.t = start
    for _ in range(ms // 20):
        clock.t += 0.02
        link.on_pcm(user_id, name, frame)


def test_barge_in_stops_playback():
    asyncio.run(barge_in_stops_playback_body())


async def barge_in_stops_playback_body():
    vm, link, clock = make(rng=lambda: 0.9)
    await vm.join_vc(5)
    task = asyncio.create_task(vm.speak("hello"))
    await asyncio.sleep(0.05)
    talk(link, clock, 2, "bo", 1000)
    await asyncio.wait_for(task, 1)
    assert link.stops == 1
    await vm.leave_vc()


def test_short_blips_dont_interrupt():
    asyncio.run(short_blips_body())


async def short_blips_body():
    vm, link, clock = make(rng=lambda: 0.9)
    await vm.join_vc(5)
    task = asyncio.create_task(vm.speak("hello"))
    await asyncio.sleep(0.05)
    talk(link, clock, 2, "bo", 300)
    talk(link, clock, 2, "bo", 300, start=2.0)
    talk(link, clock, 2, "bo", 300, start=4.0)
    talk(link, clock, 3, "mia", 2000, start=0.0, frame=QUIET)
    await asyncio.sleep(0.05)
    assert link.stops == 0 and vm.talking
    link.release.set()
    await task
    await vm.leave_vc()


def test_grace_period_ignores_early_speech():
    asyncio.run(grace_body())


async def grace_body():
    vm, link, clock = make(rng=lambda: 0.9)
    await vm.join_vc(5)
    vm.barge_ms = 300
    task = asyncio.create_task(vm.speak("hello"))
    await asyncio.sleep(0.05)
    talk(link, clock, 2, "bo", 380, start=0.0)
    await asyncio.sleep(0.05)
    assert link.stops == 0
    link.release.set()
    await task
    await vm.leave_vc()


def test_stubborn_keeps_talking():
    asyncio.run(stubborn_keeps_talking_body())


async def stubborn_keeps_talking_body():
    vm, link, clock = make(rng=lambda: 0.0)
    await vm.join_vc(5)
    task = asyncio.create_task(vm.speak("hello"))
    await asyncio.sleep(0.05)
    talk(link, clock, 2, "bo", 3000)
    await asyncio.sleep(0.05)
    assert link.stops == 0 and vm.talking and vm.stubborn_now
    link.release.set()
    await task
    await vm.leave_vc()


def test_urgent_words_beat_stubborn():
    asyncio.run(urgent_body())


async def urgent_body():
    whisper = FakeWhisper("cinder wait")
    vm, link, clock = make(rng=lambda: 0.0, whisper=whisper)

    async def listener(user_id, name, text, directed, **kw):
        pass

    vm.set_listener(listener)
    await vm.join_vc(5)
    task = asyncio.create_task(vm.speak("hello"))
    await asyncio.sleep(0.05)
    talk(link, clock, 2, "bo", 1000)
    clock.t = 5.0
    await asyncio.wait_for(task, 1)
    assert link.stops == 1
    await vm.leave_vc()


def test_urgent():
    assert urgent("hey Cinder what")
    assert urgent("wait wait")
    assert not urgent("i like waiting rooms")
    assert not urgent("nice weather")


def test_speakable():
    names = {5: "Mia"}.get
    assert speakable("**hi** <@5> look https://x.com/a 😀!!!!", names) == "hi Mia look link!"
    assert speakable("hey <@!9> `code` ~~no~~", names) == "hey code no"
    assert speakable("😀🔥 <:pog:123>") == ""
    assert speakable("> quote\n# head") == "quote head"


def test_speak_skips_empty():
    asyncio.run(speak_skips_empty_body())


async def speak_skips_empty_body():
    vm, link, _ = make()
    await vm.join_vc(5)
    await vm.speak("😀 **")
    assert link.played == []
    await vm.leave_vc()


def test_speak_cleans_text():
    asyncio.run(speak_cleans_body())


async def speak_cleans_body():
    vm, link, _ = make()
    vm.namer = {5: "Mia"}.get
    await vm.join_vc(5)
    task = asyncio.create_task(vm.speak("hi <@5> 😀"))
    await asyncio.sleep(0.05)
    link.release.set()
    await task
    assert link.played == [b"wav:hi Mia"]
    await vm.leave_vc()


def test_shutdown_voice_leaves():
    asyncio.run(shutdown_body())


async def shutdown_body():
    vm, link, _ = make()
    await vm.join_vc(5)
    await shutdown_voice(vm)
    assert not vm.connected and link.gone
    await shutdown_voice(vm)


def test_drop_stale_voice():
    asyncio.run(drop_stale_body())


async def drop_stale_body():
    class Chan:
        name = "general"

    class State:
        channel = Chan()

    class Me:
        voice = State()

    class Guild:
        me = Me()
        voice_client = None
        changed = []

        async def change_voice_state(self, channel):
            self.changed.append(channel)

    vm, _, _ = make()
    guild = Guild()
    assert await drop_stale_voice(guild, vm) is True
    assert guild.changed == [None]
    guild.voice_client = object()
    assert await drop_stale_voice(guild, vm) is False
    guild.voice_client = None
    Me.voice = None
    assert await drop_stale_voice(guild, vm) is False


def test_utterance_reaches_listener():
    asyncio.run(utterance_reaches_listener_body())


async def utterance_reaches_listener_body():
    whisper = FakeWhisper()
    vm, link, clock = make(whisper=whisper)
    heard = []

    async def listener(user_id, name, text, directed, **kw):
        heard.append((user_id, name, text, directed))

    vm.set_listener(listener)
    await vm.join_vc(5)
    link.on_pcm(3, "mia", LOUD * 20)
    clock.t = 1.0
    await asyncio.sleep(0.1)
    assert heard == [(3, "mia", "hi cinder", True)]
    await vm.leave_vc()


class FakeSession:
    def __init__(self, ready=True, boom=False):
        self.ready = ready
        self.boom = boom
        self.calls = []

    def decrypt(self, user_id, media, payload):
        self.calls.append((user_id, media, payload))
        if self.boom:
            raise ValueError("bad tag")
        return b"opus"


class FakeConn:
    def __init__(self, session=None, version=1):
        self.dave_session = session
        self.dave_protocol_version = version


def test_dave_passthrough_without_session():
    dave = Dave(FakeConn(None, 0), {7: 3}, "audio")
    assert dave(7, b"plain") == b"plain"
    assert dave.plain == 1 and dave.failed == 0


def test_dave_decrypts_when_ready(capsys):
    session = FakeSession()
    dave = Dave(FakeConn(session), {7: 3}, "audio")
    assert dave(7, b"secret" + MAGIC) == b"opus"
    assert session.calls == [(3, "audio", b"secret" + MAGIC)]
    assert dave.ok == 1
    assert "dave ready" in capsys.readouterr().out


def test_dave_leaves_silence_alone():
    session = FakeSession()
    dave = Dave(FakeConn(session), {7: 3}, "audio")
    assert dave(7, SILENCE) == SILENCE
    assert session.calls == []


def test_dave_failure_is_counted_and_silenced(capsys):
    clock = Clock()
    dave = Dave(FakeConn(FakeSession(boom=True)), {7: 3}, "audio", clock=clock)
    assert dave(7, b"x" + MAGIC) == SILENCE
    assert dave(7, b"x" + MAGIC) == SILENCE
    assert dave(9, b"x" + MAGIC) == SILENCE
    assert dave.failed == 3
    out = capsys.readouterr().out
    assert out.count("dave decrypt failed") == 1 and "bad tag" in out


def test_dave_not_ready_drops_everything_but_silence():
    dave = Dave(FakeConn(FakeSession(ready=False)), {7: 3}, "audio")
    assert dave(7, b"x" + MAGIC) == SILENCE
    assert dave(7, b"looks plain") == SILENCE
    assert dave(7, SILENCE) == SILENCE
    assert dave.failed == 2 and dave.plain == 1


def test_dave_negotiated_without_session_drops():
    dave = Dave(FakeConn(None, 1), {7: 3}, "audio")
    assert dave(7, b"x") == SILENCE
    assert dave.failed == 1


def test_dave_ready_transition_starts_decrypting(capsys):
    session = FakeSession(ready=False)
    dave = Dave(FakeConn(session), {7: 3}, "audio")
    assert dave(7, b"x" + MAGIC) == SILENCE
    session.ready = True
    assert dave(7, b"x" + MAGIC) == b"opus"
    assert dave.ok == 1 and dave.failed == 1
    assert "dave ready, decrypting" in capsys.readouterr().out


def test_decode_error_survives(capsys):
    class Decoder:
        def _decode_packet(self, packet):
            if packet == "bad":
                raise ValueError("corrupted stream")
            return packet, b"pcm"

    dave = Dave(FakeConn(None, 0), {}, "audio")
    guard_decode(Decoder, dave.opus_failed)
    guard_decode(Decoder, dave.opus_failed)
    assert Decoder()._decode_packet("good") == ("good", b"pcm")
    assert Decoder()._decode_packet("bad") == ("bad", QUIET_FRAME)
    assert Decoder()._decode_packet("bad") == ("bad", QUIET_FRAME)
    assert dave.bad_opus == 2
    assert "bad_opus=2" in dave.summary()
    assert capsys.readouterr().out.count("opus decode failed") == 1


def test_rejoin_resets_counts():
    asyncio.run(rejoin_resets_counts_body())


async def rejoin_resets_counts_body():
    vm, link, _ = make()
    await vm.join_vc(5)
    link.on_pcm(3, "mia", QUIET)
    assert vm.counts == {"mia": 1}
    await vm.join_vc(6)
    assert vm.counts == {}
    await vm.leave_vc()


def test_patch_dave_wraps_transport_decrypt():
    class Packet:
        ssrc = 7

    class Decryptor:
        def decrypt_rtp(self, packet):
            return b"secret" + MAGIC

    class Reader:
        decryptor = Decryptor()

    class Client:
        _reader = Reader()

    client = Client()
    patch_dave(client, Dave(FakeConn(FakeSession()), {7: 3}, "audio"))
    assert client._reader.decryptor.decrypt_rtp(Packet()) == b"opus"


def test_logs_voice_path(capsys):
    asyncio.run(logs_voice_path_body())
    out = capsys.readouterr().out
    for bit in ("packets mia=", "utterance from mia", "whisper heard mia: 'hi cinder'",
                "tts start", "tts done", "playing", "bo talked over me for 900 ms, shutting up",
                "done playing", "leaving 5 (test)"):
        assert bit in out, bit


async def logs_voice_path_body():
    whisper = FakeWhisper()
    vm, link, clock = make(whisper=whisper)

    async def listener(user_id, name, text, directed, **kw):
        pass

    vm.set_listener(listener)
    await vm.join_vc(5)
    link.on_pcm(3, "mia", LOUD * 20)
    clock.t = 1.0
    await asyncio.sleep(0.1)
    task = asyncio.create_task(vm.speak("hello"))
    await asyncio.sleep(0.05)
    talk(link, clock, 2, "bo", 1000, start=clock.t + 0.5)
    await asyncio.wait_for(task, 1)
    await vm.leave_vc("test")


def test_debug_logging_off_by_default():
    assert debug_logging({}) is False


def test_debug_logging_hides_secrets():
    out = io.StringIO()
    assert debug_logging({"VOICE_DEBUG": "1"}, out) is True
    logger = logging.getLogger("discord.gateway")
    logger.debug("frame op 4 secret_key [1, 2]")
    logger.debug("MLS commit processed")
    text = out.getvalue()
    assert "MLS commit processed" in text and "secret_key" not in text
    for name in ("discord.gateway", "discord.voice_state", "discord.ext.voice_recv.gateway"):
        logging.getLogger(name).handlers.clear()
        logging.getLogger(name).propagate = True
        logging.getLogger(name).setLevel(logging.NOTSET)


def test_count_dave_ops():
    asyncio.run(count_dave_ops_body())


async def count_dave_ops_body():
    got = []

    class Ws:
        async def received_message(self, msg):
            got.append(msg["op"])

        async def received_binary_message(self, msg):
            got.append(msg[2])

    seen = {}
    count_dave_ops(Ws, seen)
    count_dave_ops(Ws, seen)
    ws = Ws()
    await ws.received_message({"op": 2})
    await ws.received_message({"op": 24})
    await ws.received_binary_message(bytes([0, 1, 29, 9]))
    await ws.received_binary_message(bytes([0, 2, 29]))
    assert seen == {24: 1, 29: 2}
    assert got == [2, 24, 29, 29]


def test_summary_shows_session_state():
    class Status:
        name = "pending"

    session = FakeSession(ready=False)
    session.status = Status()
    session.epoch = 3
    conn = FakeConn(session)
    conn.dave_pending_transitions = {5: 1}
    line = Dave(conn, {}, "audio").summary()
    assert "v1 ready=False status=pending epoch=3 pending=1" in line


class Packet:
    def __init__(self, ssrc=7, padding=False):
        self.ssrc = ssrc
        self.padding = padding


def test_dave_strips_rtp_padding():
    session = FakeSession()
    dave = Dave(FakeConn(session), {7: 3}, "audio")
    assert dave(Packet(padding=True), b"secret" + MAGIC + b"\0\0\3") == b"opus"
    assert session.calls == [(3, "audio", b"secret" + MAGIC)]
    assert dave.unpadded == 1 and dave.failed == 0


def test_dave_passes_unencrypted_frames():
    session = FakeSession()
    dave = Dave(FakeConn(session), {7: 3}, "audio")
    assert dave(Packet(), b"\x78" + b"o" * 60) == b"\x78" + b"o" * 60
    assert dave(Packet(), b"\x78\x01") == b"\x78\x01"
    assert session.calls == [] and dave.raw == 2 and dave.raw_small == 1
    assert "raw=2 raw_small=1" in dave.summary()


def test_dave_counts_failures_per_user():
    dave = Dave(FakeConn(FakeSession(boom=True)), {7: 3, 8: 4}, "audio")
    dave(Packet(7), b"x" + MAGIC)
    dave(Packet(7), b"x" + MAGIC)
    dave(Packet(8), b"x" + MAGIC)
    assert "failed_by_user=3:2,4:1" in dave.summary()


def test_dave_debug_samples_raw_frames(capsys):
    dave = Dave(FakeConn(FakeSession()), {7: 3}, "audio", debug=True)
    dave(Packet(padding=True), b"\x78abc")
    assert "raw frame ssrc=7 len=4 pad=True" in capsys.readouterr().out


def test_unpad():
    assert unpad(b"abc\0\2") == b"abc"
    assert unpad(b"abc\0") == b"abc\0"
    assert unpad(b"ab\x09") == b"ab\x09"


def test_segmenter_keeps_a_bit_before_the_start():
    seg = Segmenter(min_ms=20, preroll_ms=40)
    for _ in range(5):
        seg.feed(1, "mia", QUIET, 0.0)
    seg.feed(1, "mia", LOUD, 0.0)
    out = seg.poll(5.0)
    assert len(out[0][2]) == len(QUIET) * 2 + len(LOUD)


def test_segmenter_blip_after_preroll_still_dropped():
    seg = Segmenter(min_ms=300, preroll_ms=300)
    seg.feed(1, "mia", QUIET * 50, 0.0)
    seg.feed(1, "mia", LOUD, 0.0)
    assert seg.poll(5.0) == []


def test_to_wav_is_16k_normalised_and_padded():
    quiet_talk = struct.pack("<h", 300) * 1920 * 10
    with wave.open(io.BytesIO(to_wav(quiet_talk))) as w:
        assert (w.getframerate(), w.getnchannels()) == (16000, 1)
        frames = w.readframes(w.getnframes())
    samples = struct.unpack("<%dh" % (len(frames) // 2), frames)
    assert max(samples) >= 6000
    assert samples[:100] == (0,) * 100
    assert len(samples) == 4000 * 2 + 3200


def test_tape_keeps_last_few(tmp_path):
    t = [1.0]
    tape = Tape(str(tmp_path / "dbg"), keep=2, clock=lambda: t[0])
    for i in range(4):
        t[0] = 1.0 + i
        tape.save("m/ia", b"RIFF", "hi %d" % i)
    names = sorted(p.name for p in (tmp_path / "dbg").iterdir())
    assert names == ["3000-m_ia.txt", "3000-m_ia.wav", "4000-m_ia.txt", "4000-m_ia.wav"]
    assert (tmp_path / "dbg" / "4000-m_ia.txt").read_text() == "hi 3"


def test_make_tape_only_with_debug():
    assert make_tape({}) is None
    assert make_tape({"VOICE_DEBUG": "1", "VOICE_DEBUG_DIR": "/x"}).folder == "/x"


def test_addressed():
    assert addressed("hey sinder you there", 999)
    assert addressed("what time is it", 10)
    assert not addressed("what time is it", 13)


def test_tags_stay_out_of_chat_and_turn_into_spoken_tags():
    assert plain("lmao no [laugh] way [Giggle].") == "lmao no way."
    assert speakable("*laughs* ok haha fine") == "[laugh] ok [laugh] fine"
    assert speakable("hehe [laugh][laugh] [sigh] [gasp] wow") == "[giggle] [laugh] wow"
    assert speakable("[laugh]") == "[laugh]"


def test_sentences_send_a_short_first_part():
    assert sentences("Yeah. I think so. It was fine. Anyway.") == ["Yeah. I think so.", "It was fine. Anyway."]
    assert sentences("No way that happened, really? Ok.") == ["No way that happened, really?", "Ok."]
    long = "Okay listen to me. " + "word " * 60 + "end. More stuff here."
    assert len(sentences(long)) == 3


async def joined(**kw):
    vm, link, clock = make(**kw)
    await vm.join_vc(5)
    return vm, link, clock


def test_who_gets_an_answer():
    asyncio.run(who_body())


async def who_body():
    whisper = FakeWhisper("what time is it")
    vm, link, clock = await joined(whisper=whisper)
    heard = []

    async def listener(user_id, name, text, directed, small=False, quiet=False):
        heard.append((directed, small, quiet))

    vm.set_listener(listener)
    long = LOUD * 80
    vm.crowd = lambda: 2
    await vm.handle(3, "mia", long)
    vm.crowd = lambda: 5
    vm.last_spoke = clock.t - 5
    await vm.handle(3, "mia", long)
    vm.last_spoke = clock.t - 20
    await vm.handle(3, "mia", long)
    await vm.handle(3, "mia", LOUD * 20)
    whisper.text = "cinder?"
    await vm.handle(3, "mia", LOUD * 20)
    whisper.text = ""
    await vm.handle(3, "mia", long)
    assert heard == [(False, True, False), (True, False, False), (False, False, False), (False, False, True), (True, False, False)]
    await vm.leave_vc()


def test_three_replies_a_minute_unless_named():
    asyncio.run(busy_body())


async def busy_body():
    whisper = FakeWhisper("so anyway what now")
    vm, link, clock = await joined(whisper=whisper)
    heard = []

    async def listener(user_id, name, text, directed, small=False, quiet=False):
        heard.append((directed, quiet))

    vm.set_listener(listener)
    vm.replies = [clock.t - 50, clock.t - 30, clock.t - 1]
    vm.last_spoke = clock.t - 1
    await vm.handle(3, "mia", LOUD * 80)
    whisper.text = "cinder what now"
    await vm.handle(3, "mia", LOUD * 80)
    clock.t += 15
    whisper.text = "so anyway what now"
    await vm.handle(3, "mia", LOUD * 80)
    assert heard == [(False, True), (True, False), (False, False)]
    await vm.leave_vc()


def test_reply_dropped_when_two_others_talked(capsys):
    asyncio.run(two_others_body())
    assert "is stale" in capsys.readouterr().out


async def two_others_body():
    vm, link, clock = await joined()
    turn = {"seq": 1, "name": "mia", "user": 3, "end": 0, "cut": 0, "heard": 0}
    vm.said = [(1, 3), (2, 4), (3, 3)]
    assert not vm.stale(turn)
    vm.said.append((4, 5))
    TURN.set(turn)
    await vm.speak("late answer")
    assert link.played == []
    await vm.leave_vc()


def test_stale_reply_is_dropped(capsys):
    asyncio.run(stale_body())
    assert "is stale" in capsys.readouterr().out


async def stale_body():
    vm, link, clock = await joined()
    vm.latest = 2
    vm.latest_by = {"mia": 2}
    TURN.set({"seq": 1, "name": "mia", "end": 0, "cut": 0, "heard": 0})
    await vm.speak("old answer")
    assert link.played == []
    TURN.set({"seq": 2, "name": "mia", "end": 0, "cut": 0, "heard": 0})
    task = asyncio.create_task(vm.speak("new answer"))
    await asyncio.sleep(0.05)
    link.release.set()
    await task
    assert link.played == [b"wav:new answer"]
    await vm.leave_vc()


def test_only_one_reply_waits():
    asyncio.run(one_waits_body())


async def one_waits_body():
    vm, link, clock = await joined()
    first = asyncio.create_task(vm.speak("one"))
    await asyncio.sleep(0.02)
    second = asyncio.create_task(vm.speak("two"))
    third = asyncio.create_task(vm.speak("three"))
    await asyncio.sleep(0.02)
    link.release.set()
    await asyncio.wait_for(asyncio.gather(first, second, third), 1)
    assert link.played == [b"wav:one", b"wav:three"]
    await vm.leave_vc()


def test_waits_while_someone_talks():
    asyncio.run(waits_body())


async def waits_body():
    vm, link, clock = await joined()
    link.on_pcm(3, "mia", LOUD)
    task = asyncio.create_task(vm.speak("hi"))
    await asyncio.sleep(0.05)
    assert link.played == []
    vm.segmenter.users.clear()
    await asyncio.sleep(0.05)
    assert link.played == []
    clock.t += 0.8
    await asyncio.sleep(0.05)
    assert link.played == [b"wav:hi"]
    link.release.set()
    await task
    await vm.leave_vc()


def test_parts_play_in_order_and_barge_cuts_the_rest(capsys):
    asyncio.run(parts_body())
    out = capsys.readouterr().out
    assert "turn mia:" in out and "total" in out


async def parts_body():
    vm, link, clock = await joined()
    link.release.set()
    TURN.set({"seq": 0, "name": "mia", "end": 0.0, "cut": 0.5, "heard": 1.0})
    await vm.speak("Sure thing. I can do that. Give me a sec.")
    assert link.played == [b"wav:Sure thing. I can do that.", b"wav:Give me a sec."]
    link.played.clear()
    link.release.clear()
    TURN.set(None)
    task = asyncio.create_task(vm.speak("Sure thing. I can do that. Give me a sec."))
    await asyncio.sleep(0.05)
    talk(link, clock, 2, "bo", 1000, start=clock.t + 0.5)
    await asyncio.wait_for(task, 1)
    assert link.played == [b"wav:Sure thing. I can do that."]
    await vm.leave_vc()


def test_debug_tape_saves_utterances(tmp_path):
    asyncio.run(tape_body(tmp_path))


async def tape_body(tmp_path):
    vm, link, clock = await joined(whisper=FakeWhisper())

    async def listener(*a, **kw):
        pass

    vm.set_listener(listener)
    vm.tape = Tape(str(tmp_path))
    await vm.handle(3, "mia", LOUD * 20)
    assert sorted(p.suffix for p in tmp_path.iterdir()) == [".txt", ".wav"]
    await vm.leave_vc()
