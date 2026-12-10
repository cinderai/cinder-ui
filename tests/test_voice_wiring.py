import asyncio
from types import SimpleNamespace

from agent import Agent
from conftest import FakeLLM, call, say
from core import Cinder, Incoming, VOICE_NOTE
from decide import Decider
from tools import RunContext, Tools


def build(memory, surface, brain, decide=()):
    config = SimpleNamespace(allowed_guild_id=1, context_messages=15)
    tools = Tools(surface, memory, self_id=99)
    llm = FakeLLM(brain)
    deciding = FakeLLM(decide)
    core = Cinder(config, memory, Agent(llm, tools, "persona"), Decider(deciding, cooldown=30), surface)
    return core, llm, deciding


def heard(text, **kw):
    base = dict(id=1 << 60, channel_id=10, guild_id=1, author_id=7, author_name="mia", text=text, via_voice=True)
    base.update(kw)
    return Incoming(**base)


def test_voice_turn_only_speaks(memory, surface):
    core, llm, deciding = build(memory, surface, [call("reply_to", message_id=1 << 60, text="ha [laugh] yeah"), say("")])
    assert asyncio.run(core.on_message(heard("what you up to", mentioned=True))) == "answered"
    kinds = [e[0] for e in surface.events]
    assert "send" not in kinds and "typing" not in kinds
    assert ("say", 10, "ha [laugh] yeah") in surface.events
    assert VOICE_NOTE in llm.calls[0]["messages"][0]["content"]
    assert deciding.calls == []
    assert memory.recent(10, 5)[-1]["text"] == "ha yeah"


def test_voice_fallback_text_is_spoken(memory, surface):
    core, _, _ = build(memory, surface, [say("sure thing")])
    asyncio.run(core.on_message(heard("can you hear me", mentioned=True)))
    assert ("say", 10, "sure thing") in surface.events


def test_voice_turn_keeps_echo_check(memory, surface):
    tools = Tools(surface, memory, self_id=99)
    ctx = RunContext(channel_id=10, trigger_text="what are you doing today", via_voice=True)
    out = asyncio.run(tools.dispatch("send_message", {"text": "what are you doing today"}, ctx))
    assert out.startswith("error:") and surface.events == []


def test_text_turn_strips_tags_from_log(memory, surface):
    tools = Tools(surface, memory, self_id=99)
    ctx = RunContext(channel_id=10, trigger_text="lol")
    asyncio.run(tools.dispatch("send_message", {"text": "no way [gasp]"}, ctx))
    assert surface.events[0][0] == "send"
    assert memory.recent(10, 5)[-1]["text"] == "no way"


def test_undirected_voice_still_asks_decider(memory, surface):
    core, _, deciding = build(memory, surface, [], [say("NO")])
    assert asyncio.run(core.on_message(heard("nice weather"))) == "skipped"
    assert len(deciding.calls) == 1


class FakeVC:
    def __init__(self):
        self.connected = True
        self.channel_id = 10
        self.spoken = []

    async def speak(self, text):
        self.spoken.append(text)


class FakeChannel:
    def __init__(self):
        self.sent = []

    async def send(self, text, **kw):
        self.sent.append(text)
        return SimpleNamespace(id=len(self.sent))


def surface_pair():
    import itertools
    from bot import DiscordSurface
    chan = FakeChannel()
    client = SimpleNamespace(voice=FakeVC(), voice_ids=itertools.count(1 << 60), get_channel=lambda cid: chan)
    return DiscordSurface(client), client, chan


def test_text_in_voice_channel_chat_is_not_spoken():
    surface, client, chan = surface_pair()

    async def go():
        await surface.send(10, "hey [laugh] there")
        await asyncio.sleep(0.01)

    asyncio.run(go())
    assert chan.sent == ["hey there"] and client.voice.spoken == []


def test_voice_turn_is_spoken_not_posted():
    surface, client, chan = surface_pair()

    async def go():
        sid = await surface.say(10, "hey [laugh] there")
        await asyncio.sleep(0.01)
        return sid

    assert asyncio.run(go()) >= 1 << 60
    assert chan.sent == [] and client.voice.spoken == ["hey [laugh] there"]


def test_voice_never_forces_a_reply(memory, surface):
    core, llm, _ = build(memory, surface, [say(""), say("forced")])
    assert asyncio.run(core.on_message(heard("cinder hmm", mentioned=True))) == "quiet"
    assert len(llm.calls) == 1
    assert "really should answer" not in llm.calls[0]["messages"][0]["content"]
    assert [e for e in surface.events if e[0] in ("say", "send")] == []


def test_text_ping_still_forced(memory, surface):
    core, llm, _ = build(memory, surface, [say(""), say("ok ok")])
    assert asyncio.run(core.on_message(heard("cinder hmm", mentioned=True, via_voice=False))) == "answered"
    assert len(llm.calls) == 2


def test_listen_only_is_logged_but_never_answered(memory, surface):
    core, llm, deciding = build(memory, surface, [])
    assert asyncio.run(core.on_message(heard("yeah", listen_only=True))) == "skipped"
    assert memory.count("messages") == 1 and deciding.calls == [] and llm.calls == []


def test_voice_decider_prompt_and_small_call_hint(memory, surface):
    core, _, deciding = build(memory, surface, [say("sure")], [say("NO"), say("YES")])
    asyncio.run(core.on_message(heard("anyone know the time")))
    asyncio.run(core.on_message(heard("anyone know the time now", id=(1 << 60) + 1, small_call=True)))
    first, second = (c["messages"][0]["content"] for c in deciding.calls)
    assert "voice call" in first and "one or two people" not in first
    assert "one or two people" in second
    assert core.voice_decider.cooldown == 20
    assert core.voice_decider.cooling_down(10)
