import asyncio
import random
from types import SimpleNamespace

import pytest

import convo
import initiative
from agent import Agent
from conftest import Clock, FakeLLM, call, say
from core import Cinder, Incoming
from db import Memory
from decide import Decider
from initiative import Drive, Initiative, talk_command
from tools import Tools

T0 = 1_800_000_000.0


def run(coro):
    return asyncio.run(coro)


class Rolls:
    def __init__(self, *values, rest=0.99):
        self.values = list(values)
        self.rest = rest

    def random(self):
        return self.values.pop(0) if self.values else self.rest

    def choice(self, seq):
        return seq[0]


class Wall:
    def __init__(self, now=T0):
        self.now = now

    def __call__(self):
        return self.now


class Voice:
    def __init__(self):
        self.channel_id = None
        self.joined = []
        self.left = []

    @property
    def connected(self):
        return self.channel_id is not None

    async def join_vc(self, channel_id):
        self.channel_id = channel_id
        self.joined.append(channel_id)

    async def leave_vc(self, reason=""):
        self.left.append(reason)
        self.channel_id = None


def build(memory, surface, brain=(), decide=(), voice=None):
    config = SimpleNamespace(allowed_guild_id=1, context_messages=15)
    tools = Tools(surface, memory, self_id=99, voice=voice)
    agent = Agent(FakeLLM(list(brain)), tools, "persona")
    decider = Decider(FakeLLM(list(decide)), cooldown=30)
    core = Cinder(config, memory, agent, decider, surface)
    clock = Clock()
    core.convo.clock = clock
    core.convo.ask.clock = clock
    wall = Wall()
    core.initiative.clock = wall
    core.initiative.maint = "/nonexistent/maint"
    return core, clock, wall


def msg(text, **kw):
    base = dict(id=1, channel_id=10, guild_id=1, author_id=7, author_name="mia", text=text)
    base.update(kw)
    return Incoming(**base)


def prompt_of(core, n=0):
    return core.agent.llm.calls[n]["messages"][0]["content"]


def test_same_author_follow_is_answered_without_her_name(memory, surface):
    core, clock, _ = build(memory, surface, [say("sup"), say("mostly hades again, i keep dying to the same boss")])
    assert run(core.on_message(msg("cinder you there", mentioned=True))) == "answered"
    clock.now += 60
    assert run(core.on_message(msg("what game are you playing", id=2))) == "answered"
    text = prompt_of(core, 1)
    assert convo.FOLLOW_NOTE in text and "really should answer" not in text


def test_follow_that_gets_silence_is_not_forced(memory, surface):
    core, clock, _ = build(memory, surface, [say("sup"), say("")])
    run(core.on_message(msg("cinder hi", mentioned=True)))
    clock.now += 30
    assert run(core.on_message(msg("anyway how was school", id=2))) == "quiet"
    assert len(core.agent.llm.calls) == 2


def test_window_expires(memory, surface):
    core, clock, _ = build(memory, surface, [say("sup")], [say("NO")])
    run(core.on_message(msg("cinder hi", mentioned=True)))
    clock.now += convo.SECS + 1
    assert run(core.on_message(msg("what game are you playing", id=2))) == "skipped"


def test_chain_cap_closes_the_window(memory):
    c2 = convo.Convo(clock=Clock())
    c2.spoke(10, 7)
    c2.clock.now += 100
    c2.spoke(10, 7)
    c2.clock.now += 100
    c2.spoke(10, 7)
    c2.clock.now += 100
    c2.spoke(10, 7)
    c2.clock.now += 70
    assert c2.live(10) is None


def test_reply_to_her_stays_a_real_ping(memory, surface):
    core, _, _ = build(memory, surface, [say("haha")])
    run(core.on_message(msg("lol", replied_to_me=True)))
    assert "really should answer" in prompt_of(core)


def test_third_person_quick_reply_counts(memory):
    c = convo.Convo(clock=Clock())
    c.spoke(10, 7)
    c.clock.now += 5
    rows = [{"is_bot": 1, "message_id": 50}]
    assert c.rule(msg("lmao true", author_id=8, author_name="joe", id=2), rows) == "yes"


def test_third_person_later_asks_the_classifier(memory, surface):
    for answer, out in (("YES", "answered"), ("NO", "skipped")):
        mem = Memory(":memory:")
        core, clock, _ = build(mem, surface, [say("sup"), say("pizza wins but only with pineapple on it")], [say(answer), say("NO")])
        run(core.on_message(msg("cinder hi", mentioned=True)))
        clock.now += 60
        mem.log_message(10, 9, "bo", "brb", message_id=3)
        got = run(core.on_message(msg("i think pizza is better tbh", id=4, author_id=8, author_name="joe")))
        assert got == out
        asked = core.decider.llm.calls[0]["messages"][0]["content"]
        assert "reply to Cinder" in asked


def test_mention_of_someone_else_is_not_for_her(memory):
    c = convo.Convo(clock=Clock())
    c.spoke(10, 7)
    assert c.rule(msg("@joe you coming?"), []) is None
    assert c.rule(msg("you coming?", replied_other=True), []) is None


def test_naming_another_person_needs_the_classifier(memory):
    c = convo.Convo(clock=Clock())
    c.spoke(10, 7)
    rows = [{"is_bot": 0, "author_id": 8, "author_name": "joe", "message_id": 5}, {"is_bot": 1, "message_id": 6}]
    assert c.rule(msg("joe did you finish it"), rows) == "maybe"


def test_voice_window_same_speaker(memory, surface):
    core, clock, _ = build(memory, surface, [say("hey"), say("nice")], [])
    run(core.on_message(msg("cinder hi", mentioned=True, via_voice=True, id=10 ** 18)))
    clock.now += 90
    out = run(core.on_message(msg("so what do you think about it", via_voice=True, id=10 ** 18 + 1)))
    assert out == "answered"
    clock.now += 1
    assert not core.convo.voice_follows(10, 8)


def test_voice_window_keeps_anti_chatter(memory, surface):
    core, clock, _ = build(memory, surface, [say("hey")], [])
    run(core.on_message(msg("cinder hi", mentioned=True, via_voice=True, id=10 ** 18)))
    clock.now += 30
    assert run(core.on_message(msg("ok", via_voice=True, listen_only=True, id=10 ** 18 + 1))) == "skipped"


def test_unprompted_reply_cap(memory, surface):
    core, _, wall = build(memory, surface)
    init = core.initiative
    for i in range(4):
        assert init.allowed("reply", 10)[0]
        init.mark("reply", 10, wall.now + i)
    assert init.allowed("reply", 10) == (False, "reply cap")
    assert init.allowed("reply", 11)[0]
    wall.now += 601
    assert init.allowed("reply", 10)[0]


def test_chime_lean_and_guards(memory, surface):
    core, _, _ = build(memory, surface, [say("only if someone brings snacks, i am not watching hungry")], [say("YES")])
    assert run(core.on_message(msg("anyone watching the game tonight?"))) == "answered"
    assert convo.LEAN in core.decider.llm.calls[0]["messages"][0]["content"]
    rows = core.initiative.rows()
    assert rows[0]["kind"] == "reply" and rows[0]["ok"] == 1
    memory.set_state("verify_channel", 20)
    assert run(core.on_message(msg("anyone?", channel_id=20, id=5))) == "skipped"
    surface.restricted.add(21)
    assert run(core.on_message(msg("anyone?", channel_id=21, id=6))) == "skipped"
    assert run(core.on_message(msg("i'm so sad today", channel_id=22, id=7))) == "skipped"
    assert len(core.decider.llm.calls) == 1


def test_gap_and_hourly_cap_survive_a_restart(memory):
    wall = Wall()
    init = Initiative(memory, clock=wall)
    init.mark("start", 10, wall.now)
    assert init.allowed("start", 10) == (False, "gap")
    init.mark("start", 11, wall.now)
    init.mark("start", 12, wall.now)
    again = Initiative(memory, clock=wall)
    assert again.allowed("start", 10) == (False, "gap")
    assert again.allowed("start", 13) == (False, "hourly cap")
    wall.now += 3601
    assert again.allowed("start", 13)[0]


def test_skip_backs_off_ten_minutes(memory):
    wall = Wall()
    init = Initiative(memory, clock=wall)
    init.mark("start", 10, wall.now, "skip")
    assert init.allowed("start", 10) == (False, "backoff")
    assert sum(1 for _ in init.marks["hour"]) == 0
    wall.now += 601
    assert init.allowed("start", 10)[0]


def seed(init, channel, now, rows):
    for i, (who, text) in enumerate(rows):
        init.saw(msg(text, channel_id=channel, author_id=who, author_name="p%d" % who, id=100 + i), now + i)


def test_probability_baseline_signals_and_max(memory):
    wall = Wall()
    init = Initiative(memory, clock=wall)
    k = init.knobs()
    seed(init, 10, wall.now - 200, [(7, "just got home")])
    assert init.chance(10, wall.now) == pytest.approx(k["base"])
    seed(init, 11, wall.now - 20, [(7, "anyone know a good game for 4 people?")])
    assert init.chance(11, wall.now) == pytest.approx(k["base"] * 4)
    seed(init, 12, wall.now - 20, [(7, "lmao i'm dead")])
    assert init.chance(12, wall.now) == pytest.approx(k["base"] * 3)
    seed(init, 13, wall.now - 20, [(7, "did you see the news, they just announced it")])
    assert init.chance(13, wall.now) == pytest.approx(k["base"] * 3)
    seed(init, 14, wall.now - 30, [(7, "one"), (8, "two"), (7, "three")])
    assert init.chance(14, wall.now) == pytest.approx(k["base"] * 3)
    memory.set_state("talk_caps", '{}')
    memory.set_state("mood", "hyper")
    seed(init, 15, wall.now - 20, [(7, "lol did you see the news?")])
    assert init.chance(15, wall.now) == pytest.approx(k["max_p"])


def test_mood_modulates(memory):
    wall = Wall()
    init = Initiative(memory, clock=wall)
    seed(init, 10, wall.now - 200, [(7, "just got home")])
    base = init.knobs()["base"]
    memory.set_state("mood", "sleepy")
    assert init.chance(10, wall.now) == pytest.approx(base * 0.3)
    memory.set_state("mood", "chaotic")
    assert init.chance(10, wall.now) == pytest.approx(base * 1.8)
    memory.set_state("mood", "smug")
    assert init.chance(10, wall.now) == pytest.approx(base * 1.3)


def test_bad_moments_zero(memory):
    wall = Wall()
    init = Initiative(memory, clock=wall)
    seed(init, 10, wall.now - 20, [(7, "i'm so depressed lately")])
    init.saw_own(11, wall.now - 30)
    seed(init, 12, wall.now - 25, [(7, "@joe you there"), (8, "@mia yeah"), (7, "@joe ok cool")])
    assert init.chance(10, wall.now) == 0
    assert init.chance(11, wall.now) == 0
    assert init.chance(12, wall.now) == 0
    assert init.chance(99, wall.now) == 0
    seed(init, 13, wall.now - 20, [(7, "x" * 500)])
    assert init.chance(13, wall.now) < init.knobs()["base"] * 0.2


def test_chime_in_on_opinion_topics(memory):
    wall = Wall()
    init = Initiative(memory, clock=wall)
    seed(init, 10, wall.now - 20, [(7, "whats everyones favorite food"), (8, "pizza obviously, sushi is overrated")])
    assert init.chiming(10, wall.now)
    k = init.knobs()
    p = init.chance(10, wall.now, chime=True)
    assert p > init.chance(10, wall.now) and p <= k["chime_max_p"]
    memory.set_state("mood", "hyper")
    seed(init, 11, wall.now - 20, [(7, "best anime of all time?"), (8, "lol mid take, frieren is the goat")])
    assert init.chance(11, wall.now, chime=True) == pytest.approx(k["chime_max_p"])
    init.mark("chime", 10, wall.now)
    assert init.allowed("chime", 10) == (False, "chime gap")
    wall.now += k["chime_gap"] + 1
    assert init.allowed("chime", 10)[0]
    seed(init, 12, wall.now - 20, [(7, "favorite game?")])
    assert not init.chiming(12, wall.now)


def test_presets(memory):
    init = Initiative(memory, clock=Wall())
    normal = init.knobs()
    init.set_preset("quiet")
    assert init.knobs()["base"] == pytest.approx(normal["base"] * 0.3) and init.knobs()["gap"] == 90
    init.set_preset("chatty")
    k = init.knobs()
    assert k["base"] == pytest.approx(normal["base"] * 2.5) and k["gap"] == 15 and k["per_hour"] == 8
    with pytest.raises(ValueError):
        init.set_preset("loud")
    with pytest.raises(ValueError):
        init.set_caps({"gap": 1})
    init.set_caps({"per_hour": 5})
    assert init.knobs()["per_hour"] == 5


def test_quiet_words_with_typos():
    for text in ("shut up", "shuut upp", "stfu", "be quiet", "be quite", "stop talking", "go awayyy", "leave us alone", "mute", "cinder shutup"):
        assert convo.wants_quiet(text), text
    for text in ("unmute", "you can talk again", "don't shut up", "i love that song", "my mic is muted lol"):
        assert not convo.wants_quiet(text), text
    assert convo.wants_back("you can talk again") and convo.wants_back("unmute")
    assert convo.wants_back("come back", direct=True) and not convo.wants_back("come back to the lobby")


def test_quiet_mode_set_ack_and_end(memory, surface):
    core, _, wall = build(memory, surface, [say("hey")], [say("YES")])
    assert run(core.on_message(msg("cinder be quiet", mentioned=True))) == "hushed"
    assert any(e[0] == "send" and e[2] in convo.ACKS for e in surface.events)
    assert core.initiative.quiet()
    assert run(core.on_message(msg("anyone up?", id=2))) == "quiet"
    assert core.initiative.allowed("start", 10) == (False, "quiet")
    run(core.on_message(msg("ok you can talk again", id=3)))
    assert not core.initiative.quiet()


def test_rude_quiet_gets_no_ack_and_expires(memory, surface):
    core, _, wall = build(memory, surface)
    assert run(core.on_message(msg("cinder stfu", mentioned=True))) == "hushed"
    assert not [e for e in surface.events if e[0] == "send"]
    wall.now += 7201
    assert not core.initiative.quiet()


def test_quiet_from_voice_leaves_voice(memory, surface):
    voice = Voice()
    voice.channel_id = 55
    core, _, _ = build(memory, surface, voice=voice)
    assert run(core.on_message(msg("cinder go away", mentioned=True, via_voice=True, channel_id=55, id=10 ** 18))) == "hushed"
    assert voice.left and voice.channel_id is None
    assert core.initiative.marks["left"][55]


def chan(cid, name="general", nsfw=False, kind="text", send=True, members=(), guild=None):
    perms = SimpleNamespace(send_messages=send, view_channel=True, connect=send, speak=send)
    return SimpleNamespace(id=cid, name=name, nsfw=nsfw, type=kind, guild=guild, members=list(members), permissions_for=lambda m: perms)


def world(memory, surface, brain=(), rolls=None, voice_rooms=()):
    voice = Voice()
    core, clock, wall = build(memory, surface, brain, voice=voice)
    guild = SimpleNamespace(id=1, me=object(), afk_channel=None, voice_channels=[])
    channels = {}
    for c in [chan(10), chan(20, "start-here"), chan(30, "late-night", nsfw=True), chan(40, "bot-logs"), chan(50, "quiet", send=False)]:
        c.guild = guild
        channels[c.id] = c
    for cid, humans in voice_rooms:
        v = chan(cid, "hangout", kind="voice", members=[SimpleNamespace(bot=False) for _ in range(humans)], guild=guild)
        guild.voice_channels.append(v)
        channels[cid] = v

    def humans():
        room = channels.get(voice.channel_id)
        return sum(1 for m in getattr(room, "members", []) if not m.bot)

    client = SimpleNamespace(core=core, voice=voice, memory=memory, config=core.config, user=SimpleNamespace(id=99),
                             get_guild=lambda gid: guild, get_channel=channels.get, voice_humans=humans)
    drive = Drive(client, clock=wall, rng=rolls or Rolls())
    memory.set_state("verify_channel", 20)
    return drive, core, wall, voice, channels


def chat(core, wall, channel, rows, ago=20):
    for i, (who, text) in enumerate(rows):
        t = wall.now - ago + i
        core.memory.log_message(channel, who, "p%d" % who, text, message_id=500 + i, ts=t)
        core.initiative.saw(msg(text, channel_id=channel, author_id=who, author_name="p%d" % who, id=500 + i), t)


def test_tick_that_fails_the_dice_makes_no_llm_call(memory, surface):
    drive, core, wall, _, _ = world(memory, surface, rolls=Rolls(rest=0.999))
    chat(core, wall, 10, [(7, "anyone know a good game?")])
    run(drive.tick())
    assert core.agent.llm.calls == []
    assert core.initiative.rows() == []


def test_starter_sends_through_the_guards(memory, surface):
    drive, core, wall, _, _ = world(memory, surface, [say("ok but has anyone tried the new boss yet")], rolls=Rolls(0.0))
    chat(core, wall, 10, [(7, "anyone know a good game?")])
    run(drive.tick())
    assert ("send", 10, "ok but has anyone tried the new boss yet", None) in surface.events
    assert core.initiative.rows()[0]["reason"] == "sent"
    assert core.initiative.allowed("start", 10) == (False, "gap")


def test_skip_draft_backs_off(memory, surface):
    drive, core, wall, _, _ = world(memory, surface, [say("SKIP")], rolls=Rolls(0.0))
    chat(core, wall, 10, [(7, "anyone know a good game?")])
    run(drive.tick())
    assert not [e for e in surface.events if e[0] == "send"]
    assert core.initiative.allowed("start", 10) == (False, "backoff")


def test_blocked_draft_is_not_sent_and_counts(memory, surface):
    drive, core, wall, _, _ = world(memory, surface, [say("@everyone wake up")], rolls=Rolls(0.0))
    chat(core, wall, 10, [(7, "anyone know a good game?")])
    run(drive.tick())
    assert not [e for e in surface.events if e[0] == "send"]
    row = core.initiative.rows()[0]
    assert row["reason"] == "blocked" and row["ok"] == 1
    assert len(core.initiative.marks["hour"]) == 1


def test_never_starts_in_start_here_age_restricted_logs_or_muted(memory, surface):
    drive, core, wall, _, _ = world(memory, surface, rolls=Rolls(rest=0.0))
    for cid in (20, 30, 40, 50):
        chat(core, wall, cid, [(7, "anyone know a good game?")])
    run(drive.tick())
    assert core.agent.llm.calls == []
    reasons = {r["channel_id"]: r["reason"] for r in core.initiative.rows()}
    assert reasons == {20: "start-here", 30: "age-restricted", 40: "log channel", 50: "can't send"}


def test_kill_switch_stops_everything(memory, surface):
    drive, core, wall, voice, _ = world(memory, surface, rolls=Rolls(rest=0.0), voice_rooms=[(70, 3)])
    core.initiative.set_on(False)
    chat(core, wall, 10, [(7, "anyone know a good game?")])
    drive.crowd[70] = wall.now - 999
    run(drive.tick())
    assert core.agent.llm.calls == [] and voice.joined == []
    assert "off" in talk_command(core.initiative, False, "status")
    assert talk_command(core.initiative, False, "on") == "owner only sorry"
    talk_command(core.initiative, True, "on")
    assert core.initiative.on()


def test_voice_join_needs_crowd_time_and_cooldown(memory, surface):
    drive, core, wall, voice, _ = world(memory, surface, rolls=Rolls(rest=0.0), voice_rooms=[(70, 2), (71, 1)])
    run(drive.tick())
    assert voice.joined == []
    wall.now += 181
    run(drive.tick())
    assert voice.joined == [70]
    assert core.initiative.rows()[-1]["kind"] in ("join", "hello")
    wall.now += 60
    voice.channel_id = None
    run(drive.tick())
    assert core.initiative.marks["left"][70]
    wall.now += 3 * 3600 + 10
    assert core.initiative.allowed("join", 70) == (False, "join cooldown")
    wall.now += 3 * 3600
    assert core.initiative.allowed("join", 70)[0]


def test_voice_join_skips_when_quiet_or_single(memory, surface):
    drive, core, wall, voice, _ = world(memory, surface, rolls=Rolls(rest=0.0), voice_rooms=[(70, 2)])
    core.initiative.hush()
    wall.now += 400
    run(drive.tick())
    run(drive.tick())
    assert voice.joined == []
    drive2, core2, wall2, voice2, _ = world(Memory(":memory:"), surface, rolls=Rolls(rest=0.0), voice_rooms=[(70, 1)])
    wall2.now += 400
    run(drive2.tick())
    run(drive2.tick())
    assert voice2.joined == []


def test_leaves_when_nobody_is_left(memory, surface):
    drive, core, wall, voice, channels = world(memory, surface, voice_rooms=[(70, 2)])
    voice.channel_id = 70
    drive.was_in = 70
    channels[70].members.clear()
    run(drive.tick())
    assert voice.left == ["nobody left"]
    assert 70 not in core.initiative.marks["left"]


def test_greeting_chance_and_name_filter(memory, surface):
    drive, core, wall, voice, _ = world(memory, surface, rolls=Rolls(0.5, 0.0), voice_rooms=[(70, 2)])
    voice.channel_id = 70
    joe = SimpleNamespace(id=8, bot=False, display_name="joe")
    assert run(drive.greet(joe, 70)) is False
    assert run(drive.greet(joe, 70)) is True
    assert ("say", 70, "hey joe") in surface.events
    assert run(drive.greet(joe, 70)) is False
    wall.now += 200
    bad = SimpleNamespace(id=9, bot=False, display_name="horny dude")
    drive.rng = Rolls(0.0)
    assert run(drive.greet(bad, 70)) is False


def test_voice_speaks_first_within_limits(memory, surface):
    drive, core, wall, voice, _ = world(memory, surface, [say("wait who won that"), say("ok")], rolls=Rolls(rest=0.0), voice_rooms=[(70, 3)])
    voice.channel_id = 70
    drive.was_in = 70
    chat(core, wall, 70, [(7, "and that's how i lost the whole run"), (8, "lmao no way")], ago=30)
    for r in core.initiative.chans[70]:
        r["voice"] = True
    run(drive.tick())
    assert ("say", 70, "wait who won that") in surface.events
    assert core.initiative.allowed("voice", 70) == (False, "voice gap")
    for i in range(5):
        core.initiative.mark("voice", 70, wall.now + 301 * (i + 1))
    wall.now += 301 * 6 + 1
    assert core.initiative.allowed("voice", 70) == (False, "voice cap")


def test_dashboard_talk_card_needs_key_and_csrf(memory, tmp_path):
    from test_dash_tabs import KEY, build as dash, post
    from test_dash_tabs import run as serve
    d = dash(memory, tmp_path)

    async def fn(c):
        out = {}
        out["nokey"] = (await c.get("/cinder/api/talk")).status
        out["tab"] = await (await c.get("/cinder/api/talk", headers={"X-Cinder-Key": KEY})).json()
        out["nocsrf"] = (await c.post("/cinder/api/talk/set", json={"on": False}, headers={"X-Cinder-Key": KEY, "X-Cinder-Ask": "1"})).status
        out["off"] = await post(c, d, "/api/talk/set", {"on": False, "preset": "chatty"})
        out["bad"] = await post(c, d, "/api/talk/set", {"caps": {"gap": 9999}})
        out["caps"] = await post(c, d, "/api/talk/set", {"caps": {"gap": 30, "react": 0.5}})
        out["unquiet"] = await post(c, d, "/api/talk/unquiet")
        return out

    Initiative(memory).hush()
    out = serve(d, fn)
    assert out["nokey"] == 401 and out["nocsrf"] == 403
    assert out["tab"]["on"] is True and out["tab"]["quiet"] is True and "knobs" in out["tab"]
    assert out["off"][0] == 200 and out["off"][1]["talk"]["preset"] == "chatty" and memory.get_state("talk") == "off"
    assert out["bad"][0] == 400
    assert out["caps"][1]["talk"]["knobs"]["gap"] == 30
    assert out["unquiet"][1]["quiet"] is False
    assert any(r["action"] == "/api/talk/set" for r in memory.audit_rows())


def test_zero_cap_status_does_not_crash(memory, tmp_path):
    wall = Wall()
    init = Initiative(memory, clock=wall)
    init.mark("start", 10, wall.now)
    init.set_caps({"per_hour": 0})
    assert init.next_start() is None
    assert "not while the cap is 0" in talk_command(init, False, "status")
    from test_dash_tabs import KEY, build as dash
    from test_dash_tabs import run as serve
    d = dash(memory, tmp_path)

    async def fn(c):
        r = await c.get("/cinder/api/talk", headers={"X-Cinder-Key": KEY})
        return r.status, await r.json()

    status, data = serve(d, fn)
    assert status == 200 and data["next_start"] is None


def test_draft_labels_are_stripped():
    assert initiative.first_line("Cinder (you): wait who won") == "wait who won"
    assert initiative.first_line("you: lol no") == "lol no"
    assert initiative.first_line("<think>x</think>\n\n\"skip\"") == "skip"


def test_tick_reads_settings_once(memory, surface):
    drive, core, wall, _, _ = world(memory, surface, rolls=Rolls(rest=0.999))
    for cid in range(100, 110):
        chat(core, wall, cid, [(7, "anyone know a good game?")])
    seen = []
    real = memory.get_state
    memory.get_state = lambda key: seen.append(key) or real(key)
    run(drive.tick())
    assert len(seen) <= 10
    assert core.initiative.frozen is None
