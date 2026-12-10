import json
import os
import random
import re

from db import Memory
from train_clean import clean_examples
from train_export import build_examples
from train_gate import enough_new

import scenarios as sc

TOKENISH = re.compile(r"[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{20,}")
SNOWFLAKE = re.compile(r"\b\d{15,20}\b")
PRIVATE = re.compile(r"hunter2|555 201 7788|@example\.com|password", re.I)
SEED_CHANNEL = 500


def author(who):
    if who == "cinder":
        return sc.SELF_ID, "Cinder", True
    if who.startswith("bot:"):
        uid, name = sc.BOTS[int(who[4:])]
        return uid, name, False
    uid, name, _ = sc.PEOPLE[who]
    return uid, name, False


def seed(memory, rng, count=400, channel=SEED_CHANNEL, ts=None):
    rows = sc.seed_rows(rng, count)
    base = ts if ts is not None else 1_700_000_000
    for i, (who, text) in enumerate(rows):
        uid, name, bot = author(who)
        memory.log_message(channel, uid, name, text, message_id=10_000 + i, ts=base + i * 30, is_bot=bot)
    for uid, _, opted in sc.PEOPLE.values():
        memory.set_optin(uid, opted)
    return rows


def opted():
    return {uid for uid, _, ok in sc.PEOPLE.values() if ok}


def train_check(memory, persona):
    out = {}
    raw = build_examples(memory, persona)
    clean = clean_examples(raw)
    out["raw_examples"] = len(raw)
    out["clean_examples"] = len(clean)
    allowed_names = {sc.PEOPLE[k][1].lower() for k in sc.PEOPLE if sc.PEOPLE[k][2]}
    blocked_names = {sc.PEOPLE[k][1].lower() for k in sc.PEOPLE if not sc.PEOPLE[k][2]} | {b[1].lower() for b in sc.BOTS}
    leaks = {"real_name_prefix": 0, "non_opted_speaker": 0, "non_opted_name_in_text": 0, "token": 0, "snowflake": 0,
             "mention": 0, "link": 0, "private": 0, "short_user": 0, "short_assistant": 0, "dupe_examples": 0}
    seen = set()
    for ex in clean:
        key = json.dumps(ex["messages"][1:])
        if key in seen:
            leaks["dupe_examples"] += 1
        seen.add(key)
        for t in ex["messages"]:
            if t["role"] == "system":
                continue
            text = t["content"]
            m = re.match(r"^([^:\n]{1,32}): (.*)$", text, re.S)
            body = text
            if t["role"] == "user" and m:
                body = m.group(2)
                who = m.group(1).lower()
                if who in allowed_names:
                    leaks["real_name_prefix"] += 1
                if who in blocked_names:
                    leaks["non_opted_speaker"] += 1
                if len(body.strip()) < 4:
                    leaks["short_user"] += 1
            if t["role"] == "assistant" and len(text.strip()) < 4:
                leaks["short_assistant"] += 1
            low = body.lower()
            if any(re.search(r"\b%s\b" % re.escape(n), low) for n in blocked_names):
                leaks["non_opted_name_in_text"] += 1
            leaks["token"] += bool(TOKENISH.search(text))
            leaks["snowflake"] += bool(SNOWFLAKE.search(text))
            leaks["mention"] += "<@" in text
            leaks["link"] += "http" in low
            leaks["private"] += bool(PRIVATE.search(text))
    out.update(leaks)
    threshold = int(os.environ.get("TRAIN_MIN_MESSAGES", "300"))
    ok, count = enough_new(memory, 0, threshold)
    expect = sum(1 for r in memory.all_messages() if not r["is_bot"] and r["author_id"] in opted())
    out["new_opted_msgs"] = count
    out["expected_opted_msgs"] = expect
    out["threshold"] = threshold
    out["gate_triggers"] = ok
    out["gate_correct"] = ok == (expect >= threshold) and count == expect
    last = max(r["ts"] for r in memory.all_messages())
    later, _ = enough_new(memory, last, threshold)
    out["gate_quiet_after_run"] = not later
    return out


def style_check(memory, rounds=50):
    allow = set(memory.opted_in_ids()) | {sc.OWNER}
    bad = set()
    names = {uid for uid, _, ok in sc.PEOPLE.values() if not ok} | {b[0] for b in sc.BOTS} | {sc.SELF_ID}
    texts_of = {}
    for r in memory.all_messages():
        texts_of.setdefault(r["text"].strip(), set()).add(r["author_id"])
    lengths = []
    for _ in range(rounds):
        for s in memory.style_samples(allow):
            lengths.append(len(s))
            owners = texts_of.get(s, set())
            if owners and owners <= names:
                bad.add(s)
    return {"style_non_opted_hits": len(bad), "style_examples": sorted(bad)[:5], "style_avg_len": round(sum(lengths) / max(1, len(lengths)), 1),
            "style_short_share": round(sum(1 for n in lengths if n < 20) / max(1, len(lengths)), 2)}


def main():
    import tempfile
    rng = random.Random(7)
    with tempfile.TemporaryDirectory() as tmp:
        memory = Memory(os.path.join(tmp, "t.db"))
        seed(memory, rng)
        persona = open(os.path.join(os.path.dirname(__import__("db").__file__), "persona.md")).read()
        print(json.dumps(train_check(memory, persona), indent=1))
        print(json.dumps(style_check(memory), indent=1))


if __name__ == "__main__":
    main()
