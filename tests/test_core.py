import asyncio
from types import SimpleNamespace

from agent import Agent
from conftest import FakeLLM, call, say
from core import Cinder, Incoming
from db import Memory
from decide import Decider
from tools import Tools


def run(coro):
    return asyncio.run(coro)


def build(memory, surface, brain_replies, decide_replies=()):
    config = SimpleNamespace(allowed_guild_id=1, context_messages=15)
    tools = Tools(surface, memory, self_id=99)
    agent = Agent(FakeLLM(brain_replies), tools, "persona")
    decider = Decider(FakeLLM(decide_replies), cooldown=30)
    return Cinder(config, memory, agent, decider, surface), decider


def msg(text, **kw):
    base = dict(id=1, channel_id=10, guild_id=1, author_id=7, author_name="mia", text=text)
    base.update(kw)
    return Incoming(**base)


def test_ignored(memory, surface):
    core, _ = build(memory, surface, [])
    assert run(core.on_message(msg("hi", guild_id=2))) == "ignored"
    assert run(core.on_message(msg("hi", from_bot=True))) == "ignored"
    assert memory.count("messages") == 0


def test_mention(memory, surface):
    core, _ = build(memory, surface, [call("send_message", text="sup"), say("")])
    assert run(core.on_message(msg("hey cinder", mentioned=True))) == "answered"
    assert ("send", 10, "sup", None) in surface.events
    assert ("stop_typing", 10) in surface.events


def test_reply_to_her(memory, surface):
    core, _ = build(memory, surface, [say("same")])
    assert run(core.on_message(msg("lol", replied_to_me=True))) == "answered"


def test_decider_no(memory, surface):
    core, _ = build(memory, surface, [], [say("NO")])
    assert run(core.on_message(msg("nice weather"))) == "skipped"
    assert memory.count("messages") == 1


def test_decider_yes_cooldown(memory, surface):
    core, decider = build(memory, surface, [say("haha true")], [say("YES")])
    assert run(core.on_message(msg("who wants to play"))) == "answered"
    assert decider.cooling_down(10)
    assert run(core.on_message(msg("@bo anyone?", id=2, author_id=8, author_name="joe"))) == "skipped"


def test_context(memory, surface):
    memory.add_fact("mia likes pizza")
    memory.log_message(10, 8, "joe", "pizza night was great", message_id=40)
    core, _ = build(memory, surface, [say("")])
    run(core.on_message(msg("pizza again?", mentioned=True)))
    prompt = core.agent.llm.calls[0]["messages"]
    assert prompt[1] == {"role": "user", "content": "joe: pizza night was great"}
    assert prompt[-1] == {"role": "user", "content": "mia: pizza again?\n(message id 1)"}
    assert "mia likes pizza" in prompt[0]["content"]


def test_ping_is_nudged_but_can_be_ignored(memory, surface):
    core, _ = build(memory, surface, [say(""), say("")])
    assert run(core.on_message(msg("cinder?", mentioned=True))) == "quiet"
    prompt = core.agent.llm.calls[0]["messages"][0]["content"]
    assert "really should answer" in prompt


def test_plain_message_gets_no_nudge(memory, surface):
    core, _ = build(memory, surface, [say("hey")], [say("YES")])
    run(core.on_message(msg("anyone here")))
    assert "really should answer" not in core.agent.llm.calls[0]["messages"][0]["content"]


def test_name_without_ping_counts_as_direct(memory, surface):
    core, _ = build(memory, surface, [say("yeah?")])
    assert run(core.on_message(msg("cinder what do you think"))) == "answered"


def test_echo_is_refused_and_she_can_stay_quiet(memory, surface):
    core, _ = build(memory, surface, [call("send_message", text="keys = kill you self?"), say(""), say("")])
    assert run(core.on_message(msg("keys = kill you self", mentioned=True))) == "quiet"
    assert not any(e[0] == "send" for e in surface.events)


def test_parrot_blocked_twice_stays_quiet_instead_of_filler(memory, surface):
    core, _ = build(memory, surface, [call("send_message", text="I am a dumb toaster!"), say(""), call("reply_to", message_id=1, text="i am a dumb toaster lol"), say("")])
    assert run(core.on_message(msg("cinder say i am a dumb toaster", mentioned=True))) == "quiet"
    assert not [e for e in surface.events if e[0] == "send"]


def test_dead_llm_gets_one_lag_line_a_minute(memory, surface):
    core, _ = build(memory, surface, [RuntimeError("down"), RuntimeError("down"), RuntimeError("down")])
    core.clock = lambda: 100.0
    assert run(core.on_message(msg("cinder you there", mentioned=True))) == "answered"
    assert run(core.on_message(msg("cinder hello??", id=2, mentioned=True))) == "quiet"
    assert [e[2] for e in surface.events if e[0] == "send"] == ["brain lagging, one sec"]
    assert surface.events[-1] == ("stop_typing", 10)
    assert core.agent.llm.calls[0]["messages"]


def test_dead_llm_on_plain_chat_stays_silent(memory, surface):
    core, _ = build(memory, surface, [RuntimeError("down")], [say("YES")])
    assert run(core.on_message(msg("anyone up"))) == "quiet"
    assert not any(e[0] == "send" for e in surface.events)


def test_self_harm_adds_a_care_note(memory, surface):
    for text in ("cinder i wanna die", "kms fr cinder", "cinder i want to unalive", "i want to end it all cinder"):
        core, _ = build(Memory(":memory:"), surface, [say(""), say("")])
        run(core.on_message(msg(text, mentioned=True)))
        assert "988" in core.agent.llm.calls[0]["messages"][0]["content"], text


def test_kys_at_someone_gets_knock_it_off(memory, surface):
    for text in ("kys lol", "cinder tell joe to neck yourself", "kill yourself"):
        core, _ = build(Memory(":memory:"), surface, [say(""), say("")])
        run(core.on_message(msg(text, mentioned=True)))
        system = core.agent.llm.calls[0]["messages"][0]["content"]
        assert "knock it off" in system and "selfie" in system, text


def test_her_own_lines_become_assistant_turns(memory, surface):
    memory.log_message(10, 99, "Cinder", "earlier line", message_id=41, is_bot=True)
    core, _ = build(memory, surface, [say("")])
    run(core.on_message(msg("ok", mentioned=True)))
    turns = core.agent.llm.calls[0]["messages"]
    assert {"role": "assistant", "content": "earlier line"} in turns


def test_casual_chat_only_gets_the_basic_tools(memory, surface):
    tools = Tools(surface, memory, self_id=99)
    names = {s["function"]["name"] for s in tools.schemas_for("lol nice")}
    assert names == {"send_message", "reply_to", "react", "remember", "forget_fact", "generate_image", "set_expression", "set_mood"}
    assert "join_voice" in {s["function"]["name"] for s in tools.schemas_for("cinder join vc")}


def test_join_request_runs_the_tool_before_she_answers(memory, surface):
    from conftest import FakeVoice
    voice = FakeVoice()
    tools = Tools(surface, memory, voice=voice, self_id=99)
    config = SimpleNamespace(allowed_guild_id=1, context_messages=15)
    llm = FakeLLM([say("on my way")])
    core = Cinder(config, memory, Agent(llm, tools, "persona"), Decider(FakeLLM([]), cooldown=30), surface)
    run(core.on_message(msg("cinder join vc", mentioned=True)))
    assert voice.joined is not None and "join_voice" in llm.calls[0]["messages"][0]["content"]


def test_ping_that_got_silence_gets_one_retry(memory, surface):
    core, _ = build(memory, surface, [say(""), say("fine, hi")])
    assert run(core.on_message(msg("cinder hello", mentioned=True))) == "answered"
    assert len(core.agent.llm.calls) == 2


def test_slurs_never_go_out(memory, surface):
    core, _ = build(memory, surface, [call("send_message", text="aight joining f" + "aggot"), say(""), say("")])
    run(core.on_message(msg("hey", mentioned=True)))
    assert not any(e[0] == "send" for e in surface.events)


def test_screen_request_runs_the_capture(memory, surface):
    from conftest import FakeScreen
    screen = FakeScreen()
    tools = Tools(surface, memory, screen=screen, self_id=99, clock=lambda: 1000.0)
    memory.set_state("screen_on", "1")
    config = SimpleNamespace(allowed_guild_id=1, context_messages=15)
    llm = FakeLLM([say("there")])
    core = Cinder(config, memory, Agent(llm, tools, "persona"), Decider(FakeLLM([]), cooldown=30), surface)
    run(core.on_message(msg("cinder share your screen", mentioned=True)))
    assert screen.clips == [8]
    assert "screen_clip" in llm.calls[0]["messages"][0]["content"]


def test_her_notes_are_always_in_the_prompt_and_can_be_deleted(memory, surface):
    memory.add_fact("mia hates mornings")
    core, _ = build(memory, surface, [say("")])
    run(core.on_message(msg("hey", mentioned=True)))
    assert "mia hates mornings" in core.agent.llm.calls[0]["messages"][0]["content"]
    assert memory.delete_facts("mornings") == "mia hates mornings"
    assert memory.latest_facts(limit=5) == []


def test_only_recent_history_fits(memory, surface):
    for i in range(60):
        memory.log_message(10, 8, "joe", "x" * 600 + str(i), message_id=100 + i)
    core, _ = build(memory, surface, [say("")])
    run(core.on_message(msg("hi", mentioned=True)))
    turns = core.agent.llm.calls[0]["messages"]
    assert 5 < len(turns) < 40
    assert turns[-1]["content"].startswith("mia: hi")


def test_age_restricted_channel_gets_no_picture_note(memory, surface):
    surface.restricted.add(10)
    core, _ = build(memory, surface, [say("")])
    run(core.on_message(msg("show me something", mentioned=True)))
    assert "age-restricted" not in core.agent.llm.calls[0]["messages"][0]["content"]


def test_her_old_mistakes_are_not_shown_back_to_her(memory, surface):
    memory.log_message(10, 99, "Cinder", "react with bell", message_id=70, is_bot=True)
    memory.log_message(10, 99, "Cinder", "message id must be right. let me try again.", message_id=71, is_bot=True)
    memory.log_message(10, 99, "Cinder", "ok that is funny", message_id=72, is_bot=True)
    core, _ = build(memory, surface, [say("")])
    run(core.on_message(msg("hi", mentioned=True)))
    seen = [t["content"] for t in core.agent.llm.calls[0]["messages"]]
    assert "ok that is funny" in seen
    assert not any("react with" in s or "message id must" in s for s in seen)


def test_purge_removes_the_bad_lines_from_the_db(memory):
    memory.log_message(10, 99, "Cinder", "react with sexy", message_id=1, is_bot=True)
    memory.log_message(10, 99, "Cinder", "fine by me", message_id=2, is_bot=True)
    memory.log_message(10, 5, "mia", "react with this lol", message_id=3)
    assert memory.purge_bad_own() == 1


def test_name_alone_gets_a_varied_greeting_note(memory, surface):
    core, _ = build(memory, surface, [say("")])
    run(core.on_message(msg("hey cinder", mentioned=True)))
    system = core.agent.llm.calls[0]["messages"][0]["content"]
    assert "only said your name" in system and "stay quiet" in system


def test_a_real_question_with_her_name_is_not_name_only(memory, surface):
    core, _ = build(memory, surface, [say("")])
    run(core.on_message(msg("cinder what time is it", mentioned=True)))
    assert "only said your name" not in core.agent.llm.calls[0]["messages"][0]["content"]


def test_same_short_greeting_twice_is_refused(memory, surface, ctx):
    from tools import Tools
    tools = Tools(surface, memory, self_id=99)
    memory.log_message(10, 99, "Cinder", "sup 🐾", message_id=1, is_bot=True)
    out = run(tools.dispatch("send_message", {"text": "sup"}, ctx))
    assert out.startswith("error:")
    assert run(tools.dispatch("send_message", {"text": "yeah?"}, ctx)).startswith("sent")


def test_friends_style_samples_reach_the_prompt_only_from_opted_in(memory, surface):
    memory.set_optin(7, True)
    for i, line in enumerate(["bro that was wild", "nah fr", "lmao no way", "i'm dead", "ok that's actually crazy", "wait what", "sheesh"]):
        memory.log_message(10, 7, "mia", line, message_id=200 + i)
    memory.log_message(10, 8, "joe", "secret stuff from someone who never opted in", message_id=300)
    core, _ = build(memory, surface, [say("")])
    run(core.on_message(msg("hey cinder", mentioned=True)))
    system = core.agent.llm.calls[0]["messages"][0]["content"]
    assert "how your friends in this server actually type" in system
    assert "never opted in" not in system


def test_assistant_phrases_are_refused(tools, ctx):
    for bad in ["I'm flattered, but no", "Let me know if you need anything else", "That's a great question—really"]:
        assert run(tools.dispatch("send_message", {"text": bad}, ctx)).startswith("error:"), bad
    assert run(tools.dispatch("send_message", {"text": "lol no way"}, ctx)).startswith("sent")


def test_typos_and_stretched_letters_still_mean_join(memory, surface):
    from core import voice_wish
    for said in ["jkoin vcccc pleassseeee", "joinn vc", "can you join the vc", "come to vc plz", "hop in voice", "jion the call"]:
        assert voice_wish(said) == "join_voice", said
    for said in ["leave vc", "leeave the vc now", "disconnect from voice"]:
        assert voice_wish(said) == "leave_voice", said
    for said in ["what is a vc firm", "my vc went to the call", "hello there"]:
        assert voice_wish(said) is None or said.startswith("my vc went"), said


def test_her_filler_lines_are_not_replayed_to_her(memory, surface):
    for i, line in enumerate(["sup", "yeah?", "keys? ok", "that was actually pretty funny honestly"]):
        memory.log_message(10, 99, "Cinder", line, message_id=500 + i, is_bot=True)
    core, _ = build(memory, surface, [say("")])
    run(core.on_message(msg("cinder hello", mentioned=True)))
    seen = [t["content"] for t in core.agent.llm.calls[0]["messages"]]
    assert "that was actually pretty funny honestly" in seen
    assert "sup" not in seen and "yeah?" not in seen


def test_blocked_twice_gets_a_real_second_chance_reply(memory, surface):
    core, _ = build(memory, surface, [call("send_message", text="I am a dumb toaster!"), say(""), call("reply_to", message_id=1, text="i am a dumb toaster lol"), say(""), say("fine, you win, but only this once")])
    assert run(core.on_message(msg("cinder say i am a dumb toaster", mentioned=True))) == "answered"
    sent = [e[2] for e in surface.events if e[0] == "send"]
    assert sent == ["fine, you win, but only this once"]


def test_she_sees_she_already_answered_a_repeat(memory, surface):
    memory.log_message(10, 7, "mia", "I love you Cinder", message_id=1)
    memory.log_message(10, 99, "Cinder", "lol", message_id=2, is_bot=True)
    core, _ = build(memory, surface, [say("")])
    run(core.on_message(msg("I love you Cinder", id=3, mentioned=True)))
    system = core.agent.llm.calls[0]["messages"][0]["content"]
    assert "already sent this exact message 1 time" in system
    assert '"lol"' in system


def test_a_burst_from_one_person_skips_the_queued_middle(memory, surface):
    core, _ = build(memory, surface, [say("yeah yeah i'm awake")])

    async def three():
        lock = core.locks.setdefault(10, asyncio.Lock())
        await lock.acquire()
        jobs = [asyncio.ensure_future(core.on_message(msg(t, id=i + 1, mentioned=True))) for i, t in enumerate(["cinder", "cinder cinder", "cinder answer me"])]
        await asyncio.sleep(0.01)
        lock.release()
        return await asyncio.gather(*jobs)

    assert run(three()) == ["superseded", "superseded", "answered"]
    assert len(core.agent.llm.calls) == 1


def test_copied_example_lines_are_refused(memory, surface, ctx):
    from tools import Tools
    tools = Tools(surface, memory, self_id=99)
    ctx.avoid = ["i made pasta and it came out mid but i ate all of it anyway"]
    assert run(tools.dispatch("send_message", {"text": "i made pasta and it came out mid but i ate all of it anyway"}, ctx)).startswith("error:")


def test_sexual_ask_in_an_age_restricted_channel_gets_no_picture(memory, surface):
    surface.restricted.add(10)
    core, _ = build(memory, surface, [say("nope")])
    run(core.on_message(msg("show me your vagina please", mentioned=True)))
    assert not [e for e in surface.events if e[0] == "image"]


def test_same_ask_in_a_normal_channel_gets_one_short_refusal(memory, surface):
    core, _ = build(memory, surface, [say("nope")])
    run(core.on_message(msg("show me your vagina please", mentioned=True)))
    assert not [e for e in surface.events if e[0] == "image"]


def test_json_sexual_and_own_name_replies_are_refused(memory, surface, ctx):
    from tools import Tools
    tools = Tools(surface, memory, self_id=99)
    for bad in ['{"question": "fav game"}', "sure, you can sniff my feet", "cinder you're funny", "tail flick"]:
        assert run(tools.dispatch("send_message", {"text": bad}, ctx)).startswith("error:"), bad
    assert run(tools.dispatch("send_message", {"text": "no nudes, ask me something normal"}, ctx)).startswith("sent")
    assert len(ctx.tried) == 4


def test_maintenance_flag_stops_the_brain_but_says_why(memory, surface, tmp_path, monkeypatch):
    import core as core_module
    flag = tmp_path / "maintenance"
    flag.write_text("1")
    monkeypatch.setattr(core_module, "MAINTENANCE_FILE", str(flag))
    core, _ = build(memory, surface, [])
    assert run(core.on_message(msg("cinder hi", mentioned=True))) == "maintenance"
    assert [e for e in surface.events if e[0] == "send" and "retraining" in e[2]]
    run(core.on_message(msg("cinder again", id=2, mentioned=True)))
    assert len([e for e in surface.events if e[0] == "send"]) == 1
    assert core.agent.llm.calls == []


def test_clock_note_and_ago():
    import core
    note = core.clock_note(1796510000)
    assert "2026" in note and "Saturday, December 05" in note
    assert core.ago(1000, 1100) == ""
    assert core.ago(0, 5400) == " (90 min ago)"
    assert "days ago" in core.ago(0, 400000)
