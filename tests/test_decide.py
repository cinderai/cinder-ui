import asyncio

from conftest import FakeLLM, say
from decide import Decider


def run(coro):
    return asyncio.run(coro)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_yes_and_no():
    d = Decider(FakeLLM([say("YES"), say("no.")]))
    assert run(d.should_speak(1, "mia: anyone know a good game")) is True
    assert run(d.should_speak(1, "mia: brb")) is False


def test_cooldown():
    clock = Clock()
    llm = FakeLLM([say("YES"), say("YES")])
    d = Decider(llm, cooldown=30, clock=clock)
    d.mark_spoke(1)
    assert run(d.should_speak(1, "hi")) is False
    assert llm.calls == []
    clock.now += 31
    assert run(d.should_speak(1, "hi")) is True


def test_other_channel():
    d = Decider(FakeLLM([say("YES")]), cooldown=30)
    d.mark_spoke(1)
    assert run(d.should_speak(2, "hi")) is True


def test_llm_error():
    d = Decider(FakeLLM([RuntimeError("x")]))
    assert run(d.should_speak(1, "hi")) is False


def test_check_is_cheap():
    llm = FakeLLM([say("NO")])
    run(Decider(llm).should_speak(1, "hi"))
    assert llm.calls[0]["think"] is False and llm.calls[0]["tools"] is None
