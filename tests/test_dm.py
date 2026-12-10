import asyncio
from types import SimpleNamespace

import bot
from conftest import FakeLLM, call, say
from core import Incoming
from test_core import build, run
from tools import check_send, repeats


class Chan:
    def __init__(self, id=500):
        self.id = id
        self.sent = []

    async def send(self, text, **kw):
        self.sent.append(text)


def message(uid, text="hey", chan=None):
    return SimpleNamespace(author=SimpleNamespace(id=uid, bot=False, display_name="mia"), guild=None, clean_content=text, attachments=[], id=77, channel=chan or Chan())


class Client:
    def __init__(self, memory, core, owner=1, member_ids=(), crew=()):
        self.memory = memory
        self.core = core
        self.tools = SimpleNamespace(messaging=None)
        self.owner = owner
        self.config = SimpleNamespace(allowed_guild_id=1)
        self.guild = SimpleNamespace(get_member=lambda uid: object() if uid in member_ids else None)
        self.crew = set(crew)
        self.surface = SimpleNamespace(standing=self.standing)

    async def standing(self, uid):
        return "crew" if uid in self.crew else ""

    async def is_owner(self, uid):
        return uid == self.owner

    def get_guild(self, gid):
        return self.guild

    def __getattr__(self, name):
        return lambda *a, **k: getattr(bot.CinderClient, name)(self, *a, **k)


def dm(client, uid, text="hey", chan=None):
    msg = message(uid, text, chan)
    run(bot.CinderClient.on_dm_message(client, msg))
    return msg


def test_owner_dm_gets_an_answer(memory, surface):
    core, _ = build(memory, surface, [say("yo ned")])
    client = Client(memory, core)
    dm(client, 1, "hi there")
    assert ("send", 500, "yo ned", 77) in surface.events
    assert core.initiative.chans == {}


def test_consented_member_chats_and_stays_out_of_samples(memory, surface):
    memory.set_optin(2, True)
    core, _ = build(memory, surface, [say("sounds like a long day, hope it gets better")])
    client = Client(memory, core, member_ids={2}, crew={2})
    dm(client, 2, "private thing about my day today")
    assert ("send", 500, "sounds like a long day, hope it gets better", 77) in surface.events
    assert memory.style_samples({2}) == []
    assert memory.all_messages() == []
    assert [r["text"] for r in memory.recent(10, 5)] == []


def test_strangers_and_non_members_get_nothing(memory, surface):
    core, _ = build(memory, surface, [])
    client = Client(memory, core, member_ids={2})
    chan = Chan()
    dm(client, 3, "hello?", chan)
    assert chan.sent == [] and surface.events == []


def test_unconsented_member_gets_one_pointer_a_day(memory, surface):
    core, _ = build(memory, surface, [])
    client = Client(memory, core, member_ids={2})
    chan = Chan()
    dm(client, 2, "hello?", chan)
    dm(client, 2, "hello??", chan)
    assert len(chan.sent) == 1 and "Verify" in chan.sent[0]
    assert surface.events == []
    memory.set_state("dmhint:2", 1.0)
    dm(client, 2, "again", chan)
    assert len(chan.sent) == 2


def test_relay_answer_wins_over_chat(memory, surface):
    core, _ = build(memory, surface, [])
    client = Client(memory, core)
    got = []

    async def on_dm(uid, name, text, files):
        got.append(text)
        return True

    client.tools = SimpleNamespace(messaging=SimpleNamespace(on_dm=on_dm))
    dm(client, 1, "the answer")
    assert got == ["the answer"] and surface.events == []


def test_surface_send_works_in_a_dm_channel():
    sent = []

    class Ch:
        guild = None

        async def send(self, text, **kw):
            sent.append((text, kw.get("reference").message_id if kw.get("reference") else None))
            return SimpleNamespace(id=9)

    chan = Ch()
    client = SimpleNamespace(get_channel=lambda cid: None)

    async def fetch(cid):
        return chan

    client.fetch_channel = fetch
    surface = bot.DiscordSurface(client)
    assert run(surface.send(500, "hello", reply_to=44)) == 9
    assert sent == [("hello", 44)]


def test_check_send_only_looks_at_last_three_lines(memory):
    for i, t in enumerate(["i love the new hades update so much", "what game is that one", "ok fine", "lol same", "true"]):
        memory.log_message(10, 99, "Cinder", t, message_id=i, is_bot=True)
    check_send(memory, 10, "i love the new hades update so much")


def test_check_send_blocks_verbatim_repeat_of_recent_line(memory):
    memory.log_message(10, 99, "Cinder", "that is the funniest thing i heard today", message_id=1, is_bot=True)
    try:
        check_send(memory, 10, "yeah that is the funniest thing i heard today lol")
    except ValueError as err:
        assert "already said" in str(err)
    else:
        raise AssertionError


def test_check_send_lets_short_and_overlapping_answers_through(memory):
    memory.log_message(10, 99, "Cinder", "i think the geometry dash levels are really hard", message_id=1, is_bot=True)
    check_send(memory, 10, "geometry dash is hard")
    check_send(memory, 10, "the levels are really hard and i think so")
    memory.log_message(10, 99, "Cinder", "nope", message_id=2, is_bot=True)
    check_send(memory, 10, "yeah")


def test_repeats_thresholds():
    assert not repeats("short reply", "short reply")
    assert repeats("this exact sentence again please", "this exact sentence again please")
    assert not repeats("six words here but different", "six words here but not the same")


def test_lenient_skips_history(memory):
    memory.log_message(10, 99, "Cinder", "this exact sentence again please", message_id=1, is_bot=True)
    check_send(memory, 10, "this exact sentence again please", lenient=True)


def test_voice_directed_reply_blocked_by_guard_still_gets_spoken(memory, surface):
    memory.log_message(10, 99, "Cinder", "that is the funniest thing i heard today", message_id=5, is_bot=True)
    dup = "that is the funniest thing i heard today"
    core, _ = build(memory, surface, [say(dup), say(dup), say(dup), say(dup), say(dup), say(dup), say("it really was")])
    inc = Incoming(id=1 << 60, channel_id=10, guild_id=1, author_id=7, author_name="mia", text="cinder was that funny", mentioned=True, via_voice=True)
    assert run(core.on_message(inc)) == "answered"
    assert any(e[0] == "say" for e in surface.events)


def test_voice_directed_silence_by_choice_stays_quiet(memory, surface):
    core, _ = build(memory, surface, [say("")])
    inc = Incoming(id=1 << 60, channel_id=10, guild_id=1, author_id=7, author_name="mia", text="cinder hmm", mentioned=True, via_voice=True)
    assert run(core.on_message(inc)) == "quiet"
