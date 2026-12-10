import asyncio

from screen import MAX_BYTES, clamp_seconds, screen_command


def run(coro):
    return asyncio.run(coro)


def test_off_by_default(tools, surface, ctx, memory):
    assert not memory.screen_on()
    out = run(tools.dispatch("screenshot", {}, ctx))
    assert "off" in out
    assert tools.screen.shots == 0
    assert surface.events == []
    assert memory.screen_entries() == []


def test_on_works(tools, surface, ctx, memory):
    memory.set_screen(True)
    assert run(tools.dispatch("screenshot", {}, ctx)).startswith("posted")
    assert ("image", 10, b"screen-png") in surface.events
    entry = memory.screen_entries()[0]
    assert (entry["user_id"], entry["channel_id"], entry["guild_id"], entry["kind"]) == (7, 10, 1, "screenshot")


def test_rate_limit(tools, ctx, memory):
    memory.set_screen(True)
    run(tools.dispatch("screenshot", {}, ctx))
    assert "too soon" in run(tools.dispatch("screen_clip", {"seconds": 5}, ctx))
    assert tools.screen.clips == []
    tools.clock.now += 31
    assert run(tools.dispatch("screen_clip", {"seconds": 5}, ctx)).startswith("posted")
    assert memory.count("screen_log") == 2


def test_rate_limit_per_guild(tools, ctx, memory):
    from tools import RunContext
    memory.set_screen(True)
    run(tools.dispatch("screenshot", {}, ctx))
    other = RunContext(channel_id=11, guild_id=2, author_id=8, author_name="bo")
    assert run(tools.dispatch("screenshot", {}, other)).startswith("posted")


def test_owner_only_toggle(memory):
    assert screen_command(memory, False, "on") == "owner only sorry"
    assert not memory.screen_on()
    assert screen_command(memory, True, "on") == "screen sharing on"
    assert memory.screen_on()
    assert screen_command(memory, False, "status") == "screen sharing is on"
    screen_command(memory, True, "off")
    assert not memory.screen_on()


def test_clip_clamping(tools, ctx, memory):
    memory.set_screen(True)
    for given, want in ((1, 3), (99, 15), (8, 8), ("junk", 5)):
        tools.clock.now += 31
        run(tools.dispatch("screen_clip", {"seconds": given}, ctx))
        assert tools.screen.clips[-1] == want
    assert clamp_seconds(0) == 3


def test_clip_too_big(tools, surface, ctx, memory):
    memory.set_screen(True)
    tools.screen.clip_data = b"x" * (MAX_BYTES + 1)
    assert run(tools.dispatch("screen_clip", {"seconds": 5}, ctx)).startswith("error:")
    assert surface.events == []
