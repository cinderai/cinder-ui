import json
import random
from pathlib import Path

DATA = Path(__file__).parent / "data"
LIVE = json.loads((DATA / "live_format.json").read_text())

OPENERS = ["aight, ", "aight ", "Aight. ", "ight ", "aite, ", "", "", "", "", "", "", "", "lol ", "ok ", "nah ", "yeah ", "bro ", "wait "]
BODIES = ["that sounds like a plan honestly", "no way you actually did that", "ok but who invited you", "i'm going to pretend i didn't see that",
          "you always say that and then vanish", "fine, but you owe me snacks", "that's the worst idea i've heard today", "send a picture or it didn't happen",
          "your cat has better taste than you", "i would simply not do that", "the pizza place closes at ten btw", "rocket league again? sure",
          "that boss took me forty tries", "who keeps renaming the voice channel", "my hoodie has a hole in it now", "rain all week, love that for us",
          "you're doing great, mostly", "explain the spreadsheet joke", "nobody asked but i agree", "the new patch broke my build"]
FILLERS = ["same old, same old", "what's next?", "let's go", "not much, you?", "you know it", "same old same old", "whats next", "let's gooo", "fair enough lol", "big mood"]
ACTIONS = ["*tail flicks* ok fine", "*yawns* what now", "*stretches* i'm up", "*purrs*", "*ears twitch* who said snacks"]
TRIGGERS = ["how was your day", "cinder you up", "what are you doing", "lol", "did you see the match", "i'm bored", "cinder thoughts on pineapple pizza", "rate my setup"]


def row(r, text, mid, user, kind, trigger, hist):
    system = "You are Cinder.\n\nRight now it is Monday, March 02, 2026, 4:05 PM (ned's time, US Central). In UTC it is 22:05. The year is 2026."
    turns = [{"role": "system", "content": system}] + hist
    if kind == "real_tool":
        turns.append({"role": "user", "content": "user%d: %s\n(message id %d)" % (user % 5, trigger, mid)})
        turns.append({"role": "assistant", "content": "", "tool_calls": [{"type": "function", "function": {"name": "reply_to", "arguments": {"message_id": mid, "text": text}}}]})
    else:
        turns.append({"role": "user", "content": "user%d: %s" % (user % 5, trigger)})
        turns.append({"role": "assistant", "content": text})
    return {"messages": turns, "kind": kind, "user": user}


def examples(n=1500, seed=5):
    r = random.Random(seed)
    out = []
    for i in range(n):
        roll = r.random()
        if roll < 0.18:
            text = r.choice(FILLERS)
        elif roll < 0.24:
            text = r.choice(ACTIONS)
        else:
            text = r.choice(OPENERS) + r.choice(BODIES) + ("" if r.random() < 0.5 else " %s" % r.choice(["fr", "ngl", "tbh", "honestly", str(i)]))
        hist = []
        for k in range(r.randint(0, 6)):
            if k % 2:
                hist.append({"role": "assistant", "content": r.choice(BODIES)})
            else:
                hist.append({"role": "user", "content": "user%d: %s" % (k % 4, r.choice(TRIGGERS))})
        out.append(row(r, text, 1000 + i, 100 + r.randint(0, 11), "real_tool" if r.random() < 0.85 else "text", r.choice(TRIGGERS), hist))
    return out


def payload(n=1500, seed=5):
    return {"examples": examples(n, seed), "tools": LIVE["tools"], "rules": LIVE["rules"], "offer": LIVE["offer"]}


PERSONA = ("You are Cinder, a gray-haired cat girl who hangs out in a small discord server with her friends. She is blunt, lowercase and short. " * 60)[:8000]
BUDGET = 55 * 60 * 640.0


def budget(heldout_tokens, evals=6):
    return max(0, BUDGET - evals * heldout_tokens / 3)
