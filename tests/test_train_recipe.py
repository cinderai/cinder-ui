import json
import random
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pytest

import train_data
import train_lora
import train_recipe as tr
from train_scales import schema_valid

DATA = Path(__file__).parent / "data"
LIVE = json.loads((DATA / "live_format.json").read_text())
TOOLS = LIVE["tools"]
RULES = LIVE["rules"]
OFFER = LIVE["offer"]
NAMES = [t["function"]["name"] for t in TOOLS]
PERSONA = "You are Cinder, a cat girl.\n\nShe has gray hair and a dark hoodie.\n"


def real(text, mid=501, user=7, kind="real_tool", trigger="hey there", history=()):
    system = PERSONA.strip() + "\n\n" + RULES + "\n\nRight now it is Monday, March 02, 2026, 4:05 PM (ned's time, US Central). In UTC it is 22:05. The year is 2026. Use this for any time, date, age or how-long-ago question, never guess and never say it is an older year."
    turns = [{"role": "system", "content": system}] + list(history)
    if kind == "real_tool":
        turns.append({"role": "user", "content": "user1: %s\n(message id %d)" % (trigger, mid)})
        turns.append({"role": "assistant", "content": "", "tool_calls": [{"type": "function", "function": {"name": "reply_to", "arguments": {"message_id": mid, "text": text}}}]})
    else:
        turns.append({"role": "user", "content": "user1: %s" % trigger})
        turns.append({"role": "assistant", "content": text})
    return {"messages": turns, "kind": kind, "user": user}


def history(n):
    return [{"role": "user", "content": "user%d: some earlier line number %d" % (1 + i % 2, i)} for i in range(n)]


REPLIES = ["that sounds like a plan honestly", "no way you actually did that", "ok but who invited you", "i'm going to pretend i didn't see that",
           "you always say that and then vanish", "fine, but you owe me snacks", "that's the worst idea i've heard today", "send a picture or it didn't happen"]


def real_set(n=120, users=4):
    out = []
    for i in range(n):
        text = "%s %d times" % (REPLIES[i % len(REPLIES)], i)
        kind = "real_tool" if i % 4 else "text"
        out.append(real(text, mid=1000 + i, user=100 + i % users, kind=kind, trigger=["how was your day", "draw me something", "join vc", "lol"][i % 4], history=history(i % 3)))
    return out


def build(examples=(), budget=None, **kw):
    kw.setdefault("recipe", 2)
    return tr.build(list(examples), TOOLS, RULES, persona=PERSONA, offer=OFFER, budget_tokens=budget, **kw)


@pytest.fixture(scope="module")
def built():
    return build(real_set())


def test_offered_matches_the_bot_for_every_fixture_trigger():
    rules = tr.compile_offer(OFFER)
    for case in LIVE["cases"]:
        got = [t["function"]["name"] for t in tr.offered(case["text"], TOOLS, rules, case["voice"])]
        assert got == case["names"], case["text"]


def test_live_system_matches_the_bot_byte_for_byte():
    s = LIVE["system"]
    people = [tuple(p) for p in s["notes"]["people"]]
    got = tr.live_system(s["persona"], RULES, tr.notes_text(s["clock"], people, s["notes"]["self"]))
    assert got == s["expected"]


def test_clock_text_matches_the_bot():
    from zoneinfo import ZoneInfo

    s = LIVE["system"]
    local = datetime.fromtimestamp(s["now"], timezone.utc).astimezone(ZoneInfo("America/Chicago")).replace(tzinfo=None)
    assert tr.clock_at(local) == s["clock"]


def test_tool_rows_use_the_full_live_prompt_and_chat_rows_stay_short(built):
    items, hold, stats, _ = built
    rules = tr.compile_offer(OFFER)
    head = PERSONA.strip() + "\n\n" + RULES + "\n\nRight now it is "
    for item in items + hold:
        system = item["messages"][0]["content"]
        if item["kind"] in ("synthetic", "silent", "negative", "real_tool"):
            assert system.startswith(head)
            assert item["tools"] == tr.offered(tr.trigger_of(item["messages"]), TOOLS, rules)
            assert item["messages"][-1]["role"] == "user" and "(message id " in item["messages"][-1]["content"]
        else:
            assert not item["tools"]
            assert RULES not in system


def test_synthetic_calls_are_offered_valid_and_never_leak(built):
    items, hold, _, _ = built
    for item in items + hold:
        have = {t["function"]["name"] for t in item["tools"] or []}
        for c in item["target"]["tool_calls"]:
            assert c["name"] in have and schema_valid(c, item["tools"]), (item.get("scenario"), c)
        assert not tr.live_leak(item["target"], tr.note_lines_of(item))
        assert not train_data.leak_reason(item, RULES, NAMES)


def test_every_reachable_tool_is_covered_three_times(built):
    items, _, stats, _ = built
    calls = Counter(c["name"] for i in items for c in i["target"]["tool_calls"])
    assert stats["tools_uncovered"] == []
    assert set(stats["tools_unreachable"]) == {"think", "start_typing"}
    for name in NAMES:
        if name not in stats["tools_unreachable"] and name not in tr.SKIP_COVERAGE:
            assert calls[name] >= tr.PER_TOOL, name
    kinds = Counter(i.get("scenario") for i in items)
    assert kinds["g_silent_banter"] + kinds["g_silent_ack"] >= 1
    assert any(len(i["target"]["tool_calls"]) >= 2 for i in items)


def test_budget_shares_and_user_cap():
    examples = real_set(400, users=12)
    items, hold, stats, lengths = build(examples, budget=1_400_000, measure=lambda i: 3000 if i["tools"] else 300)
    assert stats["tokens"] <= 1_400_000
    n = stats["total"]
    share = stats["share"]
    assert stats["n_synthetic"] >= stats["coverage_items"]
    assert abs(share["real"] - 0.35) < 0.08 and abs(share["negative"] - 0.15) < 0.06 and abs(share["general"] - 0.10) < 0.06
    per_user = Counter(i["user"] for i in items if i["user"])
    assert max(per_user.values()) <= stats["real_user_cap"] <= 0.06 * n + 3
    few = build(real_set(400, users=2), budget=1_400_000, measure=lambda i: 3000 if i["tools"] else 300)[2]
    assert few["n_real"] <= 2 * few["real_user_cap"] and few["real_dropped_user_cap"] > 0


def test_budget_never_cuts_below_tool_coverage():
    items, _, stats, _ = build(real_set(), budget=50_000, measure=lambda i: 3000 if i["tools"] else 300)
    assert stats["n_synthetic"] == stats["coverage_items"]
    assert stats["tools_uncovered"] == []


def test_heldout_is_separate_and_stratified(built):
    items, hold, stats, _ = built
    assert len(hold) == tr.HELDOUT
    train_keys = {tr.content_key(i) for i in items}
    assert not any(tr.content_key(i) in train_keys for i in hold)
    assert len({c["name"] for i in hold for c in i["target"]["tool_calls"]}) >= 15
    assert sum(1 for i in hold if i["kind"] == "negative") == tr.HELDOUT_NEGATIVE
    assert {i["scenario"] for i in hold} <= tr.varied(tr.GENERATORS) | tr.varied(tr.NEGATIVES, extra=tr.negative_probe)


def test_content_key_ignores_ids_and_notes_but_not_args():
    a = {"messages": [{"role": "system", "content": "x"}, {"role": "user", "content": "mia: draw a fox\n(message id 5)"}], "target": {"content": "", "tool_calls": [{"name": "reply_to", "arguments": {"message_id": 5, "text": "ok"}}]}}
    b = {"messages": [{"role": "system", "content": "y"}, {"role": "user", "content": "joe: draw a fox\n(message id 9)"}], "target": {"content": "", "tool_calls": [{"name": "reply_to", "arguments": {"message_id": 9, "text": "ok"}}]}}
    c = {"messages": b["messages"], "target": {"content": "", "tool_calls": [{"name": "reply_to", "arguments": {"message_id": 9, "text": "no"}}]}}
    assert tr.content_key(a) == tr.content_key(b) != tr.content_key(c)


def test_training_triggers_stay_away_from_the_gate_suite():
    import difflib

    suite = [tr.norm(t) for t in LIVE["suite"]]
    r = random.Random(5)
    seen = set()
    for name, fn in tr.GENERATORS.items():
        for _ in range(30):
            seen.add((name, tr.norm(fn(r, 7)["chat"][-1][1])))
    for name, fn in tr.NEGATIVES.items():
        for _ in range(30):
            seen.add((name, tr.norm(tr.negative_probe(name, fn, r)["chat"][-1][1])))
    close = [(n, t, s) for n, t in seen for s in suite if difflib.SequenceMatcher(None, t, s).ratio() >= 0.8]
    assert close == []
    notes = {tuple(p) for p in tr.PEOPLE_NOTES}
    assert ("mia", "likes strawberry milk") not in notes


def test_cross_kind_dedupe_keeps_one_copy_of_a_reply():
    same = [real("we should totally do that again", mid=5, kind="real_tool"), real("we should totally do that again", kind="text")]
    items, _, stats, _ = build(same)
    assert sum(1 for i in items if i["kind"] in ("real_tool", "chat")) == 1
    assert stats["real_dropped_dupe"] == 1


@pytest.mark.parametrize("text,why", [
    ("ok", "short"), ("lol same", "short"), ("*tail flicks* fine whatever then", None), ("**so** good honestly though", None),
    ("*stretches* *yawns*", "stage"), ("i mean *maybe* we could go", "stage"), ("call reply_to with that", "tool_talk"),
    ("i'll react to that later on", "tool_talk"), ("your message id is 123", "leak_phrase"), ("right now it is late, go to sleep", "leak_phrase"),
    ("check 123456789 for the answer", "id"), ("[3] sure thing buddy pal", "prefix"), ("cinder: sure thing buddy pal", "prefix"),
    ('{"name": "x"} is the thing', "codey"), ("ha ha ha ha ha ha ha ha", "filler"), ("let me try that again for you", "tool_talk"),
    ("(sighs) fine, i'll do it", None), ("nothing to add from me here", "leak_phrase"), ("that is a really good point you made", None),
])
def test_strict_cleaner(text, why):
    got, reason = tr.clean_reply(text, NAMES)
    assert reason == why, (text, got)
    if why is None:
        assert "*" not in got and "(sighs)" not in got and len(got.split()) >= 3


def test_listing_has_hashes_and_kinds_but_no_text(built):
    items, hold, _, lengths = built
    rows = tr.listing(items, lengths)
    assert len(rows) == len(items)
    for row in rows:
        assert set(row) <= {"h", "kind", "calls", "offered", "scenario", "tokens"}
        assert len(row["h"]) == 16
    blob = json.dumps(rows)
    assert "that sounds like a plan" not in blob and RULES[:30] not in blob


def test_hyper_defaults_and_env(monkeypatch):
    for k in ("TRAIN_LR", "TRAIN_RANK", "TRAIN_ALPHA", "TRAIN_TARGETS", "TRAIN_DROPOUT", "TRAIN_BUDGET_MIN", "TRAIN_EST_TPS"):
        monkeypatch.delenv(k, raising=False)
    hp = tr.hyper()
    assert hp["lr"] == 2e-5 and hp["rank"] == 8 and hp["alpha"] == 8 and hp["dropout"] == 0.1 and hp["weight_decay"] == 0.01
    assert hp["warmup"] == 0.1 and hp["clip"] == 1.0 and hp["budget_min"] == 55 and hp["tps"] == 640 and hp["min_steps"] == 80
    assert hp["targets"] == ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]
    monkeypatch.setenv("TRAIN_TARGETS", "q_proj, v_proj")
    monkeypatch.setenv("TRAIN_LR", "1e-5")
    assert tr.hyper()["targets"] == ["q_proj", "v_proj"] and tr.hyper()["lr"] == 1e-5
    assert tr.accum_for(480, 80) == 6 and tr.accum_for(2000, 80) == 8 and tr.accum_for(50, 80) == 1


def test_best_keeper_keeps_the_lowest_loss_and_stops_after_patience():
    k = tr.BestKeeper(2)
    snaps = iter(range(100))
    assert not k.push(0, {"loss": 1.0}, lambda: next(snaps))
    assert not k.push(10, {"loss": 0.8}, lambda: next(snaps))
    assert not k.push(20, {"loss": 0.9}, lambda: next(snaps))
    assert k.push(30, {"loss": 0.85}, lambda: next(snaps))
    assert k.best_step == 10 and k.state == 1 and len(k.history) == 4


def test_old_recipe_switch_routes_to_the_old_trainer(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(train_lora, "train_v1", lambda *a, **k: seen.append("v1"))
    monkeypatch.setattr(train_lora, "train_v2", lambda *a, **k: seen.append("v2"))
    monkeypatch.setenv("TRAIN_RECIPE", "1")
    train_lora.train([], tmp_path, "/nowhere")
    monkeypatch.delenv("TRAIN_RECIPE")
    train_lora.train([], tmp_path, "/nowhere")
    assert seen == ["v1", "v2"]


def test_old_recipe_build_set_is_unchanged(monkeypatch):
    monkeypatch.setenv("TRAIN_RECIPE", "1")
    old = json.loads((DATA / "tool_schemas.json").read_text())
    items, stats = train_data.build_set([], old["tools"], old["rules"])
    assert stats["kind_synthetic"] > 200 and stats["slim"] > 0 and stats["scenarios"] >= 25


def test_dry_run_prints_the_plan_without_a_tokenizer(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("TRAIN_RECIPE", "2")
    monkeypatch.setenv("TRAIN_DRY", "1")
    payload = {"examples": real_set(60), "tools": TOOLS, "rules": RULES, "persona": PERSONA, "offer": OFFER}
    train_lora.train(payload, tmp_path / "out", str(tmp_path / "nobase"))
    out = capsys.readouterr().out
    assert "recipe v2 dry run" in out and "tools covered" in out and "training tokens" in out and "held-out 40 examples" in out
    assert "optimizer steps about" in out and "nothing trained" in out and "estimated at" in out
    assert not (tmp_path / "out").exists()


def tiny_tok():
    pytest.importorskip("tokenizers")
    pytest.importorskip("transformers")
    from tokenizers import Tokenizer, decoders, models, pre_tokenizers, trainers
    from transformers import PreTrainedTokenizerFast

    items, hold, _, _ = build(real_set(40))
    tk = Tokenizer(models.BPE())
    tk.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False)
    tk.decoder = decoders.ByteLevel()
    corpus = [m["content"] for i in items[:200] for m in i["messages"]] + [json.dumps(t) for t in TOOLS] + [train_data.completion_text(i["target"]) for i in items]
    specials = ["<|im_start|>", "<|im_end|>", "<|endoftext|>", "<think>", "</think>", "<tool_call>", "</tool_call>"]
    tk.train_from_iterator(corpus, trainers.BpeTrainer(vocab_size=800, special_tokens=specials, initial_alphabet=pre_tokenizers.ByteLevel.alphabet()))
    return PreTrainedTokenizerFast(tokenizer_object=tk, chat_template=(DATA / "qwen3_chat_template.jinja").read_text(), eos_token="<|im_end|>", pad_token="<|endoftext|>")


def test_heldout_masks_cover_tool_calls_and_spoken_text():
    tok = tiny_tok()
    item = {"messages": [{"role": "user", "content": "hi"}], "tools": TOOLS[:3], "target": {"content": "", "tool_calls": [{"name": "reply_to", "arguments": {"message_id": 5, "text": "hello there friend"}}]}, "kind": "synthetic", "people": [("mia", "likes strawberry milk")], "self": []}
    rows = tr.encode_heldout(tok, [item], 100000)
    row = rows[0]
    completion = row["input_ids"][row["start"]:]
    tool_text = tok.decode([t for t, m in zip(completion, row["tool"]) if m])
    assert "reply_to" in tool_text and "<|im_end|>" not in tool_text
    said = tok.decode([t for t, m in zip(completion, row["speak"]) if m])
    assert "friend" in said and "reply_to" not in said
    assert row["leak_ids"]


def test_v2_end_to_end_with_a_tiny_model(tmp_path, monkeypatch, capsys):
    torch = pytest.importorskip("torch")
    pytest.importorskip("peft")
    import transformers

    tok = tiny_tok()
    from transformers import Qwen3Config, Qwen3ForCausalLM

    def model(*a, **k):
        torch.manual_seed(0)
        return Qwen3ForCausalLM(Qwen3Config(vocab_size=len(tok), hidden_size=32, intermediate_size=64, num_hidden_layers=2, num_attention_heads=4, num_key_value_heads=2, head_dim=8, max_position_embeddings=16384))

    monkeypatch.delenv("TRAIN_RECIPE", raising=False)
    monkeypatch.setenv("TRAIN_BUDGET_MIN", "2")
    monkeypatch.setenv("TRAIN_EST_TPS", "4000")
    monkeypatch.setenv("TRAIN_MIN_STEPS", "10")
    monkeypatch.setenv("TRAIN_HELDOUT", "10")
    monkeypatch.setenv("TRAIN_MAX_LEN", "100000")
    monkeypatch.setenv("TRAIN_FAST", "0")
    monkeypatch.setattr(train_lora, "pick_dtype", lambda t, c=None: torch.float32)
    monkeypatch.setattr(train_lora, "allow_old_cards", lambda c=None: None)
    monkeypatch.setattr(train_lora, "nf4_config", lambda t, d: None)
    monkeypatch.setattr(transformers.AutoTokenizer, "from_pretrained", lambda *a, **k: tok)
    monkeypatch.setattr(transformers.AutoModelForCausalLM, "from_pretrained", model)
    payload = {"examples": real_set(40), "tools": TOOLS, "rules": RULES, "persona": PERSONA, "offer": OFFER}
    train_lora.train(payload, tmp_path / "out", "/nowhere")
    out = capsys.readouterr().out
    assert "recipe v2 data mix" in out and "heldout step 0:" in out and "kept the adapter from step" in out
    info = json.loads((tmp_path / "out" / "examples.json").read_text())
    assert info["recipe"] == 2 and info["heldout"][0]["step"] == 0 and info["best_step"] is not None
    cfg = json.loads((tmp_path / "out" / "adapter_config.json").read_text())
    assert cfg["r"] == 8 and cfg["lora_alpha"] == 8 and cfg["lora_dropout"] == 0.1
    assert set(cfg["target_modules"]) == {"q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"}
    listing = json.loads((tmp_path / "out" / "train_examples.json").read_text())
    assert listing["recipe"] == 2 and len(listing["heldout"]) >= 8 and listing["train"]


def test_heldout_eval_and_restore_bring_back_the_best_weights():
    torch = pytest.importorskip("torch")
    pytest.importorskip("peft")
    from peft import LoraConfig, get_peft_model
    from transformers import Qwen3Config, Qwen3ForCausalLM

    tok = tiny_tok()
    torch.manual_seed(0)
    base = Qwen3ForCausalLM(Qwen3Config(vocab_size=len(tok), hidden_size=32, intermediate_size=64, num_hidden_layers=2, num_attention_heads=4, num_key_value_heads=2, head_dim=8, max_position_embeddings=16384))
    model = get_peft_model(base, LoraConfig(r=4, lora_alpha=4, target_modules=["q_proj", "v_proj"], task_type="CAUSAL_LM"))
    items, hold, _, _ = build(real_set(20))
    rows = tr.encode_heldout(tok, hold[:4], 100000)
    first = tr.heldout_eval(model, rows)
    assert first["tokens"] > 0 and first["loss"] > 0 and 0 <= first["leak_rate"] <= 1
    snap = tr.lora_snapshot(model)
    with torch.no_grad():
        for n, p in model.named_parameters():
            if "lora_B" in n:
                p.add_(0.5)
    assert abs(tr.heldout_eval(model, rows)["loss"] - first["loss"]) > 1e-6
    tr.lora_restore(model, snap)
    assert abs(tr.heldout_eval(model, rows)["loss"] - first["loss"]) < 1e-5
