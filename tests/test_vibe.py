import random

import vibe


def test_note_has_mood_and_length(memory):
    text = vibe.note(memory, now=1000.0, rng=random.Random(1))
    assert "Your mood right now" in text and "Personality for this reply" in text


def test_mood_sticks_for_a_while_then_changes(memory):
    first = vibe.current_mood(memory, 1000.0, random.Random(1))
    assert vibe.current_mood(memory, 1000.0 + 3600, random.Random(2)) == first
    moods = {vibe.current_mood(memory, 1000.0 + 3 * 3600 * n, random.Random(n)) for n in range(1, 30)}
    assert len(moods) > 2


def test_replies_vary_in_requested_length():
    rng = random.Random(7)
    seen = {vibe.pick(vibe.LENGTHS, rng) for _ in range(200)}
    assert len(seen) == len(vibe.LENGTHS)


def test_ask_mood_named_and_span():
    import vibe
    assert vibe.ask_mood("be hyper for 30 minutes", "soft") == ("hyper", 30)
    assert vibe.ask_mood("get in a smug mood", "soft")[0] == "smug"
    assert vibe.ask_mood("tell me a joke") is None


def test_ask_mood_random_differs_and_until_not_a_mood():
    import random
    import vibe
    name, minutes = vibe.ask_mood("change your mood till im tired", "soft", random.Random(1))
    assert name != "soft" and minutes == 180


def test_drift_praise_goes_soft_and_holds():
    import random
    import vibe

    class M:
        s = {"mood": "sassy"}
        def get_state(self, k):
            return self.s.get(k)
        def set_state(self, k, v):
            self.s[k] = v

    class R(random.Random):
        def random(self):
            return 0.0

    m = M()
    assert vibe.drift(m, "ily thanks", 1000.0, R()) == "soft"
    assert vibe.drift(m, "shut up", 1100.0, R()) is None
