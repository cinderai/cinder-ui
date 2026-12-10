import asyncio

from agent import Agent
from conftest import FakeLLM, call, say


def run(coro):
    return asyncio.run(coro)


def test_tool_round(tools, surface, ctx):
    llm = FakeLLM([call("send_message", text="yo"), say("")])
    result = run(Agent(llm, tools, "persona").run(ctx, "mia: hi"))
    assert result.tool_calls == 1
    assert result.sent
    assert ("send", 10, "yo", None) in surface.events
    assert len(llm.calls) == 1


def test_plain_fallback(tools, surface, ctx):
    llm = FakeLLM([say("hello there")])
    result = run(Agent(llm, tools, "persona").run(ctx, "mia: hi"))
    assert result.fell_back
    assert ("send", 10, "hello there", 500) in surface.events


def test_no_double_send(tools, surface, ctx):
    llm = FakeLLM([call("send_message", text="one"), say("two")])
    run(Agent(llm, tools, "persona").run(ctx, "x"))
    sends = [e for e in surface.events if e[0] == "send"]
    assert len(sends) == 1


def test_tool_error_continues(tools, surface, ctx):
    llm = FakeLLM([call("set_avatar"), call("send_message", text="no avatar yet"), say("")])
    result = run(Agent(llm, tools, "persona").run(ctx, "x"))
    assert result.errors == 1
    assert llm.calls[1]["messages"][-1]["content"].startswith("error:")
    assert ("send", 10, "no avatar yet", None) in surface.events


def test_bad_tool_calls(tools, ctx):
    llm = FakeLLM([call("nope"), call("react", emoji="x"), say("")])
    result = run(Agent(llm, tools, "persona").run(ctx, "x"))
    assert result.errors == 2
    assert result.failed == ""


def test_max_rounds(tools, ctx):
    llm = FakeLLM([call("start_typing")] * 10)
    result = run(Agent(llm, tools, "persona", max_rounds=3).run(ctx, "x"))
    assert result.rounds == 3
    assert len(llm.calls) == 3


def test_llm_failure(tools, ctx):
    llm = FakeLLM([RuntimeError("ollama down")])
    result = run(Agent(llm, tools, "persona").run(ctx, "x"))
    assert "ollama down" in result.failed


def test_system_prompt(tools, ctx):
    llm = FakeLLM([say("")])
    run(Agent(llm, tools, "i am a cat").run(ctx, "x", notes="Things you remember:\n- mia likes tea"))
    system = llm.calls[0]["messages"][0]["content"]
    assert "i am a cat" in system and "mia likes tea" in system
    assert len(llm.calls[0]["tools"]) == 46


def test_tool_call_written_as_text_still_runs():
    from agent import text_call
    names = {"reply_to", "send_message"}
    raw = 'reply_to\n{"name": "reply_to", "arguments": {"message_id": 5, "text": "hey"}}'
    assert text_call(raw, names) == {"function": {"name": "reply_to", "arguments": {"message_id": 5, "text": "hey"}}}
    assert text_call("just chatting {not json}", names) is None
    assert text_call('{"name": "wipe", "arguments": {}}', names) is None


def test_she_does_not_repeat_herself(tools, surface, ctx):
    llm = FakeLLM([call("send_message", text="same old line"), call("send_message", text="same old line!"), say("")])
    agent = Agent(llm, tools, "persona")
    run(agent.run(ctx, "mia: hi"))
    ctx.sent.clear()
    result = run(agent.run(ctx, "mia: hi again"))
    assert result.errors == 1
    assert sum(1 for e in surface.events if e[0] == "send") == 1


def test_broken_tool_call_text_runs_instead_of_being_posted(tools, surface, ctx):
    ctx.offered = None
    raw = 'react\n</tool_call>\n{"name": "react", "arguments": {"message_id": 500, "emoji": "😭"}}\n</tool_call>'
    llm = FakeLLM([say(raw), say("lmao what")])
    run(Agent(llm, tools, "persona").run(ctx, "mia: 😭 cinder"))
    assert ("react", 500, "😭") in surface.events
    assert not any(e[0] == "send" and "tool_call" in e[2] for e in surface.events)


def test_blocked_plain_reply_gets_the_reason_and_one_more_go(tools, surface, ctx):
    tools.memory.log_message(10, 99, "Cinder", "lol no", message_id=1, is_bot=True)
    llm = FakeLLM([say("lol no"), say("ok fine, one more time then")])
    result = run(Agent(llm, tools, "persona").run(ctx, "mia: hi"))
    assert result.sent
    assert "wasn't sent" in llm.calls[1]["messages"][-1]["content"]
