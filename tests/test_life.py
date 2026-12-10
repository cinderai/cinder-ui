import random
import time

import pytest

import life
from tools import check_send


def at(day, hour):
    return time.mktime((2026, 12, 1 + day, hour, 0, 0, 0, 0, -1))


def none():
    return []


def test_asked_detection():
    for text in ("what are you up to", "wyd", "how are you", "hru cinder", "how's your day"):
        assert life.ASKED.search(text)
    assert not life.ASKED.search("did you see the game last night")


def test_note_has_specifics_when_asked(memory):
    out = life.note(memory, "what are you doing?", at(0, 20), random.Random(1), none)
    assert "specifics" in out and "just replying" in out
    assert out.count("\n- ") >= 3


def test_no_note_when_idle_and_dice_miss(memory):
    class Never:
        def random(self):
            return 0.99
    assert life.note(memory, "pizza is good", at(0, 12), Never(), none) == ""


def test_random_bit_can_fire(memory):
    class Always(random.Random):
        def random(self):
            return 0.0
    out = life.note(memory, "pizza is good", at(0, 12), Always(3), none)
    assert "running bit" in out


def test_state_persists_and_stays_consistent(memory):
    life.note(memory, "wyd", at(0, 20), random.Random(1), none)
    first = life.load(memory, at(0, 20), random.Random(0))
    life.note(memory, "wyd", at(0, 20) + 60, random.Random(99), none)
    second = life.load(memory, at(0, 20), random.Random(0))
    assert first["show"] == second["show"] and first["game"] == second["game"] and first["rival"] == second["rival"]


def test_told_memory_is_repeated(memory):
    life.note(memory, "wyd", at(0, 20), random.Random(1), none)
    out = life.note(memory, "how are you", at(0, 20) + 600, random.Random(2), none)
    assert "already told people" in out


def test_activity_changes_over_hours(memory):
    seen = set()
    for n in range(12):
        state = life.refresh(life.load(memory, at(0, 8), random.Random(n)), at(0, 8) + n * 5 * 3600, random.Random(n))
        seen.add(state["activity"])
    assert len(seen) > 2


def test_daypart_rhythm():
    assert life.daypart(at(0, 2))[0] == "late night"
    assert life.daypart(at(0, 20))[0] == "evening"
    assert "sleepy" in life.daypart(at(0, 3))[1]
    assert "hyper" in life.daypart(at(0, 19))[1]


def test_progress_over_days(memory):
    rng = random.Random(5)
    state = life.fresh(at(0, 10), rng)
    start = (state["show"]["title"], state["game"]["level"], state["game"]["title"])
    life.advance_days(state, at(40, 10), rng)
    assert (state["show"]["title"], state["game"]["level"], state["game"]["title"]) != start
    assert state["events"]
    assert state["show"]["done"] + state["game"]["done"] >= 1 or state["game"]["level"] > start[1]


def test_no_progress_within_a_day():
    rng = random.Random(5)
    state = life.fresh(at(0, 10), rng)
    before = (state["show"]["ep"], state["game"]["level"])
    life.advance_days(state, at(0, 22), rng)
    assert (state["show"]["ep"], state["game"]["level"]) == before


def test_desktop_overrides_activity(memory):
    out = life.note(memory, "wyd", at(0, 12), random.Random(1), lambda: ["steam", "bash"])
    assert "playing something on her own desktop" in out


def test_desktop_failure_is_ignored(memory):
    def boom():
        raise OSError("no ps")
    assert life.desktop_activity(boom) == ""
    assert "Right now you're" in life.note(memory, "wyd", at(0, 12), random.Random(1), boom)


def test_on_mind_opener(memory):
    assert life.on_mind(memory, at(0, 15), random.Random(2), none).startswith("On your mind: ")


@pytest.mark.parametrize("text", ["im just replying a lot", "nothing much, you?", "just vibing", "just chatting lol", "doing my thing", "Just Replying"])
def test_dull_answers_blocked(memory, text):
    with pytest.raises(ValueError, match="dull stock answer"):
        check_send(memory, 1, text)


def test_dull_error_carries_a_specific(memory):
    with pytest.raises(ValueError, match="say something specific like"):
        check_send(memory, 1, "nothing much")


def test_real_answers_pass(memory):
    check_send(memory, 1, "stuck on a boss again, send help and tuna")
    check_send(memory, 1, "i replied to your message earlier")
