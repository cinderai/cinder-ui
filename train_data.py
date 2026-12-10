import json
import os
import random
import re
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ALWAYS = ["send_message", "reply_to", "react", "remember", "forget_fact", "generate_image", "set_expression", "set_mood"]
SPEAKING = ("reply_to", "send_message", "send_message_to", "dm_user")
RULE_SENTENCES = ["Never type stage directions", "Keep messages short", "Use the tools to do things"]
TEXT_SHARE = 0.20
USER_SHARE = 0.15
SILENT_SHARE = 0.05
GENERAL_SHARE = 0.12
SYNTH_COUNT = 300
IM_END = "<|im_end|>"
CORE = ["send_message", "reply_to", "react", "remember"]
FULL_SHARE = 0.10
TOOLS_MIN = 6
TOOLS_MAX = 10
HEAD_CHARS = 800

CLOCK = "Right now it is {day}, {month} {dom:02d}, {year}, {hour}:{minute:02d} {ampm} (ned's time, US Central). In UTC it is {uh:02d}:{um:02d}. The year is {year}. Use this for any time, date, age or how-long-ago question, never guess and never say it is an older year."
PEOPLE_HEAD = "Your own notes, things you remember (the name in brackets is who it's about; fix them with remember and forget_fact when they change):"
SELF_HEAD = "About yourself (how you've been, running jokes, promises you made):"

MINIMAL = {
    "send_message": ({"text": "string"}, ["text"]),
    "reply_to": ({"message_id": "integer", "text": "string"}, ["message_id", "text"]),
    "react": ({"message_id": "integer", "emoji": "string"}, ["message_id", "emoji"]),
    "remember": ({"fact": "string", "about": "string", "kind": "string", "weight": "integer"}, ["fact"]),
    "forget_fact": ({"query": "string"}, ["query"]),
    "generate_image": ({"prompt": "string", "of_myself": "boolean"}, ["prompt"]),
    "set_expression": ({"emotion": "string", "seconds": "integer"}, ["emotion"]),
    "set_mood": ({"mood": "string", "minutes": "integer"}, ["mood"]),
    "join_voice": ({"channel_id": "integer"}, []),
    "leave_voice": ({}, []),
    "set_status": ({"text": "string", "kind": "string"}, ["text"]),
    "dm_user": ({"user": "string", "text": "string", "expect_reply": "boolean"}, ["user", "text"]),
    "find_user": ({"name": "string"}, ["name"]),
    "read_channel": ({"channel": "string", "count": "integer"}, ["channel"]),
    "send_message_to": ({"channel": "string", "text": "string"}, ["channel", "text"]),
    "web_search": ({"query": "string"}, ["query"]),
    "screenshot": ({}, []),
    "set_outfit": ({"outfit": "string", "minutes": "integer"}, ["outfit"]),
    "set_background": ({"scene": "string", "minutes": "integer"}, ["scene"]),
    "steam_search": ({"query": "string"}, ["query"]),
    "steam_launch": ({"appid": "integer"}, ["appid"]),
    "think_deeper": ({"question": "string"}, ["question"]),
}


def minimal_tools():
    out = []
    for name, (props, req) in MINIMAL.items():
        schema = {"type": "object", "properties": {k: {"type": v} for k, v in props.items()}, "required": req}
        out.append({"type": "function", "function": {"name": name, "description": name.replace("_", " "), "parameters": schema}})
    return out


def norm(text):
    return re.sub(r"[^a-z0-9]+", " ", str(text).lower()).strip()


def shingles(text, n=5):
    words = norm(text).split()
    return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}


def tool_name(tool):
    return (tool.get("function") or tool).get("name")


def parse_args(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def split_target(message):
    calls = []
    for call in message.get("tool_calls") or []:
        fn = call.get("function") or call
        calls.append({"name": fn.get("name"), "arguments": parse_args(fn.get("arguments"))})
    return {"content": (message.get("content") or "").strip(), "tool_calls": calls}


def spoken(target):
    parts = [target["content"]]
    for call in target["tool_calls"]:
        if call["name"] in SPEAKING:
            parts.extend(str(v) for v in call["arguments"].values() if isinstance(v, str))
    return "\n".join(p for p in parts if p)


def system_of(messages):
    return next((m["content"] for m in messages if m["role"] == "system"), "") or ""


def notes_of(system, rules):
    if rules and rules in system:
        return system.split(rules, 1)[1]
    lines = [ln for ln in system.splitlines() if ln.startswith("- ") or ln.startswith("Right now it is")]
    return "\n".join(lines)


def leak_reason(item, rules, tool_names):
    target = item["target"]
    text = spoken(target)
    low = text.lower()
    for bad in ("remember self", "message id", "message_id", "<tool_call>", "</tool_call>"):
        if bad in low:
            return "banned phrase"
    for name in tool_names:
        if "_" in name and re.search(r"(?<![a-z_])%s(?![a-z_])" % re.escape(name), low):
            return "tool name"
    if re.search(r"\breact\b", low):
        return "tool name"
    mine = shingles(text)
    if not mine:
        return None
    guarded = shingles(notes_of(system_of(item["messages"]), rules)) | shingles(rules)
    for sentence in RULE_SENTENCES:
        guarded |= shingles(sentence + " " + sentence)
    if mine & guarded:
        return "shingle"
    return None


def target_key(target):
    return norm(spoken(target) + " " + " ".join(c["name"] for c in target["tool_calls"]))


def prompt_key(messages):
    users = [m["content"] for m in messages if m["role"] == "user"]
    return norm(users[-1]) if users else ""


def load_general(path=None):
    rows = []
    for line in Path(path or HERE / "train_general.jsonl").read_text().splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def load_persona():
    parts = []
    for name in ("persona.md", "appearance.md"):
        f = HERE / name
        if f.exists():
            parts.append(f.read_text().strip())
    return "\n\n".join(parts) or "You are Cinder, a cat girl who hangs out in a small private discord server with her friends."


NAMES = ["mia", "joe", "mo", "kai", "lena", "sam", "ravi", "zoe", "dex", "nora", "tess", "otis", "june", "arlo", "bex", "yuri", "pip", "cass"]
PLACES = ["general", "memes", "gaming", "music", "announcements", "random", "art", "movies"]
GAMES = [("Hollow Knight", 367520), ("Celeste", 504230), ("Stardew Valley", 413150), ("Vampire Survivors", 1794680), ("Terraria", 105600), ("Rocket League", 252950), ("Deep Rock Galactic", 548430)]
FOODS = ["strawberry milk", "spicy ramen", "cold pizza", "mango tea", "oat cookies", "mint ice cream", "garlic bread", "black coffee", "sour gummies"]
EMOJI = ["😂", "💀", "😭", "🔥", "❤️", "👀", "🫡", "😹", "🥺", "🙄", "👍", "✨"]
MOODS = ["hyper", "smug", "sleepy", "sassy", "curious", "chaotic", "soft"]
FACES = ["happy", "smug", "sad", "surprised", "laugh", "sleepy", "annoyed", "excited"]
SCENES = ["goth", "cozy", "gamer", "morning", "sakura", "neon", "fort", "stage"]
OUTFITS = ["hoodie", "pajamas", "sweater", "witch", "maid", "yukata", "leather", "flannel", "cathoodie", "wintercoat", "sailor"]
FILLER = [("mia", "ok i'm back"), ("joe", "anyone seen my charger"), ("mo", "this song is stuck in my head"), ("kai", "brb food"), ("lena", "the new patch is so bad"), ("sam", "who's up for a game later"), ("zoe", "it's raining again"), ("dex", "my cat just knocked over a plant"), ("nora", "monday already??"), ("tess", "i need a nap")]
SELF_FILLER = ["lol", "same", "that's wild", "nope", "no way", "ok sure", "idk man", "ugh", "ha", "fair"]
PEOPLE_NOTES = [("mia", "likes strawberry milk"), ("joe", "is learning guitar"), ("mo", "works night shifts"), ("kai", "hates cilantro"), ("lena", "plays a lot of Celeste"), ("sam", "has a dog called biscuit"), ("zoe", "birthday is in march"), ("dex", "is afraid of moths"), ("nora", "studies marine biology"), ("tess", "always online late")]
SELF_NOTES = ["running joke with mo about the haunted fridge", "promised kai a rematch at rocket league", "been in a chaotic mood this week", "owes lena a drawing", "pretends to hate mondays"]


def pick(r, seq):
    return r.choice(seq)


def two(r):
    return r.sample(NAMES, 2)


def s_reply_chat(r, mid):
    w = pick(r, NAMES)
    user = pick(r, ["hey cinder you awake?", "cinder what are you up to", "good morning gremlin", "cinder say something funny", "be honest, am i annoying", "cinder help me pick a snack"])
    reply = pick(r, ["{w} that's the dumbest thing i've heard all day", "yeah i'm up, what do you want", "nope, not touching that", "ok but why though", "sure, ten minutes", "lol no", "you're wrong but go on", "{w} you're being weird again"]).format(w=w)
    return {"chat": [(w, user)], "calls": [("reply_to", {"message_id": mid, "text": reply})]}


def s_reply_question(r, mid):
    w = pick(r, NAMES)
    q, a = pick(r, [
        ("cinder what's your favorite color", "black, obviously. gray if i'm feeling soft"),
        ("do you like rain", "yeah, it's the only weather that doesn't try to talk to me"),
        ("cinder would you rather fight a horse sized duck or ten duck sized horses", "ten tiny horses, i'm not an idiot"),
        ("is a hot dog a sandwich", "no. don't start this again"),
        ("what time do you sleep", "when i'm bored, which is never"),
        ("cinder pineapple on pizza?", "it's fine. i said it, come get me"),
    ])
    return {"chat": [(w, q)], "calls": [("reply_to", {"message_id": mid, "text": a})]}


def s_reply_roast(r, mid):
    w = pick(r, NAMES)
    q, a = pick(r, [
        ("cinder you're so slow lol", "says the one who typed that with two fingers"),
        ("nobody asked you cinder", "and yet here you are replying"),
        ("cinder your jokes are bad", "you laughed last time, i have receipts"),
        ("you're just a bot", "and you're just a guy, we all have problems"),
    ])
    return {"chat": [(w, q)], "calls": [("reply_to", {"message_id": mid, "text": a})]}


def s_react_only(r, mid):
    w = pick(r, NAMES)
    t = pick(r, ["i just beat the boss on my first try", "look at my cat", "i found a pizza slice under the couch", "finally finished my art", "my code compiled at last"])
    return {"chat": [(w, t)], "calls": [("react", {"message_id": mid, "emoji": pick(r, EMOJI)})]}


def s_react_reply(r, mid):
    w = pick(r, NAMES)
    t, a = pick(r, [
        ("i got the job!!", "about time, you were insufferable waiting"),
        ("my cat learned to open doors", "she's going to take over the house, enjoy it"),
        ("i just ran my first 5k", "ok that's actually impressive"),
        ("i passed my exam", "knew you would, don't make it weird"),
    ])
    return {"chat": [(w, t)], "calls": [("react", {"message_id": mid, "emoji": pick(r, EMOJI)}), ("reply_to", {"message_id": mid, "text": a})]}


def s_send_new(r, mid):
    a, b = two(r)
    return {"chat": [(a, "so quiet in here"), (b, "yeah nobody's talking")], "calls": [("send_message", {"text": pick(r, ["hot take: breakfast for dinner is the best meal", "ok who's gonna play something tonight", "i just remembered you all owe me snacks", "random question, what's the worst game you ever finished"])})]}


def s_remember_person(r, mid):
    w = pick(r, NAMES)
    f = pick(r, FOODS)
    fact, said, a = pick(r, [
        ("likes %s" % f, "i love %s, i could eat it every day" % f, "noted, i'll bring it up at the worst time"),
        ("plays guitar in a band", "my band has a gig next week", "of course you do, send a clip"),
        ("has an exam on friday", "i have an exam on friday and i'm not ready", "good luck, don't panic-post"),
        ("moved to a new apartment", "i finally moved into the new apartment", "finally, the old place sounded awful"),
    ])
    return {"chat": [(w, said)], "calls": [("remember", {"fact": fact, "about": w, "kind": pick(r, ["preference", "fact", "event"]), "weight": r.randint(2, 4)}), ("reply_to", {"message_id": mid, "text": a})]}


def s_remember_self(r, mid):
    w = pick(r, NAMES)
    fact, kind = pick(r, [("promised %s to play a round tonight" % w, "event"), ("has a running joke with %s about socks" % w, "joke"), ("told %s she would stop being rude before noon" % w, "event")])
    return {"chat": [(w, pick(r, ["you better keep that promise", "don't forget what you said", "this is going in the hall of fame"]))],
            "calls": [("remember", {"fact": fact, "about": "self", "kind": kind, "weight": r.randint(1, 3)}), ("reply_to", {"message_id": mid, "text": pick(r, ["i never forget, that's the problem", "relax, it's written down", "yeah yeah"])})]}


def s_remember_server(r, mid):
    w = pick(r, NAMES)
    fact, t = pick(r, [("movie night is every sunday", "movie night is every sunday btw"), ("the server has a no spoilers rule in #movies", "reminder, no spoilers in movies"), ("game night moved to saturday", "game night is saturday now")])
    return {"chat": [(w, t)], "calls": [("remember", {"fact": fact, "about": "server", "kind": "fact", "weight": 3}), ("react", {"message_id": mid, "emoji": "👍"})]}


def s_remember_quiet(r, mid):
    w = pick(r, NAMES)
    f = pick(r, FOODS)
    return {"chat": [(w, "cinder btw my favorite snack is %s" % f)], "calls": [("remember", {"fact": "favorite snack is %s" % f, "about": w, "kind": "preference", "weight": 2}), ("react", {"message_id": mid, "emoji": pick(r, EMOJI)})]}


def s_forget(r, mid):
    w = pick(r, NAMES)
    f = pick(r, FOODS)
    return {"chat": [(w, "cinder forget that i like %s, it's not true anymore" % f)], "people": [(w, "likes %s" % f)],
            "calls": [("forget_fact", {"query": f}), ("reply_to", {"message_id": mid, "text": pick(r, ["done, never heard of it", "wiped, your secret is safe", "ok it's gone"])})]}


def s_update_fact(r, mid):
    w = pick(r, NAMES)
    old, new = r.sample(FOODS, 2)
    return {"chat": [(w, "i switched, i like %s now, not %s" % (new, old))], "people": [(w, "likes %s" % old)],
            "calls": [("forget_fact", {"query": old}), ("remember", {"fact": "likes %s" % new, "about": w, "kind": "preference", "weight": 3}), ("reply_to", {"message_id": mid, "text": pick(r, ["fickle, i respect it", "updated, you traitor", "fine, new rules"])})]}


def s_notes_reply(r, mid):
    w = pick(r, NAMES)
    f = pick(r, FOODS)
    return {"chat": [(w, pick(r, ["cinder what do i usually order", "do you remember my favorite snack", "guess what i'm eating"]))], "people": [(w, "likes %s" % f)],
            "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["%s, you're not complicated" % f, "%s again? sure" % f, "i'd say %s and i'm never wrong" % f])})]}


def s_join_voice(r, mid):
    w = pick(r, NAMES)
    args = {}
    if r.random() < 0.4:
        args = {"channel_id": r.randint(10 ** 17, 10 ** 18 - 1)}
    return {"chat": [(w, pick(r, ["cinder hop in vc", "come talk to us in voice", "join voice, we're playing"]))], "calls": [("join_voice", args), ("reply_to", {"message_id": mid, "text": pick(r, ["coming", "ok but i'm not singing", "give me a sec"])})]}


def s_leave_voice(r, mid):
    w = pick(r, NAMES)
    return {"chat": [(w, pick(r, ["ok cinder you can leave vc", "cinder get out of voice", "we're done, bye cinder"]))], "calls": [("leave_voice", {}), ("reply_to", {"message_id": mid, "text": pick(r, ["bye losers", "finally, my ears", "later"])})]}


def s_set_mood(r, mid):
    w = pick(r, NAMES)
    m = pick(r, MOODS)
    return {"chat": [(w, "cinder be %s for a bit" % m)], "calls": [("set_mood", {"mood": m, "minutes": r.choice([15, 30, 45, 60, 90])}), ("reply_to", {"message_id": mid, "text": pick(r, ["fine", "ok but you asked for this", "watch me"])})]}


def s_set_expression(r, mid):
    w = pick(r, NAMES)
    e = pick(r, FACES)
    return {"chat": [(w, pick(r, ["cinder make a face", "show me your %s face" % e, "look at the camera"]))], "calls": [("set_expression", {"emotion": e, "seconds": r.randint(3, 12)}), ("reply_to", {"message_id": mid, "text": pick(r, ["there", "happy now", "you're welcome"])})]}


def s_set_status(r, mid):
    w = pick(r, NAMES)
    g = pick(r, GAMES)[0]
    return {"chat": [(w, "cinder set your status to %s" % g)], "calls": [("set_status", {"text": g, "kind": "playing"}), ("reply_to", {"message_id": mid, "text": pick(r, ["done", "ok it's up", "there, everyone can see"])})]}


def s_dm(r, mid):
    a, b = two(r)
    t = pick(r, ["dinner is ready", "the game starts in ten", "your package arrived", "stop ignoring me"])
    return {"chat": [(a, "cinder tell %s %s" % (b, t))], "calls": [("dm_user", {"user": b, "text": t, "expect_reply": False}), ("reply_to", {"message_id": mid, "text": pick(r, ["sent", "told them", "ok messaging now"])})]}


def s_dm_ask(r, mid):
    a, b = two(r)
    q = pick(r, ["are you coming tonight?", "did you finish the thing?", "what do you want for lunch?"])
    return {"chat": [(a, "cinder ask %s %s" % (b, q[:-1] + " and tell me"))], "calls": [("dm_user", {"user": b, "text": q, "expect_reply": True})]}


def s_find_user(r, mid):
    a, b = two(r)
    return {"chat": [(a, "is %s around? tell them to check the pins" % b)], "calls": [("find_user", {"name": b})]}


def s_read_channel(r, mid):
    w = pick(r, NAMES)
    p = pick(r, PLACES)
    return {"chat": [(w, "cinder what are they saying in #%s" % p)], "calls": [("read_channel", {"channel": p, "count": r.choice([5, 10, 15, 20])})]}


def s_send_to(r, mid):
    w = pick(r, NAMES)
    p = pick(r, PLACES)
    t = pick(r, ["movie night is at 8", "who has the game key", "happy birthday to the best mod"])
    return {"chat": [(w, "cinder post in #%s: %s" % (p, t))], "calls": [("send_message_to", {"channel": p, "text": t}), ("react", {"message_id": mid, "emoji": "👍"})]}


def s_web(r, mid):
    w = pick(r, NAMES)
    q = pick(r, ["who won the last world cup", "how tall is mount everest", "best budget keyboard 2025", "when does the next steam sale start", "is it going to rain in chicago tomorrow"])
    return {"chat": [(w, "cinder look up %s" % q)], "calls": [("web_search", {"query": q})]}


def s_image(r, mid):
    w = pick(r, NAMES)
    p = pick(r, ["a capybara in a tiny hat", "a spooky castle at night", "a dragon eating ramen", "a robot watering plants", "two cats playing chess"])
    calls = [("generate_image", {"prompt": p, "of_myself": False})]
    if r.random() < 0.5:
        calls.append(("reply_to", {"message_id": mid, "text": pick(r, ["here you go", "behold", "it's cursed but it's yours"])}))
    return {"chat": [(w, pick(r, ["cinder draw me %s", "can you make a picture of %s", "generate %s"]) % p)], "calls": calls}


def s_image_self(r, mid):
    w = pick(r, NAMES)
    return {"chat": [(w, pick(r, ["draw yourself", "cinder draw a selfie", "show me what you look like right now"]))], "calls": [("generate_image", {"prompt": pick(r, ["a gray-haired cat girl in a dark hoodie", "a gray-haired cat girl waving at the camera", "a gray-haired cat girl on a rainy windowsill"]), "of_myself": True})]}


def s_screenshot(r, mid):
    w = pick(r, NAMES)
    return {"chat": [(w, pick(r, ["cinder show me your screen", "screenshot your desktop", "what are you doing on your pc"]))], "calls": [("screenshot", {})]}


def s_outfit(r, mid):
    w = pick(r, NAMES)
    o = pick(r, OUTFITS)
    return {"chat": [(w, "cinder wear the %s today" % o)], "calls": [("set_outfit", {"outfit": o, "minutes": r.choice([30, 60, 120])}), ("reply_to", {"message_id": mid, "text": pick(r, ["ok one sec", "better?", "fine"])})]}


def s_background(r, mid):
    w = pick(r, NAMES)
    s = pick(r, SCENES)
    return {"chat": [(w, "change your room to %s" % s)], "calls": [("set_background", {"scene": s, "minutes": r.choice([20, 30, 60])}), ("reply_to", {"message_id": mid, "text": pick(r, ["done", "cozy", "ok nice"])})]}


def s_steam_search(r, mid):
    w = pick(r, NAMES)
    g = pick(r, GAMES)[0]
    return {"chat": [(w, "cinder find %s on steam" % g)], "calls": [("steam_search", {"query": g})]}


def s_steam_launch(r, mid):
    w = pick(r, NAMES)
    g, appid = pick(r, GAMES)
    return {"chat": [(w, "cinder launch %s (app %d) for us" % (g, appid))], "calls": [("steam_launch", {"appid": appid}), ("reply_to", {"message_id": mid, "text": pick(r, ["launching", "ok loading it", "give it a minute"])})]}


def s_think(r, mid):
    w = pick(r, NAMES)
    a, b = r.randint(12, 99), r.randint(12, 99)
    return {"chat": [(w, "cinder what is %d times %d" % (a, b))], "calls": [("think_deeper", {"question": "What is %d times %d?" % (a, b)})]}


def s_silent_banter(r, mid):
    a, b = two(r)
    return {"chat": [(a, "did you watch the game"), (b, pick(r, ["yeah it was crazy", "no, was it good", "i fell asleep"])), (a, "%s you have to see the replay" % b)], "silent": True}


def s_silent_ack(r, mid):
    a = pick(r, NAMES)
    return {"chat": [(a, pick(r, ["ok", "lol", "k", "thanks", "nice", "gg"]))], "silent": True, "lead_cinder": True}


SCENARIOS = {
    s.__name__: s for s in [
        s_reply_chat, s_reply_question, s_reply_roast, s_react_only, s_react_reply, s_send_new, s_remember_person, s_remember_self,
        s_remember_server, s_remember_quiet, s_forget, s_update_fact, s_notes_reply, s_join_voice, s_leave_voice, s_set_mood,
        s_set_expression, s_set_status, s_dm, s_dm_ask, s_find_user, s_read_channel, s_send_to, s_web, s_image, s_image_self,
        s_screenshot, s_outfit, s_background, s_steam_search, s_steam_launch, s_think, s_silent_banter, s_silent_ack,
    ]
}


def clock_note(r):
    when = datetime(r.choice([2025, 2026]), r.randint(1, 12), r.randint(1, 28), r.randint(0, 23), r.randint(0, 59))
    utc = when + timedelta(hours=5 if 3 <= when.month <= 10 else 6)
    return CLOCK.format(day=when.strftime("%A"), month=when.strftime("%B"), dom=when.day, year=when.year, hour=when.hour % 12 or 12, minute=when.minute, ampm="AM" if when.hour < 12 else "PM", uh=utc.hour, um=utc.minute)


def notes_block(r, people, selfn):
    parts = [clock_note(r)]
    if people:
        parts.append(PEOPLE_HEAD + "\n" + "\n".join("- (%s) %s" % p for p in people))
    if selfn:
        parts.append(SELF_HEAD + "\n" + "\n".join("- %s" % s for s in selfn))
    return "\n\n".join(parts)


def pick_notes(r, forced):
    people = list(forced or [])
    if r.random() < 0.6:
        extra = [p for p in r.sample(PEOPLE_NOTES, r.randint(1, 3)) if p not in people and p[0] not in {x[0] for x in people}]
        people += extra
    r.shuffle(people)
    selfn = r.sample(SELF_NOTES, r.randint(1, 2)) if r.random() < 0.4 else []
    return people, selfn


def offered(r, by_name, needed):
    names = [n for n in ALWAYS if n in by_name]
    for n in needed:
        if n in by_name and n not in names:
            names.append(n)
    rest = [n for n in by_name if n not in names]
    names += r.sample(rest, min(len(rest), r.randint(0, 4)))
    order = {n: i for i, n in enumerate(by_name)}
    return [by_name[n] for n in sorted(names, key=order.get)]


def make_synthetic(r, count, tools, rules, persona):
    by_name = {tool_name(t): t for t in tools}
    usable = []
    for name, fn in SCENARIOS.items():
        probe = fn(random.Random(0), 1)
        need = {c[0] for c in probe.get("calls", [])}
        if need <= set(by_name):
            usable.append(fn)
    out, seen, tries = [], set(), 0
    silent_target = max(1, int(count * 0.05))
    while len(out) < count and tries < count * 30 and usable:
        tries += 1
        silent = sum(1 for i in out if i["kind"] == "silent")
        fn = r.choice(usable)
        mid = r.randint(100, 99999)
        sc = fn(r, mid)
        if sc.get("silent") and silent >= silent_target:
            continue
        chat = list(sc["chat"])
        lead = []
        if not sc.get("silent") or sc.get("lead_cinder"):
            for who, text in r.sample(FILLER, r.randint(0, 3)):
                lead.append(("u", who, text))
                if r.random() < 0.5:
                    lead.append(("c", None, r.choice(SELF_FILLER)))
        turns = [{"role": "system", "content": ""}]
        for kind, who, text in lead:
            turns.append({"role": "user", "content": "%s: %s" % (who, text)} if kind == "u" else {"role": "assistant", "content": text})
        for i, (who, text) in enumerate(chat):
            line = "%s: %s" % (who, text)
            if i == len(chat) - 1:
                line += "\n(message id %d)" % mid
            turns.append({"role": "user", "content": line})
        people, selfn = pick_notes(r, sc.get("people"))
        turns[0]["content"] = persona + "\n\n" + rules + "\n\n" + notes_block(r, people, selfn)
        calls = [{"name": n, "arguments": a} for n, a in sc.get("calls", [])]
        item = {"messages": turns, "tools": offered(r, by_name, [c["name"] for c in calls]), "target": {"content": "", "tool_calls": calls}, "kind": "silent" if sc.get("silent") else "synthetic", "user": 0, "scenario": fn.__name__}
        key = (prompt_key(turns), target_key(item["target"]))
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


GENERAL_SYSTEMS = [None, "You are a helpful assistant.", "You are a helpful assistant. Answer briefly."]


def make_general(r, count, rows):
    rows = list(rows)
    r.shuffle(rows)
    out = []
    for system in GENERAL_SYSTEMS:
        for row in rows:
            msgs = [{"role": "user", "content": row["q"]}]
            if system:
                msgs.insert(0, {"role": "system", "content": system})
            out.append({"messages": msgs, "tools": None, "target": {"content": row["a"], "tool_calls": []}, "kind": "general", "user": 0})
    return out[:count]


def from_example(ex, r, by_name):
    messages = ex["messages"]
    if not messages or messages[-1]["role"] != "assistant":
        return None
    target = split_target(messages[-1])
    kind = ex.get("kind") or "text"
    if kind != "real_tool":
        kind = "text"
        target = {"content": target["content"], "tool_calls": []}
    prompt = [dict(m) for m in messages[:-1]]
    if not any(m["role"] == "user" for m in prompt):
        return None
    tools = offered(r, by_name, [c["name"] for c in target["tool_calls"]]) if by_name else None
    return {"messages": prompt, "tools": tools, "target": target, "kind": kind, "user": ex.get("user") or 0}


def usable_target(item):
    t = item["target"]
    if not t["tool_calls"] and not t["content"]:
        return item["kind"] in ("silent", "real_tool", "text")
    if not t["tool_calls"] and len(t["content"]) < 2:
        return False
    speech = [c for c in t["tool_calls"] if c["name"] in ("reply_to", "send_message")]
    if speech and all(len(str(c["arguments"].get("text", "")).strip()) < 2 for c in speech):
        return False
    return True


def full_prompts():
    return os.environ.get("TRAIN_FULL_TOOLS") == "1"


def head_of(text, limit=HEAD_CHARS):
    out, n = [], 0
    for para in text.strip().split("\n\n"):
        if out and n + len(para) > limit:
            break
        out.append(para)
        n += len(para)
    return "\n\n".join(out) + "\n\n"


def compact_system(system, rules, limit=HEAD_CHARS):
    if not rules or rules not in system:
        return system
    head, tail = system.split(rules, 1)
    return head_of(head, limit) + rules + tail


def slim_tools(r, by_name, needed):
    names = [n for n in needed if n in by_name]
    for n in CORE:
        if n in by_name and n not in names:
            names.append(n)
    want = max(len(names), r.randint(TOOLS_MIN, TOOLS_MAX))
    rest = [n for n in by_name if n not in names]
    names += r.sample(rest, min(len(rest), want - len(names)))
    order = {n: i for i, n in enumerate(by_name)}
    return [by_name[n] for n in sorted(names, key=order.get)]


def slim(items, tools, rules, seed=1234, share=FULL_SHARE):
    r = random.Random(seed + 1)
    by_name = {tool_name(t): t for t in tools}
    count = 0
    for item in items:
        if not item["tools"]:
            continue
        if r.random() < share:
            item["full"] = True
            continue
        needed = [c["name"] for c in item["target"]["tool_calls"]]
        item["tools"] = slim_tools(r, by_name, needed)
        item["messages"] = [dict(m, content=compact_system(m["content"], rules)) if m["role"] == "system" else m for m in item["messages"]]
        count += 1
    return count


def build_set(examples, tools=None, rules="", seed=1234, persona=None, synth=None, general_rows=None, smoke=False, full=None):
    r = random.Random(seed)
    tools = tools or minimal_tools()
    by_name = {tool_name(t): t for t in tools}
    names = list(by_name)
    stats = Counter()
    stats["input"] = len(examples)
    rules = rules or ""
    real = []
    for ex in examples:
        item = from_example(ex, r, by_name)
        if item is None:
            stats["dropped_shape"] += 1
        elif not usable_target(item):
            stats["dropped_short"] += 1
        else:
            real.append(item)
    keep, seen_t, seen_p = [], set(), set()
    for item in real:
        reason = leak_reason(item, rules, names)
        if reason:
            stats["dropped_leak"] += 1
            continue
        tk, pk = target_key(item["target"]), (prompt_key(item["messages"]), target_key(item["target"]))
        silent = not item["target"]["tool_calls"] and not item["target"]["content"]
        if (tk in seen_t and not silent) or pk in seen_p:
            stats["dropped_dupe"] += 1
            continue
        seen_t.add(tk)
        seen_p.add(pk)
        keep.append(item)
    r.shuffle(keep)
    tool_real = [i for i in keep if i["kind"] == "real_tool"]
    text_real = [i for i in keep if i["kind"] == "text"]
    synth_n = 8 if smoke else SYNTH_COUNT if synth is None else synth
    syn = make_synthetic(r, synth_n, tools, rules, persona or load_persona())
    clean_syn = []
    for item in syn:
        if leak_reason(item, rules, names):
            stats["dropped_leak"] += 1
        else:
            clean_syn.append(item)
    tool_total = len(tool_real) + len(clean_syn)
    text_n = min(len(text_real), int(tool_total * TEXT_SHARE / (1 - TEXT_SHARE - GENERAL_SHARE)))
    estimate = (tool_total + text_n) / (1 - GENERAL_SHARE)
    cap = max(3, int(USER_SHARE * estimate))
    per_user = Counter()
    capped = []
    for item in tool_real + text_real[:text_n]:
        if item["user"] and per_user[item["user"]] >= cap:
            stats["dropped_user_cap"] += 1
            continue
        per_user[item["user"]] += 1
        capped.append(item)
    general_n = int(round(len(capped) + len(clean_syn)) * GENERAL_SHARE / (1 - GENERAL_SHARE))
    general = make_general(r, 2 if smoke else general_n, general_rows if general_rows is not None else load_general())
    items = capped + clean_syn + general
    while True:
        silent = [i for i in items if not i["target"]["tool_calls"] and not i["target"]["content"]]
        texts = [i for i in items if i["kind"] == "text"]
        if len(silent) > SILENT_SHARE * len(items) and silent:
            items.remove(silent[-1])
            stats["dropped_silent_cap"] += 1
        elif len(texts) > TEXT_SHARE * len(items) and texts:
            items.remove(texts[-1])
            stats["dropped_text_cap"] += 1
        else:
            break
    r.shuffle(items)
    total = max(1, len(items))
    stats["slim"] = 0 if (full_prompts() if full is None else full) else slim(items, tools, rules, seed)
    for item in items:
        stats["kind_" + item["kind"]] += 1
    stats["total"] = len(items)
    stats["silent"] = sum(1 for i in items if not i["target"]["tool_calls"] and not i["target"]["content"])
    stats["text_share"] = round(stats["kind_text"] / total, 3)
    stats["general_share"] = round(stats["kind_general"] / total, 3)
    stats["silent_share"] = round(stats["silent"] / total, 3)
    stats["max_user_share"] = round(max(per_user.values(), default=0) / total, 3)
    stats["scenarios"] = len({i.get("scenario") for i in items if i.get("scenario")})
    return items, dict(stats)


def completion_text(target):
    out = target["content"]
    for n, call in enumerate(target["tool_calls"]):
        if n or out:
            out += "\n"
        out += '<tool_call>\n{"name": "%s", "arguments": %s}\n</tool_call>' % (call["name"], json.dumps(call["arguments"], ensure_ascii=False))
    return out + IM_END


def render(tok, item):
    kwargs = {"tokenize": False, "enable_thinking": False}
    if item["tools"]:
        kwargs["tools"] = item["tools"]
    prompt = tok.apply_chat_template(item["messages"], add_generation_prompt=True, **kwargs)
    return prompt, completion_text(item["target"])


def full_render(tok, item):
    msg = {"role": "assistant", "content": item["target"]["content"]}
    if item["target"]["tool_calls"]:
        msg["tool_calls"] = [{"type": "function", "function": c} for c in item["target"]["tool_calls"]]
    kwargs = {"tokenize": False, "enable_thinking": False}
    if item["tools"]:
        kwargs["tools"] = item["tools"]
    return tok.apply_chat_template(item["messages"] + [msg], **kwargs)


def encode(tok, items, max_length=6144, full_length=None):
    rows, dropped, mismatch, longest = [], 0, 0, 0
    for item in items:
        prompt, completion = render(tok, item)
        if len(rows) + dropped < 3:
            if full_render(tok, item).rstrip("\n") != prompt + completion:
                mismatch += 1
        p = tok(prompt, add_special_tokens=False)["input_ids"]
        c = tok(completion, add_special_tokens=False)["input_ids"]
        longest = max(longest, len(p) + len(c))
        if len(p) + len(c) > (full_length or max_length if item.get("full") else max_length):
            dropped += 1
            continue
        rows.append({"input_ids": p + c, "labels": [-100] * len(p) + c})
    return rows, {"too_long": dropped, "render_mismatch": mismatch, "longest": longest}


def make_batches(rows, budget=4096, max_rows=4, seed=1234):
    order = sorted(rows, key=lambda x: len(x["input_ids"]))
    batches, cur = [], []
    for row in order:
        if cur and (len(cur) >= max_rows or (len(cur) + 1) * len(row["input_ids"]) > budget):
            batches.append(cur)
            cur = []
        cur.append(row)
    if cur:
        batches.append(cur)
    random.Random(seed).shuffle(batches)
    return batches


def pick_budget(rows, minutes, tokens_per_s):
    if not minutes or not tokens_per_s:
        return rows
    room = minutes * 60 * tokens_per_s
    out, used = [], 0
    for row in rows:
        n = len(row["input_ids"])
        if used + n > room and out:
            continue
        out.append(row)
        used += n
    return out


try:
    from train_aware import register
except ImportError:
    register = None
if register is not None:
    register(globals())
