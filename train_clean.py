import re

LINK = re.compile(r"https?://\S+|www\.\S+", re.I)
MENTION = re.compile(r"<@[!&]?\d+>|<#\d+>|@everyone|@here")
BIG_ID = re.compile(r"\b\d{15,20}\b")
PREFIX = re.compile(r"^([^:\n]{1,32}): (.*)$", re.S)


def scrub(text, names):
    text = MENTION.sub("@someone", text)
    text = BIG_ID.sub("", text)
    for real, fake in names.items():
        text = re.sub(re.escape(real), fake, text, flags=re.I)
    return text.strip()


def clean_example(example, min_chars=4):
    names = {}
    turns = example["messages"]
    for turn in turns:
        if turn["role"] == "user":
            m = PREFIX.match(turn["content"])
            if m and m.group(1) not in names:
                names[m.group(1)] = "user%d" % (len(names) + 1)
    out = []
    for turn in turns:
        if turn["role"] == "system":
            out.append(dict(turn))
            continue
        text = turn["content"]
        if LINK.search(text):
            if turn["role"] == "assistant":
                return None
            continue
        if turn["role"] == "user":
            m = PREFIX.match(text)
            body = m.group(2) if m else text
            if len(scrub(body, names)) < min_chars:
                continue
        elif len(text.strip()) < min_chars:
            return None
        out.append({"role": turn["role"], "content": scrub(text, names)})
    if not any(t["role"] == "user" for t in out) or out[-1]["role"] != "assistant":
        return None
    return {"messages": out}


def clean_examples(examples, min_chars=4):
    cleaned = (clean_example(e, min_chars) for e in examples)
    return [e for e in cleaned if e]
