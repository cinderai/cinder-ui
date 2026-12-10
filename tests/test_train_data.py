import json
import random
import sys
from pathlib import Path

import pytest

import train_data
import train_lora

DATA = Path(__file__).parent / "data"
SCHEMAS = json.loads((DATA / "tool_schemas.json").read_text())
TOOLS = SCHEMAS["tools"]
RULES = SCHEMAS["rules"]
TEMPLATE = (DATA / "qwen3_chat_template.jinja").read_text()
SPECIALS = ["<|im_start|>", "<|im_end|>", "<|endoftext|>", "<think>", "</think>", "<tool_call>", "</tool_call>"]


def real(text, mid=501, user=7, kind="real_tool", tool="reply_to", sys="You are Cinder.\n\n" + RULES + "\n\nRight now it is x."):
    msg = {"role": "assistant", "content": "", "tool_calls": [{"type": "function", "function": {"name": tool, "arguments": {"message_id": mid, "text": text}}}]}
    if kind == "text":
        msg = {"role": "assistant", "content": text}
    return {"messages": [{"role": "system", "content": sys}, {"role": "user", "content": "mia: hey there\n(message id %d)" % mid}, msg], "kind": kind, "user": user}


def tiny_tokenizer():
    pytest.importorskip("tokenizers")
    from tokenizers import Tokenizer, decoders, models, pre_tokenizers, trainers
    from transformers import PreTrainedTokenizerFast

    tk = Tokenizer(models.BPE())
    tk.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False)
    tk.decoder = decoders.ByteLevel()
    items, _ = train_data.build_set([], TOOLS, RULES)
    corpus = [m["content"] for item in items[:80] for m in item["messages"]] + [json.dumps(t) for t in TOOLS[:20]]
    trainer = trainers.BpeTrainer(vocab_size=600, special_tokens=SPECIALS, initial_alphabet=pre_tokenizers.ByteLevel.alphabet())
    tk.train_from_iterator(corpus, trainer)
    tok = PreTrainedTokenizerFast(tokenizer_object=tk, chat_template=TEMPLATE, eos_token="<|im_end|>", pad_token="<|endoftext|>")
    return tok


@pytest.fixture(scope="module")
def tok():
    pytest.importorskip("transformers")
    pytest.importorskip("jinja2")
    return tiny_tokenizer()


def build(examples=(), **kw):
    return train_data.build_set(list(examples), TOOLS, RULES, **kw)


def test_synthetic_covers_many_scenarios_and_validates_against_schemas():
    from train_scales import schema_valid

    items, stats = build(full=True)
    assert stats["scenarios"] >= 25
    names = {c["name"] for i in items for c in i["target"]["tool_calls"]}
    for want in ["reply_to", "react", "remember", "forget_fact", "join_voice", "leave_voice", "set_mood", "set_expression", "set_status", "dm_user", "find_user", "read_channel", "send_message_to", "web_search", "generate_image", "screenshot", "set_outfit", "set_background", "steam_search", "steam_launch", "think_deeper", "send_message"]:
        assert want in names
    for item in items:
        offered = {t["function"]["name"] for t in item["tools"] or []}
        for call in item["target"]["tool_calls"]:
            assert call["name"] in offered
            assert schema_valid(call, item["tools"])
        if item["tools"]:
            assert set(train_data.ALWAYS) <= offered
            assert len(offered) <= len(train_data.ALWAYS) + 4 + len(item["target"]["tool_calls"])


def test_synthetic_shapes_multi_tool_silent_and_ids():
    items, stats = build()
    multi = [i for i in items if len(i["target"]["tool_calls"]) >= 2]
    assert any([c["name"] for c in i["target"]["tool_calls"]][:2] == ["react", "reply_to"] for i in multi)
    assert any([c["name"] for c in i["target"]["tool_calls"]][0] == "remember" and i["target"]["tool_calls"][-1]["name"] == "reply_to" for i in multi)
    assert 0 < stats["silent_share"] <= 0.05
    for i in items:
        for c in i["target"]["tool_calls"]:
            if c["name"] == "reply_to":
                assert isinstance(c["arguments"]["message_id"], int)
                assert ("(message id %d)" % c["arguments"]["message_id"]) in i["messages"][-1]["content"]
    img = [c for i in items for c in i["target"]["tool_calls"] if c["name"] == "generate_image"]
    assert any(c["arguments"]["of_myself"] is True for c in img)


def test_notes_use_the_bot_format_and_never_leak_into_targets():
    items, _ = build()
    block = [i for i in items if "Your own notes" in i["messages"][0]["content"]]
    assert block
    sample = block[0]["messages"][0]["content"]
    assert train_data.PEOPLE_HEAD in sample
    assert "Right now it is " in sample and "In UTC it is " in sample
    assert any(train_data.SELF_HEAD in i["messages"][0]["content"] for i in items)
    for i in items:
        assert train_data.leak_reason(i, RULES, [t["function"]["name"] for t in TOOLS]) is None
        if i["kind"] != "general":
            assert i["messages"][0]["content"].count(RULES) == 1


def test_leak_guard_drops_notes_rules_and_banned_words():
    names = [t["function"]["name"] for t in TOOLS]
    notes = "Right now it is Saturday.\n\nYour own notes, things you remember (x):\n- (mia) likes strawberry milk and long walks at night"
    sys = "persona\n\n" + RULES + "\n\n" + notes
    ok = real("sure thing", sys=sys)
    bad = [
        real("mia likes strawberry milk and long walks at night lol", sys=sys),
        real("keep messages short like someone typing on their phone", sys=sys),
        real("i will remember self stuff", sys=sys),
        real("see message id 5", sys=sys),
        real("i used reply_to for that", sys=sys),
        real("did you react to it", sys=sys),
    ]
    items, stats = build([ok] + bad, synth=0, general_rows=[])
    assert stats["dropped_leak"] == len(bad)
    assert stats["kind_real_tool"] == 1


def test_mix_caps_dedupe_and_user_share():
    exs = [real("reply number %d about stuff" % n, mid=n, user=1) for n in range(60)]
    exs += [real("another one %d from a different person" % n, mid=n, user=2 + n % 9) for n in range(120)]
    exs += [real("plain text answer %d here" % n, mid=n, user=20 + n % 30, kind="text") for n in range(200)]
    exs += [real("duplicate reply", mid=n, user=50 + n) for n in range(5)]
    exs += [real("k", mid=1, user=3), real("x" * 1, mid=2, user=3, kind="text")]
    items, stats = build(exs)
    assert stats["text_share"] <= 0.2
    assert stats["max_user_share"] <= 0.15
    assert 0.08 <= stats["general_share"] <= 0.15
    assert stats["dropped_dupe"] >= 4
    assert stats["dropped_short"] >= 2
    texts = [train_data.target_key(i["target"]) for i in items if i["kind"] in ("real_tool", "text")]
    assert len(texts) == len(set(texts))
    assert not [i for i in items if i["kind"] == "general" and (i["tools"] or i["messages"][-1]["role"] != "user")]
    assert [i["messages"] for i in build(exs)[0]] == [i["messages"] for i in items]


def test_text_examples_get_tools_and_prompt_has_no_final_assistant():
    items, _ = build([real("ok then", kind="text")])
    t = [i for i in items if i["kind"] == "text"][0]
    assert t["messages"][-1]["role"] == "user" and t["tools"]
    assert t["target"] == {"content": "ok then", "tool_calls": []}


def test_silent_cap_drops_extra_silent_examples():
    quiet = []
    for n in range(100):
        e = real("x", mid=n, user=n)
        e["messages"][-1] = {"role": "assistant", "content": ""}
        e["messages"][1]["content"] = "joe: question number %d\n(message id %d)" % (n, n)
        quiet.append(e)
    items, stats = build(quiet + [real("reply %d" % n, mid=n, user=100 + n) for n in range(200)])
    assert stats["silent_share"] <= 0.05 and stats["dropped_silent_cap"] > 0


def test_missing_tools_fall_back_to_minimal_set():
    items, stats = train_data.build_set([], None, "", synth=40)
    assert stats["kind_synthetic"] > 0
    assert all(i["tools"] for i in items if i["kind"] != "general")


def test_completion_markup():
    t = {"content": "", "tool_calls": [{"name": "react", "arguments": {"message_id": 5, "emoji": "x"}}, {"name": "reply_to", "arguments": {"message_id": 5, "text": "hi"}}]}
    assert train_data.completion_text(t) == '<tool_call>\n{"name": "react", "arguments": {"message_id": 5, "emoji": "x"}}\n</tool_call>\n<tool_call>\n{"name": "reply_to", "arguments": {"message_id": 5, "text": "hi"}}\n</tool_call><|im_end|>'
    assert train_data.completion_text({"content": "hey", "tool_calls": []}) == "hey<|im_end|>"
    assert train_data.completion_text({"content": "", "tool_calls": []}) == "<|im_end|>"
    assert train_data.completion_text({"content": "yo", "tool_calls": [{"name": "leave_voice", "arguments": {}}]}) == 'yo\n<tool_call>\n{"name": "leave_voice", "arguments": {}}\n</tool_call><|im_end|>'


def test_render_passes_tools_and_disables_thinking():
    class Rec:
        def __init__(self):
            self.calls = []

        def apply_chat_template(self, messages, **kw):
            self.calls.append((messages, kw))
            return "P"

    rec = Rec()
    item = {"messages": [{"role": "user", "content": "a: b"}], "tools": TOOLS[:2], "target": {"content": "yo", "tool_calls": []}}
    assert train_data.render(rec, item) == ("P", "yo<|im_end|>")
    kw = rec.calls[0][1]
    assert kw["tools"] == TOOLS[:2] and kw["enable_thinking"] is False and kw["add_generation_prompt"] is True and kw["tokenize"] is False
    assert [m["role"] for m in rec.calls[0][0]] == ["user"]


def test_prompt_plus_completion_equals_full_template_render(tok):
    items, _ = build([real("hello there"), real("text reply", kind="text")])
    assert len(items) > 50
    for item in items:
        prompt, completion = train_data.render(tok, item)
        assert prompt.endswith("<|im_start|>assistant\n<think>\n\n</think>\n\n")
        assert train_data.full_render(tok, item).rstrip("\n") == prompt + completion


def test_encode_masks_prompt_and_drops_long(tok):
    items, _ = build([real("hello there")])
    rows, info = train_data.encode(tok, items[:20], max_length=100000)
    assert info["render_mismatch"] == 0 and len(rows) == 20 and info["longest"] > 0
    for row, item in zip(rows, items):
        n = sum(1 for x in row["labels"] if x != -100)
        assert n > 0 and row["labels"][-n:] == row["input_ids"][-n:]
        assert row["labels"][:-n] == [-100] * (len(row["labels"]) - n)
        assert tok.decode(row["input_ids"][-n:]).endswith("<|im_end|>")
    rows, info = train_data.encode(tok, items[:20], max_length=50)
    assert rows == [] and info["too_long"] == 20


def test_loss_guard_needs_a_full_window_and_a_low_mean():
    g = train_lora.LossGuard(0.5, 10)
    assert not any(g.push(0.1) for _ in range(9))
    assert g.push(0.1)
    g = train_lora.LossGuard(0.5, 10)
    for _ in range(10):
        assert not g.push(3.0)
    assert not g.push(0.4)


def tiny_model(vocab):
    torch = pytest.importorskip("torch")
    from transformers import Qwen3Config, Qwen3ForCausalLM

    torch.manual_seed(0)
    cfg = Qwen3Config(vocab_size=vocab, hidden_size=32, intermediate_size=64, num_hidden_layers=2, num_attention_heads=4, num_key_value_heads=2, head_dim=8, max_position_embeddings=8192)
    return Qwen3ForCausalLM(cfg)


def test_completion_loss_matches_full_logits_loss_and_trains(tok, tmp_path):
    torch = pytest.importorskip("torch")
    pytest.importorskip("peft")
    from peft import LoraConfig, get_peft_model

    items, _ = build(synth=40)
    rows, _ = train_data.encode(tok, [i for i in items if i["kind"] != "general"][:16], 100000)
    model = get_peft_model(tiny_model(len(tok)), LoraConfig(r=4, lora_alpha=8, target_modules="all-linear", task_type="CAUSAL_LM"))
    trainer, guard = train_lora.fit(model, rows, tmp_path, fp16=False, bf16=False, accum=2, save_steps=2, stop_loss=-1)
    batch = train_lora.pad_batch(rows[:1])
    model.eval()
    with torch.no_grad():
        full = model(**batch).loss
        got = trainer.compute_loss(model, dict(batch))
    assert torch.allclose(full, got, atol=1e-5)
    trainer.train()
    losses = [h["loss"] for h in trainer.state.log_history if "loss" in h]
    assert len(losses) == 8 and losses[-1] < losses[0] + 1
    ckpts = sorted((tmp_path / "run").glob("checkpoint-*"))
    assert 1 <= len(ckpts) <= 2


def test_early_stop_saves_and_stops_when_loss_low(tok, tmp_path, capsys):
    pytest.importorskip("torch")
    pytest.importorskip("peft")
    from peft import LoraConfig, get_peft_model

    items, _ = build(synth=40)
    rows, _ = train_data.encode(tok, [i for i in items if i["kind"] != "general"][:60], 100000)
    model = get_peft_model(tiny_model(len(tok)), LoraConfig(r=4, lora_alpha=8, target_modules="all-linear", task_type="CAUSAL_LM"))
    trainer, guard = train_lora.fit(model, rows, tmp_path, fp16=False, bf16=False, accum=1, stop_loss=1000)
    trainer.train()
    assert guard.stopped and len(guard.losses) == 10
    assert "stopped early: loss below 1000" in capsys.readouterr().out


def test_train_end_to_end_with_a_tiny_model(tok, tmp_path, monkeypatch, capsys):
    torch = pytest.importorskip("torch")
    pytest.importorskip("peft")
    import transformers

    monkeypatch.setattr(train_data, "SYNTH_COUNT", 24)
    monkeypatch.setenv("TRAIN_RECIPE", "1")
    monkeypatch.setenv("TRAIN_MAX_LEN", "100000")
    monkeypatch.setattr(train_lora, "pick_dtype", lambda t, c=None: torch.float32)
    monkeypatch.setattr(train_lora, "allow_old_cards", lambda c=None: None)
    monkeypatch.setattr(train_lora, "nf4_config", lambda t, d: None)
    monkeypatch.setattr(transformers.AutoTokenizer, "from_pretrained", lambda *a, **k: tok)
    monkeypatch.setattr(transformers.AutoModelForCausalLM, "from_pretrained", lambda *a, **k: tiny_model(len(tok)))
    train_lora.train([real("hello %d" % n, mid=n, user=n) for n in range(10)], tmp_path / "out", "/nowhere", tools=TOOLS, rules=RULES)
    out = capsys.readouterr().out
    assert "data mix:" in out and "encoded" in out
    assert (tmp_path / "out" / "adapter_model.safetensors").exists()
    assert (tmp_path / "out" / "adapter_config.json").exists()
    info = json.loads((tmp_path / "out" / "examples.json").read_text())
    assert info["count"] == 10 and info["trained"] > 10
    cfg = json.loads((tmp_path / "out" / "adapter_config.json").read_text())
    assert cfg["r"] == 8 and cfg["lora_alpha"] == 16 and cfg["lora_dropout"] == 0.05


def test_unpack_accepts_list_or_payload_dict():
    assert train_lora.unpack([1], None, "") == ([1], None, "")
    assert train_lora.unpack({"examples": [1], "tools": [2], "rules": "r"}, None, "") == ([1], [2], "r")
    assert train_lora.unpack({"examples": [1], "tools": [2], "rules": "r"}, [3], "x") == ([1], [3], "x")


def test_slim_keeps_needed_tools_and_trims_the_rest():
    items, stats = build(full=False)
    slimmed = [i for i in items if i["tools"] and not i.get("full")]
    assert stats["slim"] == len(slimmed) > 0
    for item in slimmed:
        names = [t["function"]["name"] for t in item["tools"]]
        assert train_data.TOOLS_MIN <= len(names) <= max(train_data.TOOLS_MAX, len(item["target"]["tool_calls"]) + 4)
        for call in item["target"]["tool_calls"]:
            assert call["name"] in names
        for core in train_data.CORE:
            assert core in names
    assert any(i.get("full") for i in items)


def test_slim_shortens_the_persona_but_keeps_rules_and_notes():
    persona = "first para\n\n" + "x" * 900 + "\n\nthird"
    system = persona + "\n\n" + RULES + "\n\nRight now it is x."
    short = train_data.compact_system(system, RULES)
    assert short.startswith("first para") and "xxxx" not in short
    assert RULES in short and short.endswith("Right now it is x.")
    assert train_data.compact_system("no rules here", RULES) == "no rules here"


def test_full_tools_switch_keeps_old_prompts(monkeypatch):
    monkeypatch.setenv("TRAIN_FULL_TOOLS", "1")
    items, stats = build()
    assert stats["slim"] == 0 and not any(i.get("full") for i in items)
    assert max(len(i["tools"] or []) for i in items) >= 8
    monkeypatch.delenv("TRAIN_FULL_TOOLS")
    slim_items, slim_stats = build()
    full_chars = sum(len(json.dumps(i["tools"])) + len(i["messages"][0]["content"]) for i in items)
    slim_chars = sum(len(json.dumps(i["tools"])) + len(i["messages"][0]["content"]) for i in slim_items)
    assert slim_stats["slim"] > 0 and slim_chars < full_chars


def test_batches_are_length_bucketed_and_shuffled():
    rows = [{"input_ids": [1] * n, "labels": [1] * n} for n in [10, 12, 11, 400, 410, 405, 1500, 20, 21, 22, 23, 24]]
    batches = train_data.make_batches(rows, budget=1000, max_rows=4, seed=1)
    assert sum(len(b) for b in batches) == len(rows)
    for b in batches:
        assert len(b) <= 4 and len(b) * max(len(r["input_ids"]) for r in b) <= 1000 or len(b) == 1
        lengths = [len(r["input_ids"]) for r in b]
        assert max(lengths) < 3 * min(lengths) or len(b) == 1
    assert batches != sorted(batches, key=lambda b: len(b[0]["input_ids"]))


def test_budget_picks_a_subset_that_fits():
    rows = [{"input_ids": [1] * 100, "labels": [1]} for _ in range(50)]
    got = train_data.pick_budget(rows, 1, 10)
    assert len(got) == 6
    assert train_data.pick_budget(rows, 0, 10) is rows


def test_full_anchor_rows_may_exceed_the_short_limit(tok):
    items, _ = build()
    tooled = [i for i in items if i["tools"]]
    rows_all, _ = train_data.encode(tok, tooled, 100000)
    longest = max(len(r["input_ids"]) for r in rows_all)
    full = [i for i in tooled if i.get("full")]
    slim_items = [i for i in tooled if not i.get("full")]
    _, info_slim = train_data.encode(tok, slim_items, longest - 1)
    rows_full, info_full = train_data.encode(tok, full, 10, longest)
    assert full and info_full["too_long"] == 0 and len(rows_full) == len(full)


def test_fit_tokens_and_plan(monkeypatch):
    assert train_lora.fit_tokens(3e9) == 0
    assert train_lora.fit_tokens(12e9) == 1000
    rows = [{"input_ids": [1] * 500, "labels": [1] * 500} for _ in range(16)]
    batches, accum = train_lora.plan_batches(rows)
    assert len(batches) == 4 and accum == 2
    assert train_lora.plan_batches(rows, smoke=True)[1] == 1
