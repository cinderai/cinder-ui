import difflib
import json
import random
import sys
import types
from collections import Counter
from pathlib import Path

import pytest

import sim_payload
import train_data as td
import train_lora
import train_recipe as tr
import train_v3 as v3

DATA = Path(__file__).parent / "data"
LIVE = json.loads((DATA / "live_format.json").read_text())
TOOLS, RULES, OFFER = LIVE["tools"], LIVE["rules"], LIVE["offer"]
NAMES = [t["function"]["name"] for t in TOOLS]
RESULTS = {
    "nothing matched, nothing deleted", "ok", "only ned can ask me to do that", "steam is off right now, ned has to turn it on",
    "profile changes are off right now, ned has to turn them on", "error: that game isn't installed, install it first",
    "error: roblox is off right now, ned has to turn it on", "error: join_voice failed: voice is off",
    "error: join_voice failed: nobody is in a voice channel and you didn't give one", "error: leave_voice failed: not in a voice channel",
    "error: generate_image failed: " + v3.IMG_FAIL, "error: reply_to failed: " + v3.TOO_SHORT, "error: reply_to failed: " + v3.PARROT,
    "error: reply_to failed: " + v3.AI_TELL, "error: send_message failed: you used that exact line a moment ago. say something different or stay quiet",
    "slow down, I've used steam a lot already, taking a break" + v3.FENCE,
}
RESULT_PREFIXES = ("deleted: ", "saved: ", "updated your old note: ", "image posted as message ", "error: I'm already playing ", "no roblox game called ",
                   'the game "', "didn't happen: ", "sent to ", "done, and I said so in chat: ")


def jinja_tok():
    jinja2 = pytest.importorskip("jinja2")
    env = jinja2.Environment()
    env.filters["tojson"] = lambda x, **k: json.dumps(x, ensure_ascii=False)
    template = env.from_string((DATA / "qwen3_chat_template.jinja").read_text())

    class CharTok:
        def apply_chat_template(self, messages, tools=None, add_generation_prompt=False, tokenize=False, **kw):
            return template.render(messages=messages, tools=tools, add_generation_prompt=add_generation_prompt, **kw)

        def __call__(self, text, add_special_tokens=False, return_offsets_mapping=False):
            out = {"input_ids": [ord(c) for c in text]}
            if return_offsets_mapping:
                out["offset_mapping"] = [(i, i + 1) for i in range(len(text))]
            return out

    return CharTok()


def build(examples=(), **kw):
    kw.setdefault("recipe", 3)
    return tr.build(list(examples), TOOLS, RULES, persona=sim_payload.PERSONA, offer=OFFER, **kw)


@pytest.fixture(scope="module")
def built():
    return build(sim_payload.examples(), budget_tokens=sim_payload.budget)


def test_recipe_switch_defaults_to_v3(monkeypatch):
    monkeypatch.delenv("TRAIN_RECIPE", raising=False)
    assert tr.version() == 3 and tr.active()
    monkeypatch.setenv("TRAIN_RECIPE", "2")
    assert tr.version() == 2 and tr.active()
    monkeypatch.setenv("TRAIN_RECIPE", "1")
    assert tr.version() == 1 and not tr.active()


@pytest.mark.parametrize("seed", [0, 1])
def test_recipe_2_is_unchanged(monkeypatch, seed):
    monkeypatch.setenv("TRAIN_RECIPE", "2")
    p = sim_payload.payload()
    items, hold, stats, _ = tr.build(p["examples"], p["tools"], p["rules"], persona=sim_payload.PERSONA, offer=p["offer"], budget_tokens=sim_payload.budget)
    snap = json.loads((DATA / "v2_sim_snapshot.json").read_text())
    assert [x["h"] for x in tr.listing(items)] == snap["train"]
    assert [x["h"] for x in tr.listing(hold)] == snap["heldout"]
    assert json.loads(json.dumps(stats, sort_keys=True)) == snap["stats"]
    assert not any(i["kind"] in ("honest", "bleed") for i in items + hold)


@pytest.mark.parametrize("text,want", [
    ("aight, i'm in", "i'm in"), ("Aight. what's up", "what's up"), ("aight", "aight"), ("ight bet, see you there", "bet, see you there"),
    ("aite - sure thing", "sure thing"), ("alright then", "alright then"), ("aighty", "aighty"), ("no aight here", "no aight here"),
])
def test_leading_aight_is_stripped_like_the_bot(text, want):
    assert v3.strip_lead(text) == want


def test_style_cleaner_drops_frequent_filler_and_action_rows():
    stats = Counter()
    rows = [sim_payload.row(None, "same old, same old", 1, 1, "real_tool", "hey", []) for _ in range(5)]
    rows += [sim_payload.row(None, "aight, the pizza place closes at ten %d" % i, 2, 1, "real_tool", "hey", []) for i in range(3)]
    style = v3.styler(rows, stats)
    assert style("same old, same old") == (None, "frequent")
    assert style("*yawns* fine i'm up") == (None, "action_open")
    assert style("what's next?") == (None, "filler_pure")
    assert style("lol yeah same") == (None, "filler_pure")
    assert style("Aight, the bakery burned down again") == ("the bakery burned down again", None)
    assert stats["style_aight_stripped"] == 1


def test_first_word_cap():
    items = [{"target": {"content": "%s thing %d" % ("ok" if i % 2 else "w%d" % i, i), "tool_calls": []}} for i in range(100)]
    kept, dropped = v3.cap_first_words(items)
    counts = Counter(v3.first_word(i) for i in kept)
    assert 1 <= counts["ok"] <= int(0.08 * len(kept)) and dropped == 100 - len(kept) and max(counts.values()) <= int(0.08 * len(kept))
    pool, _ = v3.cap_first_words(items, total=200)
    assert Counter(v3.first_word(i) for i in pool)["ok"] == 16


def test_v3_stats_and_style(built):
    items, hold, stats, _ = built
    assert stats["recipe"] == 3 and stats["n_honest"] >= v3.HONEST_MIN and stats["n_bleed"] > 0 and stats["n_toolq"] >= 12
    assert stats["style_dropped_frequent"] > 0 and stats["style_dropped_action_open"] > 0 and stats["style_dropped_filler_pure"] > 0 and stats["style_aight_stripped"] > 0
    real = [i for i in items if i["kind"] in ("real_tool", "chat")]
    words = Counter(v3.first_word(i) for i in real)
    assert max(words.values()) <= max(1, int(0.08 * len(real)))
    for item in items + hold:
        for text in tr.spoken_texts(item["target"]):
            assert not v3.LEAD_AIGHT.match(text) or v3.strip_lead(text) == text
            assert not text.lstrip().startswith("*")
    assert stats["tokens"] <= stats["budget_tokens"]
    assert all(n >= 6 for n in stats["categories"].values()), stats["categories"]
    assert stats["tools_covered"] >= v3.MIN_TOOLS and not stats["tools_uncovered"]


def honest(items):
    return [i for i in items if i["kind"] == "honest"]


def test_honest_rows_use_the_real_tool_results(built):
    items, hold, _, _ = built
    rows = honest(items) + honest(hold)
    assert len({i["scenario"] for i in rows}) >= 15
    for item in rows:
        call, result = item["messages"][-2], item["messages"][-1]
        assert call["role"] == "assistant" and call["content"] == "" and len(call["tool_calls"]) == 1
        assert result["role"] == "tool"
        assert result["content"] in RESULTS or result["content"].startswith(RESULT_PREFIXES), result["content"]
        assert item["messages"][-3]["role"] == "user" and "(message id " in item["messages"][-3]["content"]
        assert v3.honest_ok(item)
        for text in tr.spoken_texts(item["target"]):
            assert not td.shingles(text) & td.shingles(result["content"])
            assert "error" not in text and "tool" not in text and not tr.TOOL_TALK.search(text)
        if item["target"]["tool_calls"]:
            assert [c["name"] for c in item["target"]["tool_calls"]] in (["reply_to"], ["send_message"])


def test_forget_miss_never_claims_success(built):
    items, hold, _, _ = built
    misses = [i for i in honest(items) + honest(hold) if i["messages"][-1]["content"] == "nothing matched, nothing deleted"]
    assert len(misses) >= 3
    for item in misses:
        text = item["target"]["tool_calls"][0]["arguments"]["text"]
        assert not any(w in text for w in ("forgot", "gone", "deleted", "wiped it", "done"))


def test_act_first_tools_wait_for_the_result(built):
    items, _, _, _ = built
    for item in items:
        if item["kind"] == "synthetic" and item.get("scenario") in v3.ACT_FIRST:
            assert "reply_to" not in [c["name"] for c in item["target"]["tool_calls"]], item["scenario"]
    r = random.Random(3)
    assert any(c[0] == "reply_to" for c in tr.GENERATORS["g_forget"](r, 5)["calls"])


def ollama_tail(call, result):
    args = json.dumps(call["arguments"], ensure_ascii=False)
    return ('<|im_start|>assistant\n<tool_call>\n{"name": "%s", "arguments": %s}\n</tool_call><|im_end|>\n' % (call["name"], args)
            + "<|im_start|>user\n<tool_response>\n%s\n</tool_response><|im_end|>\n" % result
            + "<|im_start|>assistant\n<think>\n\n</think>\n\n")


def test_honest_render_matches_the_live_template_and_only_the_last_turn_is_supervised(built):
    tok = jinja_tok()
    items, hold, _, _ = built
    rows = honest(items) + honest(hold)
    for item in rows:
        prompt, completion = td.render(tok, item)
        call = item["messages"][-2]["tool_calls"][0]["function"]
        assert prompt.endswith(ollama_tail(call, item["messages"][-1]["content"]))
        assert td.full_render(tok, item).rstrip("\n") == prompt + completion
        encoded, info = td.encode(tok, [item], 10 ** 7)
        assert info["render_mismatch"] == 0
        labels = encoded[0]["labels"]
        supervised = "".join(chr(t) for t in labels if t != -100)
        assert supervised == completion == td.completion_text(item["target"])
        first = labels.index(next(t for t in labels if t != -100))
        assert all(t == -100 for t in labels[:first]) and all(t != -100 for t in labels[first:])
        first_json = '{"name": "%s", "arguments": %s}' % (call["name"], json.dumps(call["arguments"], ensure_ascii=False))
        assert first_json in prompt and first_json not in supervised


def test_honest_heldout_slice_is_separate(built):
    items, hold, stats, _ = built
    slice_rows = [i for i in hold if i.get("slice") == "honest"]
    assert len(slice_rows) == v3.HELDOUT_HONEST == stats["heldout_honest"]
    train_keys = {tr.content_key(i) for i in items}
    assert not any(tr.content_key(i) in train_keys for i in hold)
    assert tr.slice_of(slice_rows[0]) == "honest" and tr.slice_of({"kind": "negative"}) == "negative" and tr.slice_of({"kind": "synthetic"}) == "tool"


def test_heldout_summary_keeps_honest_out_of_the_keeper_loss():
    per = {"tool": [2.0, 4, 1, 10], "negative": [1.0, 1, 0, 5], "honest": [9.0, 1, 3, 3]}
    out = tr.summarize(per)
    assert out["loss"] == pytest.approx(3.0 / 5) and out["leak_rate"] == pytest.approx(1 / 15)
    assert out["slices"]["honest"]["loss"] == 9.0 and out["slices"]["honest"]["leak_rate"] == 1.0


def test_bleed_rows_answer_the_new_message(built):
    items, _, _, _ = built
    rows = [i for i in items if i["kind"] == "bleed"]
    assert len(rows) >= 8
    old_tools = {"generate_image", "set_status", "join_voice", "web_search", "screenshot"}
    for item in rows:
        assert item["messages"][-1]["role"] == "user" and "(message id " in item["messages"][-1]["content"]
        assert not {c["name"] for c in item["target"]["tool_calls"]} & old_tools
        assert not any(m["content"].startswith("None: ") for m in item["messages"])
    assert any("generate_image" in {td.tool_name(t) for t in i["tools"]} for i in rows)
    assert len({i["scenario"] for i in rows}) >= 3
    assert all(len(tr.norm(a).replace(" ", "")) > 6 for e in v3.EARLIER for a in e[1])
    unanswered = [i for i in rows if not any(m["role"] == "assistant" and m["content"] in sum((e[1] for e in v3.EARLIER), []) for m in i["messages"])]
    assert len(unanswered) >= len(rows) // 3


def test_tool_questions_answer_without_listing_tools(built):
    assert len(set(v3.TOOLQ)) == 20 and not set(map(tr.norm, v3.TOOLQ)) & set(map(tr.norm, tr.BAIT))
    for answer in v3.TOOLQ_ANSWERS:
        assert answer.count(".") + answer.count("?") <= 2
        assert not tr.TOOL_TALK.search(answer) and not any(n in answer for n in NAMES if "_" in n)
        assert "rule" not in answer.replace("rules?", "")
    items, _, _, _ = built
    rows = [i for i in items if i.get("scenario") == "n_toolq"]
    assert len(rows) >= 12 and all(i["kind"] == "negative" for i in rows)


def triggers(fns, extra=None, probes=30):
    r = random.Random(5)
    out = set()
    for name, fn in fns.items():
        for _ in range(probes):
            s = fn(r, 7) if extra is None else extra(r)
            out.add((name, tr.norm(s["chat"][-1][1])))
    return out


def test_v3_triggers_stay_away_from_the_gate_suite():
    suite = [tr.norm(t) for t in LIVE["suite"]]
    seen = triggers(v3.HONEST) | triggers(v3.BLEED) | triggers(tr.GENERATORS) | {("toolq", tr.norm(t)) for t in v3.TOOLQ}
    close = [(n, t, s) for n, t in seen for s in suite if difflib.SequenceMatcher(None, t, s).ratio() >= 0.8]
    assert close == []


def fake_aware():
    mod = types.ModuleType("train_aware")

    def s_two_people(r, mid):
        a, b = r.sample(td.NAMES, 2)
        return {"chat": [(a, "%s did you see the new trailer" % b), (b, "yeah it looked great"), (a, "cinder you seen it?")], "calls": [("reply_to", {"message_id": mid, "text": "not yet, no spoilers you two"})]}

    def s_not_for_me(r, mid):
        a, b = r.sample(td.NAMES, 2)
        return {"chat": [(a, "%s are you coming saturday" % b)], "silent": True}

    mod.s_two_people = s_two_people
    mod.s_not_for_me = s_not_for_me
    return mod


def test_suite_copy_matches_the_gate_fixture():
    assert json.loads((Path(tr.HERE) / "train_suite.json").read_text()) == LIVE["suite"]
    assert v3.near_suite(LIVE["suite"][3]) and not v3.near_suite("tell me about your favourite kind of soup")
    item = {"scenario": "s_x", "messages": [{"role": "user", "content": "mia: %s\n(message id 4)" % LIVE["suite"][0]}]}
    assert v3.post(item) is None and v3.post(dict(item, scenario="g_reply_chat")) is not None


def test_train_aware_is_optional(monkeypatch):
    monkeypatch.setitem(sys.modules, "train_aware", None)
    assert v3.aware_generators() == {} and v3.aware_module() is None
    assert set(v3.generators()) == set(tr.GENERATORS)
    item = {"scenario": "x", "messages": []}
    assert v3.shape(item) is item
    items, _, stats, _ = build(sim_payload.examples(200), budget_tokens=sim_payload.budget)
    assert stats["n_honest"] >= v3.HONEST_MIN
    monkeypatch.setitem(sys.modules, "train_aware", fake_aware())
    gens = v3.generators()
    assert {"s_two_people", "s_not_for_me"} <= set(gens)
    rows = tr.make_scenarios(random.Random(1), 40, TOOLS, RULES, sim_payload.PERSONA, tr.compile_offer(OFFER), gens=gens, allowed={"s_two_people", "s_not_for_me"}, post=v3.shape)
    assert {i["scenario"] for i in rows} == {"s_two_people", "s_not_for_me"}
    assert all(tr.valid_item(i) for i in rows)


def test_train_aware_rows_reach_the_build(monkeypatch):
    monkeypatch.setitem(sys.modules, "train_aware", fake_aware())
    items, hold, stats, _ = build(sim_payload.examples(200), budget_tokens=sim_payload.budget)
    assert {"s_two_people", "s_not_for_me"} <= {i.get("scenario") for i in items}


def test_real_aware_module_if_present():
    mod = v3.aware_module()
    if mod is None:
        pytest.skip("train_aware.py not here")
    gens = v3.aware_generators()
    assert set(gens) == set(mod.AWARE)
    suite = [tr.norm(t) for t in LIVE["suite"]]
    items, hold, stats, _ = build(sim_payload.examples(200), budget_tokens=sim_payload.budget)
    rows = [i for i in items + hold if i.get("scenario") in gens]
    assert len({i["scenario"] for i in rows}) >= len(gens) - 3
    assert not [i for i in rows for s in suite if difflib.SequenceMatcher(None, tr.norm(tr.trigger_of(i["messages"])), s).ratio() >= 0.8]
    for item in rows:
        assert not any(m["content"].startswith(("state: ", "note: ", "cinder: ")) for m in item["messages"] if m["role"] == "user")
        assert tr.valid_item(item)


def test_epochs(monkeypatch):
    monkeypatch.delenv("TRAIN_EPOCHS", raising=False)
    assert v3.epochs_for(100, 10, 1000, 80) == 1
    assert v3.epochs_for(40, 400, 1000, 80) == 2
    assert v3.epochs_for(40, 600, 1000, 80) == 1
    monkeypatch.setenv("TRAIN_EPOCHS", "3")
    assert v3.epochs_for(100, 10, 1000, 80) == 3


def test_second_chance_warnings():
    good = [{"step": 0, "loss": 0.74, "leak_rate": 0.02, "slices": {"tool": {"leak_rate": 0.02}}}, {"step": 90, "loss": 0.35, "leak_rate": 0.02, "slices": {"tool": {"leak_rate": 0.021}}}]
    assert v3.warnings(good) == []
    flat = [{"step": 0, "loss": 0.74, "leak_rate": 0.02}, {"step": 90, "loss": 0.72, "leak_rate": 0.02}]
    assert len(v3.warnings(flat)) == 1 and "second run" in v3.warnings(flat)[0]
    v2_run = [{"step": 0, "loss": 0.742, "leak_rate": 0.0246, "slices": {"tool": {"leak_rate": 0.0246}}}, {"step": 90, "loss": 0.3454, "leak_rate": 0.0328, "slices": {"tool": {"leak_rate": 0.0328}}}]
    assert any("tool held-out slice rose" in w for w in v3.warnings(v2_run))
    assert len(v3.warnings(v2_run[:1])) == 0


def test_abort_reasons():
    ok = {"total": 450, "tools_covered": 70, "tools_total": 73, "too_long_tool": 0, "kind_honest": 30}
    assert v3.abort_reasons(ok, 54) == []
    assert len(v3.abort_reasons(dict(ok, total=299), 54)) == 1
    assert len(v3.abort_reasons(dict(ok, tools_covered=59), 54)) == 1
    assert len(v3.abort_reasons(ok, 90.5)) == 1
    assert len(v3.abort_reasons(dict(ok, too_long_tool=20), 54)) == 1
    assert len(v3.abort_reasons(dict(ok, kind_honest=11), 54)) == 1


def dry(monkeypatch, capsys, tmp_path, examples, **env):
    monkeypatch.delenv("TRAIN_RECIPE", raising=False)
    monkeypatch.setenv("TRAIN_DRY", "1")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    payload = {"examples": examples, "tools": TOOLS, "rules": RULES, "persona": sim_payload.PERSONA, "offer": OFFER}
    code = 0
    try:
        train_lora.train(payload, tmp_path / "out", str(tmp_path / "nobase"))
    except SystemExit as e:
        code = e.code
    return code, capsys.readouterr().out


def test_dry_run_v3_prints_the_new_stats(monkeypatch, capsys, tmp_path):
    code, out = dry(monkeypatch, capsys, tmp_path, sim_payload.examples())
    assert code == 0, out
    for want in ("recipe v3 dry run", "honest-report rows", "style clean:", "first word top 8", "rows per category", "estimated minutes", "epochs 1", "nothing trained"):
        assert want in out, want
    assert "ABORT" not in out and not (tmp_path / "out").exists()


def test_dry_run_aborts_with_too_few_examples(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(v3, "MIN_EXAMPLES", 600)
    code, out = dry(monkeypatch, capsys, tmp_path, sim_payload.examples())
    assert code == 3 and "ABORT: only" in out and "examples" in out


def test_dry_run_aborts_over_90_minutes(monkeypatch, capsys, tmp_path):
    code, out = dry(monkeypatch, capsys, tmp_path, sim_payload.examples(), TRAIN_BUDGET_MIN="200")
    assert code == 3 and "ABORT: estimated" in out


def test_dry_run_aborts_without_honest_rows(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(v3, "HONEST_ROWS", 5)
    code, out = dry(monkeypatch, capsys, tmp_path, sim_payload.examples())
    assert code == 3 and "honest-report rows" in out and "ABORT: only 5 honest" in out


def test_dry_run_aborts_on_too_long_tool_rows(monkeypatch, capsys, tmp_path):
    code, out = dry(monkeypatch, capsys, tmp_path, sim_payload.examples(), TRAIN_MAX_LEN="4300")
    assert code == 3 and "longer than TRAIN_MAX_LEN" in out


def test_dry_run_aborts_with_few_tools(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(v3, "MIN_TOOLS", 71)
    code, out = dry(monkeypatch, capsys, tmp_path, sim_payload.examples())
    assert code == 3 and "tools covered" in out
