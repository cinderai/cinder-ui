import asyncio

import pytest

from conftest import Clock, FakeSurface
from db import Memory
from profiles import AVATAR_MIN, Profile, check_text, profile_command
from test_web import Session, image, resolve
from tools import RunContext, Tools
from webtools import Fetcher, web_command

BIG_PNG = b"\x89PNG\r\n\x1a\n" + b"x" * AVATAR_MIN
BIG_WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"x" * AVATAR_MIN


def run(coro):
    return asyncio.run(coro)


class FakeAccount:
    def __init__(self, names=("mia", "neddy", "toast")):
        self.calls = []
        self.member_names = set(names)

    async def presence(self, kind, text):
        self.calls.append(("presence", kind, text))

    async def edit(self, **fields):
        self.calls.append(("edit", fields))

    async def bio(self, text):
        self.calls.append(("bio", text))

    def names(self):
        return self.member_names


def make(routes=None):
    memory = Memory(":memory:")
    surface = FakeSurface()
    account = FakeAccount()
    profile = Profile(memory, Fetcher(session=Session(routes or {}), resolve=resolve), account)
    tools = Tools(surface, memory, self_id=99, clock=Clock(), profile=profile)
    ctx = RunContext(channel_id=10, guild_id=1, trigger_message_id=500, author_id=7, author_name="mia")
    return tools, profile, account, surface, ctx


def call(tools, ctx, tool, **args):
    return run(tools.dispatch(tool, args, ctx))


def test_status_changes_and_announces():
    tools, profile, account, surface, ctx = make()
    out = call(tools, ctx, "set_status", text="eating toast", kind="custom")
    assert "changed my status to eating toast" in out
    assert account.calls == [("presence", "custom", "eating toast")]
    assert surface.events[-1][2] == "changed my status to eating toast"
    log = profile.history()
    assert log[0]["kind"] == "status" and log[0]["user_name"] == "mia"


def test_status_kinds_and_length():
    tools, _, account, _, ctx = make()
    assert call(tools, ctx, "set_status", text="x", kind="streaming").startswith("error:")
    assert call(tools, ctx, "set_status", text="x" * 129).startswith("error:")
    assert account.calls == []
    assert "changed" in call(tools, ctx, "set_status", text="lofi", kind="Listening")
    assert account.calls == [("presence", "listening", "lofi")]


def test_status_restored_after_reconnect():
    tools, profile, account, _, ctx = make()
    call(tools, ctx, "set_status", text="minecraft", kind="playing")
    account.calls.clear()
    run(profile.restore())
    assert account.calls == [("presence", "playing", "minecraft")]


def test_profile_rate_limit_per_kind():
    tools, _, account, _, ctx = make()
    call(tools, ctx, "set_status", text="one")
    assert "too recently" in call(tools, ctx, "set_status", text="two")
    assert "changed" in call(tools, ctx, "set_bio", text="hi im cinder")
    tools.clock.now += 601
    assert "changed" in call(tools, ctx, "set_status", text="three")


def test_switch_off():
    tools, profile, account, _, ctx = make()
    assert profile_command(profile.memory, False, "off") == "owner only sorry"
    assert profile_command(profile.memory, True, "off") == "profile changes off"
    assert profile_command(profile.memory, True, "status") == "profile changes is off"
    for name, args in (("set_status", {"text": "a"}), ("set_bio", {"text": "a"}), ("set_username", {"name": "ember"}), ("set_pronouns", {"text": "she/her"}), ("set_avatar_from_url", {"url": "https://pics.example/a.png"})):
        assert "off right now" in call(tools, ctx, name, **args)
    assert account.calls == []


@pytest.mark.parametrize("text", [
    "hey @everyone look",
    "@ here hi",
    "join discord.gg/abc123",
    "discord.com/invite/abc",
    "you n1gger",
    "what a fag",
    "@​everyone",
])
def test_bad_text_rejected(text):
    tools, _, account, surface, ctx = make()
    assert call(tools, ctx, "set_bio", text=text).startswith("error:")
    assert call(tools, ctx, "set_status", text=text).startswith("error:")
    assert account.calls == [] and surface.events == []


def test_bio_length_and_pronouns_line():
    tools, profile, account, _, ctx = make()
    assert call(tools, ctx, "set_bio", text="x" * 401).startswith("error:")
    call(tools, ctx, "set_pronouns", text="she/her")
    call(tools, ctx, "set_bio", text="gray cat girl")
    assert account.calls[-1] == ("bio", "gray cat girl\npronouns: she/her")
    assert call(tools, ctx, "set_bio", text="y" * 395).startswith("error:")


def test_pronouns_stored_in_notes_and_bio():
    tools, profile, account, surface, ctx = make()
    call(tools, ctx, "set_bio", text="gray cat girl")
    tools.clock.now += 601
    out = call(tools, ctx, "set_pronouns", text="she/they")
    assert "she/they" in out
    assert profile.memory.get_state("pronouns") == "she/they"
    facts = [f["text"] for f in profile.memory.latest_facts()]
    assert facts == ["my pronouns are she/they"]
    assert account.calls[-1] == ("bio", "gray cat girl\npronouns: she/they")
    tools.clock.now += 601
    profile.memory.add_fact("mia's pronouns are they/them")
    call(tools, ctx, "set_pronouns", text="she/her")
    facts = sorted(f["text"] for f in profile.memory.latest_facts())
    assert facts == ["mia's pronouns are they/them", "my pronouns are she/her"]


def test_pronouns_validation():
    tools, _, _, _, ctx = make()
    assert call(tools, ctx, "set_pronouns", text="x" * 41).startswith("error:")
    assert call(tools, ctx, "set_pronouns", text="<script>").startswith("error:")


def test_username_rules():
    tools, _, account, _, ctx = make()
    for bad in ("x", "y" * 33, "discordbot", "everyone", "over here", "neddy", "Neddy_", "mia", "toast2", "admin cat", "a@b", "n1gger"):
        out = call(tools, ctx, "set_username", name=bad)
        assert out.startswith("error:"), bad
    assert account.calls == []
    assert "changed my name to ember" in call(tools, ctx, "set_username", name="ember")
    assert account.calls == [("edit", {"username": "ember"})]


def test_username_two_per_hour():
    tools, _, account, _, ctx = make()
    assert "changed" in call(tools, ctx, "set_username", name="ember")
    assert "too recently" in call(tools, ctx, "set_username", name="ash")
    tools.clock.now += 601
    assert "changed" in call(tools, ctx, "set_username", name="ash")
    tools.clock.now += 601
    assert "twice an hour" in call(tools, ctx, "set_username", name="soot")
    tools.clock.now += 3600
    assert "changed" in call(tools, ctx, "set_username", name="soot")


def test_avatar_from_url():
    routes = {"https://pics.example/cat.png": image(BIG_PNG)}
    tools, profile, account, surface, ctx = make(routes)
    out = call(tools, ctx, "set_avatar_from_url", url="https://pics.example/cat.png")
    assert "changed my pfp" in out
    assert account.calls == [("edit", {"avatar": BIG_PNG})]
    assert profile.history()[0]["value"] == "https://pics.example/cat.png"


def test_banner_from_url():
    tools, _, account, _, ctx = make({"https://pics.example/b.png": image(BIG_PNG)})
    assert "changed my banner" in call(tools, ctx, "set_banner_from_url", url="https://pics.example/b.png")
    assert account.calls == [("edit", {"banner": BIG_PNG})]


def test_avatar_limits():
    routes = {
        "https://pics.example/small.png": image(BIG_PNG[:1000]),
        "https://pics.example/a.webp": image(BIG_WEBP, "image/webp"),
        "https://pics.example/huge.png": image(BIG_PNG + b"x" * (8 * 1024 * 1024)),
        "https://pics.example/lie.png": image(b"GIF89a" + b"x" * AVATAR_MIN),
        "https://example.com/r": (302, {"Location": "http://10.0.0.1/a.png"}, b""),
    }
    tools, _, account, _, ctx = make(routes)
    for url in ("https://pics.example/small.png", "https://pics.example/a.webp", "https://pics.example/huge.png", "https://pics.example/lie.png", "https://example.com/r", "http://127.0.0.1/a.png", "file:///etc/passwd", "cat pic"):
        assert call(tools, ctx, "set_avatar_from_url", url=url).startswith("error:"), url
    assert account.calls == []


def test_avatar_needs_web_on():
    tools, profile, account, _, ctx = make({"https://pics.example/cat.png": image(BIG_PNG)})
    web_command(profile.memory, True, "off")
    assert "web access is off" in call(tools, ctx, "set_avatar_from_url", url="https://pics.example/cat.png")
    assert account.calls == []


def test_pronouns_stay_in_prompt_after_wipe():
    from agent import Agent
    from conftest import FakeLLM, say
    from profiles import add_pronouns
    tools, profile, _, _, ctx = make()
    call(tools, ctx, "set_pronouns", text="she/her")
    profile.memory.wipe_facts()
    llm = FakeLLM([say("")])
    agent = add_pronouns(Agent(llm, tools, "i am a cat"), profile.memory)
    run(agent.run(ctx, "x", notes="some notes"))
    system = llm.calls[0]["messages"][0]["content"]
    assert "Your pronouns are she/her." in system and "some notes" in system and "i am a cat" in system


def test_long_bio_announced_short():
    tools, profile, account, surface, ctx = make()
    call(tools, ctx, "set_bio", text="z" * 300)
    assert len(surface.events[-1][2]) < 110
    assert account.calls[-1] == ("bio", "z" * 300)


def test_profile_text_must_be_clean():
    from profiles import check_text
    for bad in ["watching penis", "sexy cat", "nsfw girl"]:
        try:
            check_text(bad)
            assert False, bad
        except ValueError:
            pass
    assert check_text("playing minecraft") == "playing minecraft"
