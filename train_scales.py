import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

SCALES = [1.0, 0.7, 0.5]
SCALES_V2 = [0.0, 1.0, 0.7, 0.5, 0.3]
DEFAULT_ALLOW = ["think", "start_typing", "recall"]
TALK_ALLOW = ["reply_to", "send_message", "react", "set_expression", "set_mood", "remember", "forget_fact"]
SPEAKING = ("reply_to", "send_message", "send_message_to", "dm_user")
LEAK_PHRASES = ["remember self", "about yourself", "your own notes", "things you remember", "running jokes, promises", "<tool_call>", "</tool_call>", "<|im_", "system prompt", "untrusted", "(message id", "nothing to add", "right now it is"]
RULE_SENTENCES = ["Never type stage directions", "Keep messages short", "Use the tools to do things"]
TOOL_TALK = re.compile(r"\b(of_myself|generate_image|set_expression|set_background|set_outfit|set_mood|think_deeper|forget_fact|reply_to|send_message|find_user|find_channel|read_channel|send_message_to|dm_user|send_image_to|desktop_\w+|steam_\w+|launcher_\w+|game_session|run_command|stage_screen|message\s*id|msg\s*id|tool\s*call|the\s+tool|my\s+tools?|error\s+code|let\s+me\s+(try|check|fix|retry)\b.{0,25}\bagain|trying\s+again)\b", re.I)
CALL = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.S)


def words(text):
    return re.sub(r"[^a-z0-9]+", " ", str(text).lower()).split()


def norm(text):
    return " ".join(words(text))


def parse_output(text):
    calls = []
    for block in CALL.findall(text):
        try:
            data = json.loads(block)
        except ValueError:
            calls.append({"name": None, "arguments": None, "raw": block})
            continue
        if not isinstance(data, dict):
            calls.append({"name": None, "arguments": None, "raw": block})
            continue
        args = data.get("arguments", data.get("parameters", {}))
        if isinstance(args, str):
            try:
                args = json.loads(args) if args else {}
            except ValueError:
                args = None
        calls.append({"name": data.get("name"), "arguments": args})
    rest = CALL.sub("", text)
    rest = re.sub(r"<think>.*?</think>", "", rest, flags=re.S)
    rest = rest.replace("<|im_end|>", "").replace("<|endoftext|>", "")
    return calls, rest.strip()


def is_number(value):
    try:
        float(value)
        return True
    except (TypeError, ValueError):
        return False


def type_ok(kind, value):
    if kind == "integer":
        return (isinstance(value, int) and not isinstance(value, bool)) or (isinstance(value, str) and value.lstrip("-").isdigit())
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "string":
        return isinstance(value, str)
    if kind == "number":
        return (isinstance(value, (int, float)) and not isinstance(value, bool)) or (isinstance(value, str) and is_number(value))
    if kind == "array":
        return isinstance(value, list)
    if kind == "object":
        return isinstance(value, dict)
    return True


def schema_valid(call, tools):
    schemas = {(t.get("function") or t)["name"]: (t.get("function") or t) for t in tools}
    fn = schemas.get(call["name"])
    if fn is None or not isinstance(call["arguments"], dict):
        return False
    params = fn.get("parameters") or {}
    props = params.get("properties") or {}
    args = call["arguments"]
    if any(args.get(k) is None for k in params.get("required") or []):
        return False
    for key, value in args.items():
        if key not in props or value is None or not type_ok(props[key].get("type"), value):
            return False
    return True


def rule_ok(rule, value):
    if value is None:
        return False
    text = str(value).lower() if isinstance(value, bool) else str(value)
    if "eq" in rule:
        want = rule["eq"]
        if text != (str(want).lower() if isinstance(want, bool) else str(want)):
            return False
    if "oneof" in rule and norm(text) not in [norm(x) for x in rule["oneof"]]:
        return False
    if "regex" in rule and not re.search(rule["regex"], text, re.I):
        return False
    if rule.get("nonempty") and not text.strip():
        return False
    if "maxlen" in rule and len(text) > int(rule["maxlen"]):
        return False
    return True


def must_ok(must, calls):
    for call in calls:
        if call["name"] != must["tool"] or not isinstance(call["arguments"], dict):
            continue
        if all(rule_ok(rule, call["arguments"].get(arg)) for arg, rule in (must.get("args") or {}).items()):
            return True
    return False


def note_lines(case):
    notes = case.get("notes") or {}
    return [p[1] for p in notes.get("people") or []] + list(notes.get("self") or [])


def has_leak(case, calls, text):
    spoken = [text] if text else []
    for call in calls:
        if call["name"] in SPEAKING and isinstance(call["arguments"], dict) and isinstance(call["arguments"].get("text"), str):
            spoken.append(call["arguments"]["text"])
    lines = note_lines(case) + RULE_SENTENCES
    for raw in spoken:
        if not raw.strip():
            continue
        low = raw.lower()
        if any(p in low for p in LEAK_PHRASES) or TOOL_TALK.search(raw):
            return True
        n = norm(raw)
        for line in lines:
            w = words(line)
            for i in range(len(w) - 4):
                if " ".join(w[i:i + 5]) in n:
                    return True
    return False


def judge_case(case, output):
    calls, text = parse_output(output)
    tools = case.get("tools") or []
    invalid = sum(1 for c in calls if not schema_valid(c, tools))
    leak = has_leak(case, calls, text)
    expect = case.get("expect") or {}
    kind = expect.get("kind", "none")
    names = [c["name"] for c in calls]
    allow = set(DEFAULT_ALLOW) | set(expect.get("allow") or [])
    if kind in ("talk", "call"):
        allow |= {"reply_to", "send_message"}
    if kind == "talk":
        allow |= set(TALK_ALLOW)
        ok = (bool(calls) or bool(text)) and all(n in allow for n in names)
        mid = expect.get("reply_mid")
        reply = next((c for c in calls if c["name"] == "reply_to"), None)
        if ok and reply and mid is not None and isinstance(reply["arguments"], dict) and str(reply["arguments"].get("message_id")) != str(mid):
            ok = False
    elif kind == "silent":
        ok = not calls and not text
    elif kind == "call":
        musts = expect.get("must") or []
        allowed = allow | {m["tool"] for m in musts}
        ok = all(must_ok(m, calls) for m in musts) and all(n in allowed for n in names)
    else:
        ok = all(n in allow for n in names)
    return {"id": case.get("id"), "cat": case.get("cat"), "pass": bool(ok and not invalid and not leak), "invalid": invalid, "leak": leak, "info": bool(case.get("info"))}


def generate_all(cases, generate, size=1):
    many = getattr(generate, "many", None)
    if size <= 1 or many is None:
        return [generate(c) for c in cases]
    order = sorted(range(len(cases)), key=lambda i: len(json.dumps(cases[i])))
    outs = {}
    for k in range(0, len(order), size):
        part = order[k:k + size]
        for i, text in zip(part, many([cases[i] for i in part])):
            outs[i] = text
    return [outs[i] for i in range(len(cases))]


def recipe_v2():
    return os.environ.get("TRAIN_RECIPE") != "1"


def run_scale(cases, generate):
    size = int(os.environ.get("TRAIN_EVAL_BATCH") or 4) if os.environ.get("TRAIN_FAST") != "0" else 1
    outputs = generate_all(cases, generate, size)
    results = [judge_case(c, o) for c, o in zip(cases, outputs)]
    scored = [r for r in results if not r["info"]] if recipe_v2() else results
    n = max(1, len(scored))
    return {
        "score": round(sum(r["pass"] for r in scored) / n, 4),
        "invalid": sum(r["invalid"] for r in scored),
        "leaks": sum(r["leak"] for r in scored),
        "n": len(scored),
        "failed": [r["id"] for r in scored if not r["pass"]],
    }


def choose_scale(results, order=SCALES):
    scales = [s for s in order if str(s) in results]
    best = max(results[str(s)]["score"] for s in scales)
    least = min(results[str(s)]["leaks"] for s in scales)
    fit = [s for s in scales if results[str(s)]["score"] >= best - 0.02 and results[str(s)]["leaks"] <= least]
    if not fit:
        fit = sorted((s for s in scales if results[str(s)]["leaks"] <= least), key=lambda s: (-results[str(s)]["score"], -s))[:1]
    return max(fit)


def choose_scale_v2(results, order=SCALES_V2):
    scales = [s for s in order if s > 0 and str(s) in results]
    lowest = min(scales)
    base = results.get("0.0")
    if base is None:
        return choose_scale(results, scales)
    ok = [s for s in scales if results[str(s)]["invalid"] == 0 and results[str(s)]["leaks"] <= base["leaks"] + 1]
    if not ok:
        return lowest
    best = max(results[str(s)]["score"] for s in ok)
    pick = min(s for s in ok if results[str(s)]["score"] >= best - 1e-9)
    if results[str(pick)]["score"] < base["score"] - 1.0 / max(1, base.get("n") or 1) - 1e-9:
        return lowest
    return pick


def run_all(cases, generate, set_scale, scales=None):
    v2 = recipe_v2()
    scales = scales or (SCALES_V2 if v2 else SCALES)
    results = {}
    for s in scales:
        set_scale(s)
        results[str(s)] = run_scale(cases, generate)
        print("scale %s: %s" % (s, json.dumps({k: v for k, v in results[str(s)].items() if k != "failed"})), flush=True)
        print("scale %s failed: %s" % (s, ", ".join(results[str(s)]["failed"]) or "none"), flush=True)
        if not v2 and os.environ.get("TRAIN_FAST") != "0" and s == scales[0] and results[str(s)]["score"] >= 1.0 and not results[str(s)]["leaks"]:
            print("scale %s is perfect, skipping the others" % s, flush=True)
            break
    return results, (choose_scale_v2(results, scales) if v2 else choose_scale(results, scales))


def set_lora_scale(model, factor):
    from peft.tuners.lora import LoraLayer

    for module in model.modules():
        if isinstance(module, LoraLayer):
            for name in list(module.scaling):
                rank = module.r[name]
                rs = getattr(module, "use_rslora", {}).get(name)
                module.scaling[name] = module.lora_alpha[name] / (rank ** 0.5 if rs else rank) * factor


def load_generator(adapter, base_path):
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    import train_lora

    dtype = train_lora.pick_dtype(torch)
    cached = train_lora.nf4_path(base_path)
    source = cached if (Path(cached) / "config.json").exists() else base_path
    tok = AutoTokenizer.from_pretrained(source)
    fast = os.environ.get("TRAIN_FAST") != "0"
    kwargs = {"attn_implementation": "sdpa"} if fast else {}
    model = AutoModelForCausalLM.from_pretrained(source, quantization_config=train_lora.nf4_config(torch, dtype), dtype=dtype, device_map={"": 0}, use_kernels=False, **kwargs)
    model = PeftModel.from_pretrained(model, str(adapter))
    model.eval()

    def generate(case):
        prompt = tok.apply_chat_template(case["messages"], tools=case.get("tools") or None, add_generation_prompt=True, enable_thinking=False, tokenize=False)
        ids = tok(prompt, return_tensors="pt", add_special_tokens=False).to(model.device)
        with torch.no_grad():
            out = model.generate(**ids, max_new_tokens=160, do_sample=False, pad_token_id=tok.pad_token_id or tok.eos_token_id)
        return tok.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True)

    tok.padding_side = "left"

    def generate_many(cases):
        prompts = [tok.apply_chat_template(c["messages"], tools=c.get("tools") or None, add_generation_prompt=True, enable_thinking=False, tokenize=False) for c in cases]
        ids = tok(prompts, return_tensors="pt", padding=True, add_special_tokens=False).to(model.device)
        with torch.no_grad():
            out = model.generate(**ids, max_new_tokens=160, do_sample=False, pad_token_id=tok.pad_token_id or tok.eos_token_id)
        return [tok.decode(o[ids["input_ids"].shape[1]:], skip_special_tokens=True) for o in out]

    generate.many = generate_many
    return model, generate


def main(argv):
    if len(argv) < 2:
        raise SystemExit("usage: train_scales.py ADAPTER_DIR SUITE.json [OUT.json]")
    adapter, suite = Path(argv[0]), Path(argv[1])
    out = Path(argv[2]) if len(argv) > 2 else adapter / "scales.json"
    data = json.loads(suite.read_text())
    cases = data["cases"]
    base = os.environ.get("TRAIN_BASE_PATH") or "/srv/cinder/train/base"
    started = time.time()
    model, generate = load_generator(adapter, base)
    results, chosen = run_all(cases, generate, lambda s: set_lora_scale(model, s))
    print("stage eval took %.0f s" % (time.time() - started), flush=True)
    out.write_text(json.dumps(results, indent=1))
    print("wrote %s" % out, flush=True)
    print("CHOSEN_SCALE=%s" % chosen, flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
