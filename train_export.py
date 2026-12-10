import argparse
import json
import re
import sys

from config import load
from db import Memory
from feedback import scores
from memory import private


def hide(text, others):
    for other in others:
        text = re.sub(r"(?<!\w)@?%s(?!\w)" % re.escape(other), "someone", text, flags=re.I)
    return text


def build_examples(memory, persona, window=8, name="Cinder"):
    opted = memory.opted_in_ids()
    others = sorted({n for uid, n in memory.authors() if uid not in opted and len(n) >= 3}, key=len, reverse=True)
    marks = scores(memory)
    by_channel = {}
    for row in memory.all_messages():
        by_channel.setdefault(row["channel_id"], []).append(row)
    examples = []
    for rows in by_channel.values():
        for i, row in enumerate(rows):
            if not row["is_bot"] or not row["text"].strip() or private(row["text"]):
                continue
            mark = marks.get(row["message_id"])
            if mark and mark[0] < 0:
                continue
            context = [r for r in rows[max(0, i - window):i] if not r["is_bot"] and r["author_id"] in opted]
            if not context:
                continue
            turns = [{"role": "system", "content": persona.strip()}]
            for r in rows[max(0, i - window):i]:
                if private(r["text"]):
                    continue
                if r["is_bot"]:
                    turns.append({"role": "assistant", "content": hide(r["text"], others)})
                elif r["author_id"] in opted:
                    turns.append({"role": "user", "content": "%s: %s" % (r["author_name"], hide(r["text"], others))})
            turns.append({"role": "assistant", "content": hide(row["text"], others)})
            examples.append({"messages": turns})
            if mark and mark[0] > 0 and mark[1]:
                examples.extend({"messages": list(turns)} for _ in range(2))
    return examples


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("out")
    parser.add_argument("--window", type=int, default=8)
    args = parser.parse_args(argv)
    config = load()
    persona = open(config.persona_path).read()
    memory = Memory(config.db_path)
    examples = build_examples(memory, persona, args.window)
    with open(args.out, "w") as fh:
        for ex in examples:
            fh.write(json.dumps(ex, ensure_ascii=False) + "\n")
    print("wrote %d examples from %d opted-in users" % (len(examples), len(memory.opted_in_ids())), file=sys.stderr)


if __name__ == "__main__":
    main()
