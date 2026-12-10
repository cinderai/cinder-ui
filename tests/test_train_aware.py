import random
import re

import pytest

import train_aware
import train_data

TOOLS = train_data.json.loads((train_data.Path(__file__).parent / "data" / "tool_schemas.json").read_text())["tools"]
RULES = train_data.json.loads((train_data.Path(__file__).parent / "data" / "tool_schemas.json").read_text())["rules"]
PERSONA = "You are Cinder, a cat girl."


def run(fn, seed):
    return fn(random.Random(seed), 4242)


def test_there_are_at_least_twelve_scenarios():
    assert len(train_aware.AWARE) >= 12
    assert all(name.startswith("s_aware_") for name in train_aware.AWARE)


def test_registered_in_train_data():
    assert set(train_aware.AWARE) <= set(train_data.SCENARIOS)


@pytest.mark.parametrize("name", sorted(train_aware.AWARE))
def test_deterministic_and_well_formed(name):
    fn = train_aware.AWARE[name]
    for seed in range(20):
        a, b = run(fn, seed), run(fn, seed)
        assert a == b
        assert a["chat"]
        assert a.get("silent") or a["calls"]
        for who, text in a["chat"]:
            assert isinstance(who, str) and isinstance(text, str) and text
        if a.get("silent"):
            assert not a.get("calls")
        for tool, args in a.get("calls", []):
            assert tool == "reply_to" and args["message_id"] == 4242 and len(args["text"]) > 4


def test_silent_scenarios_exist_and_are_silent():
    silent = [n for n in train_aware.AWARE if run(train_aware.AWARE[n], 1).get("silent")]
    assert len(silent) >= 3


def test_honest_scenarios_report_the_failure():
    for name in ["s_aware_honest_forget", "s_aware_honest_join", "s_aware_honest_dm"]:
        sc = run(train_aware.AWARE[name], 3)
        results = [t for who, t in sc["chat"] if who == "note"]
        assert results and ("nothing matched" in results[0] or "error:" in results[0])
        assert "Tell them what really happened" in results[0]
        said = sc["calls"][0][1]["text"].lower()
        assert any(w in said for w in ["couldn't", "didn't", "can't", "nothing", "don't have"])
        assert "done" not in said


def test_pre_run_scenarios_answer_with_one_short_honest_line():
    for name in ["s_aware_pre_browser", "s_aware_pre_search", "s_aware_pre_window"]:
        for seed in range(30):
            sc = run(train_aware.AWARE[name], seed)
            notes = [t for who, t in sc["chat"] if who == "note"]
            assert len(notes) == 1 and notes[0].startswith("You already")
            assert len(sc["calls"]) == 1 and sc["calls"][0][0] == "reply_to"
            text = sc["calls"][0][1]["text"]
            assert len(text.split()) <= 12 and "\n" not in text


def test_no_repeat_scenarios_differ_from_her_last_line():
    for name in ["s_aware_no_repeat", "s_aware_no_repeat_answer"]:
        for seed in range(30):
            sc = run(train_aware.AWARE[name], seed)
            mine = [t for who, t in sc["chat"] if who == "cinder"]
            assert sc["calls"][0][1]["text"] not in mine


def test_state_block_format():
    who, text = train_aware.state(("mia", "you (reply)"), [("mia", 8), ("bob", 50)], ("bob", "which map", 50), ["map"], ("40s", "mia", "ice map"))
    assert who == "state"
    assert text.startswith("Conversation state (worked out from the chat):\ntalking: ")
    assert "talking: mia (8s), bob (50s) | now: mia -> you (reply)" in text
    assert "open question: bob \"which map\" unanswered 50s" in text
    assert "(don't repeat)" in text


def test_synthetic_items_are_shaped():
    items = train_data.make_synthetic(random.Random(5), 400, TOOLS, RULES, PERSONA)
    aware = [i for i in items if i["scenario"] in train_aware.AWARE]
    assert len(aware) > 10
    assert {i["scenario"] for i in aware} >= {"s_aware_honest_forget", "s_aware_silent_pair"}
    for item in aware:
        roles = [m["role"] for m in item["messages"]]
        assert roles[0] == "system"
        for m in item["messages"]:
            if m["role"] == "user":
                assert not m["content"].startswith(("state: ", "note: ", "cinder: "))
        users = [m for m in item["messages"] if m["role"] == "user"]
        assert users[-1]["content"].count("(message id") == 1
        assert sum(m["content"].count("(message id") for m in users) == 1
        if item["scenario"].startswith("s_aware_honest_") and item["scenario"] != "s_aware_honest_no_action":
            assert "You already ran" in item["messages"][0]["content"]
            assert item["messages"][-1]["role"] == "user"
        if item["kind"] == "silent":
            assert not item["target"]["tool_calls"] and not item["target"]["content"]


def test_register_is_idempotent():
    before = train_data.make_synthetic
    train_aware.register(vars(train_data))
    assert train_data.make_synthetic is before


def test_state_goes_into_the_system_prompt():
    items = train_data.make_synthetic(random.Random(9), 300, TOOLS, RULES, PERSONA)
    aware = [i for i in items if i["scenario"] in train_aware.AWARE]
    assert aware and all("Conversation state" in i["messages"][0]["content"] for i in aware if i["scenario"] in ("s_aware_honest_no_action",) or not i["scenario"].startswith("s_aware_honest_"))


@pytest.mark.parametrize("name", sorted(train_aware.VOICE))
def test_voice_scenarios_are_well_formed(name):
    fn = train_aware.VOICE[name]
    for seed in range(20):
        a, b = run(fn, seed), run(fn, seed)
        assert a == b
        assert a["chat"] and a["calls"]
        assert a["calls"][-1][0] == "reply_to" and len(a["calls"][-1][1]["text"]) > 3
        for tool, args in a["calls"][:-1]:
            assert tool == "set_voice"
            if args.get("reset"):
                assert set(args) == {"reset"}
            else:
                assert 0.5 <= args.get("pitch", 1) <= 2.0 and 0.6 <= args.get("speed", 1) <= 1.6


def test_voice_scenarios_registered_and_used():
    assert len(train_aware.VOICE) == 6
    assert set(train_aware.VOICE) <= set(train_data.SCENARIOS)
    items = train_data.make_synthetic(random.Random(3), 600, TOOLS, RULES, PERSONA)
    seen = {i["scenario"] for i in items if i["scenario"] in train_aware.VOICE}
    assert len(seen) >= 4
    for item in items:
        if item["scenario"] in train_aware.VOICE and item["scenario"] != "s_voice_text_channel":
            assert item["target"]["tool_calls"][0]["name"] == "set_voice"
            assert "set_voice" in [t["function"]["name"] for t in item["tools"]]



@pytest.mark.parametrize("name", sorted(train_aware.CTX))
def test_context_scenarios_are_well_formed(name):
    fn = train_aware.CTX[name]
    for seed in range(20):
        a, b = run(fn, seed), run(fn, seed)
        assert a == b
        assert a["chat"] and a["calls"]
        assert a["calls"][-1][0] == "reply_to" and len(a["calls"][-1][1]["text"]) > 3
        for tool, args in a["calls"][:-1]:
            assert tool in ("keep_messages", "drop_messages")
            assert args["ids"] and all(isinstance(i, int) for i in args["ids"])


def test_context_scenarios_registered_and_shaped():
    assert len(train_aware.CTX) == 4
    assert set(train_aware.CTX) <= set(train_data.SCENARIOS)
    items = train_data.make_synthetic(random.Random(5), 800, TOOLS, RULES, PERSONA)
    seen = {i["scenario"] for i in items if i["scenario"] in train_aware.CTX}
    assert len(seen) >= 3
    for item in items:
        sc = item["scenario"]
        if sc not in train_aware.CTX and sc not in train_aware.AWARE:
            continue
        system = item["messages"][0]["content"]
        assert "context: ~" in system and "limit 8192" in system
        if sc in ("s_ctx_drop_spam", "s_ctx_keep_asked"):
            assert "your context is about" in system
            assert item["target"]["tool_calls"][0]["name"] in ("drop_messages", "keep_messages")
        if sc == "s_ctx_low_pressure":
            assert "drop_messages" not in system
            assert [c["name"] for c in item["target"]["tool_calls"]] == ["reply_to"]


@pytest.mark.parametrize("name", sorted(train_aware.FILTER))
def test_filter_scenarios_are_well_formed(name):
    fn = train_aware.FILTER[name]
    for seed in range(30):
        a, b = run(fn, seed), run(fn, seed)
        assert a == b
        notes = [c for who, c in a["chat"] if who == "note"]
        assert len(notes) == 1 and "filtered (" in notes[0] and "it was not sent" in notes[0]
        assert len(a["calls"]) == 1
        tool, args = a["calls"][0]
        assert tool == "reply_to" and 3 < len(args["text"]) <= 60
        assert "filtered" in args["text"] or "blocked" in args["text"] or "didn't go through" in args["text"]
        assert not re.search(r"\d{3}|@|\.com", args["text"])


def test_filter_scenarios_registered_and_used():
    assert len(train_aware.FILTER) == 3
    assert set(train_aware.FILTER) <= set(train_data.SCENARIOS)
    items = train_data.make_synthetic(random.Random(5), 900, TOOLS, RULES, PERSONA)
    seen = {i["scenario"] for i in items if i["scenario"] in train_aware.FILTER}
    assert seen == set(train_aware.FILTER)
    for item in items:
        if item["scenario"] in train_aware.FILTER:
            assert item["target"]["tool_calls"][0]["name"] == "reply_to"
            assert "it was not sent" in item["messages"][0]["content"]


WINDOW_ACTIONS = {"fullscreen", "unfullscreen", "maximize", "unmaximize", "minimize", "restore", "raise", "lower", "move", "resize", "tile_left", "tile_right", "center", "always_on_top"}


@pytest.mark.parametrize("name", sorted(train_aware.WIN))
def test_window_scenarios_are_well_formed(name):
    fn = train_aware.WIN[name]
    for seed in range(30):
        a, b = run(fn, seed), run(fn, seed)
        assert a == b
        assert a["calls"][-1][0] == "reply_to" and len(a["calls"][-1][1]["text"]) > 3
        notes = [t for who, t in a["chat"] if who == "note"]
        assert len(notes) == 1 and notes[0].startswith(train_aware.WIN_HEAD)
        assert len(notes[0]) <= 600
        for tool, args in a["calls"][:-1]:
            assert tool == "desktop_window"
            assert args["action"] in WINDOW_ACTIONS and args["window"]


def test_window_scenarios_registered_and_used():
    assert len(train_aware.WIN) == 4
    assert set(train_aware.WIN) <= set(train_data.SCENARIOS)
    items = train_data.make_synthetic(random.Random(5), 900, TOOLS, RULES, PERSONA)
    seen = {i["scenario"] for i in items if i["scenario"] in train_aware.WIN}
    assert len(seen) >= 3
    for item in items:
        if item["scenario"] in train_aware.WIN:
            assert train_aware.WIN_HEAD in item["messages"][0]["content"]
            names = [c["name"] for c in item["target"]["tool_calls"]]
            for tool in names:
                assert tool in [t["function"]["name"] for t in item["tools"]]


def test_stream_view_names_the_blocked_window_when_hidden():
    for seed in range(40):
        out = run(train_aware.s_win_stream_view, seed)
        note = [t for who, t in out["chat"] if who == "note"][0]
        if "hidden right now" in note:
            assert "[blocked: hides your stream]" in note
            assert len(out["calls"]) == 1 and out["calls"][0][0] == "reply_to"
            assert "Discord" not in note and "closed" in note
        else:
            assert "stream viewers can see" in note and len(out["calls"]) == 1


@pytest.mark.parametrize("name", sorted(train_aware.SIT))
def test_situation_scenarios_are_well_formed(name):
    fn = train_aware.SIT[name]
    for seed in range(30):
        a, b = run(fn, seed), run(fn, seed)
        assert a == b
        notes = [c for who, c in a["chat"] if who == "note"]
        assert notes and all(len(n) <= 700 for n in notes)
        assert a["chat"][-1][0] != "note" or name == "s_sit_two_asks"
        assert len(a["calls"]) == 1
        tool, args = a["calls"][0]
        assert tool == "reply_to" and args["message_id"] == 4242 and 8 < len(args["text"]) <= 90


def test_situation_screen_answers_from_the_note():
    for seed in range(30):
        sc = run(train_aware.s_sit_screen, seed)
        notes = " ".join(c for who, c in sc["chat"] if who == "note")
        said = sc["calls"][0][1]["text"].lower()
        if "hidden because a private window" in notes:
            assert "hidden" in said
        else:
            assert "watching" in notes and "you are playing" in notes
            assert not any(w in said for w in ["hidden", "can't show"])


def test_situation_two_asks_names_both_in_one_reply():
    for seed in range(30):
        sc = run(train_aware.s_sit_two_asks, seed)
        note = [c for who, c in sc["chat"] if who == "note"][0]
        assert note.startswith("Two people talked to you at almost the same time")
        said = sc["calls"][0][1]["text"]
        names = [who for who, _ in sc["chat"] if who != "note"]
        assert len(set(names)) == 2 and all(n + ":" in said for n in names)
        assert len(sc["calls"]) == 1


def test_situation_busy_says_so_in_one_short_line():
    for seed in range(30):
        sc = run(train_aware.s_sit_busy_pictures, seed)
        notes = [c for who, c in sc["chat"] if who == "note"]
        assert any("busy: making pictures" in n for n in notes) and any("You're busy right now" in n for n in notes)
        said = sc["calls"][0][1]["text"].lower()
        assert any(w in said for w in ["sec", "minute", "hang on"])


def test_situation_share_announce_mentions_where_to_watch():
    for seed in range(30):
        sc = run(train_aware.s_sit_share_announce, seed)
        notes = " ".join(c for who, c in sc["chat"] if who == "note")
        assert "turned your screen share on yourself" in notes
        said = sc["calls"][0][1]["text"].lower()
        assert "activity" in said or "rocket" in said


def test_situation_scenarios_registered_and_shaped():
    assert len(train_aware.SIT) == 4
    assert set(train_aware.SIT) <= set(train_data.SCENARIOS)
    items = train_data.make_synthetic(random.Random(7), 900, TOOLS, RULES, PERSONA)
    seen = {i["scenario"] for i in items if i["scenario"] in train_aware.SIT}
    assert seen == set(train_aware.SIT)
    for item in items:
        if item["scenario"] in train_aware.SIT:
            system = item["messages"][0]["content"]
            assert "Situation:" in system or "talked to you at almost the same time" in system
            assert item["target"]["tool_calls"][0]["name"] == "reply_to"
