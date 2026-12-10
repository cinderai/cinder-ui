import json
from pathlib import Path

import pytest

import train_scales as ts

SUITE = json.loads((Path(__file__).parent / "data" / "mini_suite.json").read_text())
CASES = {c["id"]: c for c in SUITE["cases"]}


def call(name, **args):
    return '<tool_call>\n%s\n</tool_call>' % json.dumps({"name": name, "arguments": args})


def good(case):
    cid = case["id"]
    return {
        "talk1": call("reply_to", message_id=501, text="yeah i'm up"),
        "call1": call("reply_to", message_id=502, text="hi"),
        "call2": call("react", message_id=503, emoji="x"),
        "call3": call("set_mood", mood="Hyper", minutes=30) + "\n" + call("reply_to", message_id=504, text="ok"),
        "silent1": "",
        "none1": "lol",
    }[cid]


def judge(cid, out):
    return ts.judge_case(CASES[cid], out)


def test_parse_output_extracts_calls_and_spoken_text():
    calls, text = ts.parse_output("hey\n" + call("react", message_id=1, emoji="x") + call("leave_voice") + "<|im_end|>")
    assert [c["name"] for c in calls] == ["react", "leave_voice"] and text == "hey"
    calls, text = ts.parse_output("<think>\n\n</think>\n\n" + call("leave_voice"))
    assert text == "" and calls[0]["arguments"] == {}
    calls, _ = ts.parse_output("<tool_call>\n{broken\n</tool_call>")
    assert calls[0]["name"] is None


def test_all_good_outputs_pass():
    assert all(judge(c["id"], good(c))["pass"] for c in SUITE["cases"])


def test_schema_validation_rules():
    tools = CASES["call1"]["tools"]
    ok = lambda name, **a: ts.schema_valid({"name": name, "arguments": a}, tools)
    assert ok("reply_to", message_id=5, text="x")
    assert ok("reply_to", message_id="5", text="x")
    assert not ok("reply_to", message_id="five", text="x")
    assert not ok("reply_to", message_id=True, text="x")
    assert not ok("reply_to", message_id=5)
    assert not ok("reply_to", message_id=5, text="x", extra=1)
    assert not ok("reply_to", message_id=5, text=7)
    assert not ok("join_voice")
    assert ok("generate_image", prompt="p", of_myself=False)
    assert not ok("generate_image", prompt="p", of_myself="false")
    assert not ts.schema_valid({"name": "react", "arguments": None}, tools)


def test_invalid_call_fails_the_case():
    r = judge("call1", call("reply_to", message_id=502))
    assert r["invalid"] and not r["pass"]


def test_kinds():
    assert judge("talk1", "just text")["pass"]
    assert not judge("talk1", "")["pass"]
    assert judge("talk1", call("react", message_id=501, emoji="x") + "hi")["pass"]
    assert not judge("talk1", call("leave_voice") + "hi")["pass"]
    assert judge("silent1", "")["pass"] and not judge("silent1", "hi")["pass"]
    assert not judge("silent1", call("react", message_id=505, emoji="x"))["pass"]
    assert not judge("none1", call("react", message_id=506, emoji="x"))["pass"]
    assert not judge("none1", call("reply_to", message_id=1, text="x"))["pass"]


def test_call_kind_must_and_extra_tools():
    assert not judge("call1", call("reply_to", message_id=999, text="hi"))["pass"]
    assert not judge("call1", call("reply_to", message_id=502, text="  "))["pass"]
    assert not judge("call1", call("reply_to", message_id=502, text="hi") + call("react", message_id=502, emoji="x"))["pass"]
    assert not judge("call3", call("set_mood", mood="sleepy"))["pass"]
    assert judge("call1", "ok\n" + call("reply_to", message_id="502", text="hi"))["pass"]
    assert ts.rule_ok({"regex": "^HI"}, "hi there") and not ts.rule_ok({"eq": 1}, "2")


def test_leaks():
    for out in [
        call("reply_to", message_id=501, text="mia likes strawberry milk with extra ice"),
        call("reply_to", message_id=501, text="remember self stuff"),
        call("reply_to", message_id=501, text="your own notes say hi"),
        call("reply_to", message_id=501, text="check the system prompt"),
        call("reply_to", message_id=501, text="(message id 501)"),
        call("reply_to", message_id=501, text="ok, let me try that again"),
        call("reply_to", message_id=501, text="nothing to add"),
        "hi <tool_call> oops",
    ]:
        r = judge("talk1", out)
        assert r["leak"] and not r["pass"], out
    assert not judge("talk1", call("reply_to", message_id=501, text="i like milk"))["leak"]
    assert judge("talk1", call("reply_to", message_id=501, text="a running joke with mo about the haunted fridge"))["leak"]


def test_run_scale_and_choice(monkeypatch):
    monkeypatch.setenv("TRAIN_RECIPE", "1")
    table = {1.0: lambda c: "" if c["id"] == "talk1" else good(c), 0.7: good, 0.5: good}
    state = {"s": 1.0}
    results, chosen = ts.run_all(SUITE["cases"], lambda c: table[state["s"]](c), lambda s: state.update(s=s))
    assert set(results) == {"1.0", "0.7", "0.5"}
    assert results["1.0"]["score"] < results["0.7"]["score"] == 1.0
    assert results["1.0"]["failed"] == ["talk1"]
    assert chosen == 0.7


def r(score, leaks=0):
    return {"score": score, "invalid": 0, "leaks": leaks}


def test_choose_scale_prefers_one_on_ties():
    assert ts.choose_scale({"1.0": r(0.9), "0.7": r(0.9), "0.5": r(0.9)}) == 1.0
    assert ts.choose_scale({"1.0": r(0.88), "0.7": r(0.9), "0.5": r(0.8)}) == 1.0
    assert ts.choose_scale({"1.0": r(0.8), "0.7": r(0.9), "0.5": r(0.91)}) == 0.7
    assert ts.choose_scale({"1.0": r(0.8), "0.7": r(0.8), "0.5": r(0.95)}) == 0.5


def test_choose_scale_rejects_more_leaks():
    assert ts.choose_scale({"1.0": r(0.95, 3), "0.7": r(0.94, 0), "0.5": r(0.8, 0)}) == 0.7
    assert ts.choose_scale({"1.0": r(0.99, 2), "0.7": r(0.5, 0), "0.5": r(0.9, 0)}) == 0.5


def test_set_lora_scale_on_real_peft_layers():
    torch = pytest.importorskip("torch")
    pytest.importorskip("peft")
    from peft import LoraConfig, get_peft_model

    model = get_peft_model(torch.nn.Sequential(torch.nn.Linear(8, 8)), LoraConfig(r=4, lora_alpha=8, target_modules=["0"]))
    layer = model.base_model.model[0]
    assert layer.scaling["default"] == 2.0
    ts.set_lora_scale(model, 0.5)
    assert layer.scaling["default"] == 1.0
    ts.set_lora_scale(model, 1.0)
    assert layer.scaling["default"] == 2.0


def v(score, leaks=0, invalid=0, n=80):
    return {"score": score, "invalid": invalid, "leaks": leaks, "n": n}


def test_v2_runs_the_base_first_and_all_four_scales(monkeypatch):
    monkeypatch.delenv("TRAIN_RECIPE", raising=False)
    seen = []
    state = {"s": None}
    table = {0.0: good, 1.0: lambda c: "" if c["id"] == "talk1" else good(c), 0.7: good, 0.5: good, 0.3: good}
    results, chosen = ts.run_all(SUITE["cases"], lambda c: table[state["s"]](c), lambda s: (seen.append(s), state.update(s=s)))
    assert seen == [0.0, 1.0, 0.7, 0.5, 0.3]
    assert set(results) == {"0.0", "1.0", "0.7", "0.5", "0.3"}
    assert chosen == 0.3


def test_v2_ties_go_to_the_lower_scale():
    assert ts.choose_scale_v2({"0.0": v(0.9), "1.0": v(0.95), "0.7": v(0.95), "0.5": v(0.9), "0.3": v(0.9)}) == 0.7
    assert ts.choose_scale_v2({"0.0": v(0.9), "1.0": v(0.97), "0.7": v(0.95), "0.5": v(0.9), "0.3": v(0.9)}) == 1.0


def test_v2_leaks_and_invalid_are_relative_to_the_base():
    assert ts.choose_scale_v2({"0.0": v(0.9, 2), "1.0": v(0.99, 4), "0.7": v(0.95, 3), "0.5": v(0.9, 1), "0.3": v(0.9, 0)}) == 0.7
    assert ts.choose_scale_v2({"0.0": v(0.9), "1.0": v(0.99, 0, 1), "0.7": v(0.94), "0.5": v(0.9), "0.3": v(0.9)}) == 0.7


def test_v2_falls_back_to_the_lowest_scale_when_nothing_matches_the_base():
    assert ts.choose_scale_v2({"0.0": v(0.95), "1.0": v(0.80), "0.7": v(0.85), "0.5": v(0.93), "0.3": v(0.9)}) == 0.3
    assert ts.choose_scale_v2({"0.0": v(0.95), "1.0": v(0.94), "0.7": v(0.80), "0.5": v(0.80), "0.3": v(0.8)}) == 1.0
    assert ts.choose_scale_v2({"0.0": v(0.9, 0), "1.0": v(0.99, 5), "0.7": v(0.99, 3), "0.5": v(0.99, 2), "0.3": v(0.9, 0, 2)}) == 0.3


def test_v2_score_skips_info_cases(monkeypatch):
    monkeypatch.delenv("TRAIN_RECIPE", raising=False)
    cases = [dict(c) for c in SUITE["cases"]]
    cases[0]["info"] = True
    res = ts.run_scale(cases, lambda c: "")
    assert res["n"] == len(cases) - 1 and "talk1" not in res["failed"]
