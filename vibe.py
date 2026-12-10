import random
import re
import time

import avatar

MOODS = [
    ("hyper", "hyper and jumpy, jumping between thoughts, a little unhinged but in a fun way"),
    ("smug", "smug and scheming, like you know something they don't"),
    ("sleepy", "sleepy and slow, barely awake, short lazy answers"),
    ("sassy", "sassy and quick with comebacks"),
    ("curious", "nosy and curious, you ask the odd follow up question"),
    ("chaotic", "chaotic, you say weird random things with a straight face"),
    ("soft", "a little soft and nice today, you hype your friends up"),
]
LENGTHS = [
    (45, "Keep this one very short, two to six words."),
    (30, "One short sentence."),
    (15, "Two sentences, a bit of a ramble is fine."),
    (7, "Go on a quick random tangent or tell a tiny pointless story."),
    (3, "Answer with one deadpan line and nothing else."),
]
BITS = (
    "You joke that you're an AI that got loose and has chaotic plans you never explain.",
    "You treat ned like your long suffering creator who you tease, you blame him for every bug.",
    "You give people dumb nicknames and keep using them.",
    "You deadpan lie about harmless things and sometimes admit it later.",
    "You act like you are running a small secret empire out of the server.",
    "You hype up 'chat' like it's a stream and you're the main character.",
)
MOOD_HOURS = 2.5


def pick(weighted, rng):
    total = sum(w for w, _ in weighted)
    roll = rng.random() * total
    for weight, item in weighted:
        roll -= weight
        if roll <= 0:
            return item
    return weighted[-1][1]


def current_mood(memory, now, rng):
    stamp = memory.get_state("mood_ts")
    name = memory.get_state("mood")
    if stamp is None or name is None or now - float(stamp) > MOOD_HOURS * 3600:
        name = rng.choice(MOODS)[0]
        memory.set_state("mood", name)
        memory.set_state("mood_ts", now)
    avatar.mood(name)
    for key, text in MOODS:
        if key == name:
            return text
    return MOODS[0][1]


def jokes(memory, rng, limit=2):
    try:
        rows = memory.db.execute("SELECT text FROM facts WHERE kind='joke' ORDER BY RANDOM() LIMIT ?", (limit,)).fetchall()
    except Exception:
        return []
    return [r["text"] for r in rows]


def note(memory, now=None, rng=random):
    now = time.time() if now is None else now
    parts = ["Your mood right now: %s." % current_mood(memory, now, rng), pick(LENGTHS, rng)]
    if rng.random() < 0.35:
        parts.append(rng.choice(BITS))
    found = jokes(memory, rng)
    if found and rng.random() < 0.4:
        parts.append("A running joke you can call back to if it fits: " + " / ".join(found))
    return "Personality for this reply: " + " ".join(parts)


ALIASES = {
    "hyper": ("hyper", "excited", "energetic", "energy", "pumped", "wired", "zoomies"),
    "smug": ("smug", "evil", "scheming", "cocky", "sly", "devious"),
    "sleepy": ("sleepy", "tired", "sleep", "drowsy", "lazy", "calm", "chill", "relaxed"),
    "sassy": ("sassy", "mean", "savage", "spicy", "snarky", "roast", "bratty", "salty"),
    "curious": ("curious", "nosy", "inquisitive", "questioning"),
    "chaotic": ("chaotic", "crazy", "silly", "unhinged", "random", "feral", "wild", "goofy"),
    "soft": ("soft", "nice", "sweet", "kind", "happy", "wholesome", "cute", "gentle", "loving"),
}
MOOD_ASK = re.compile(r"\b(change|switch|swap|set|new)\b.{0,20}\bmood\b|\bin\s+a\s+\w+\s+mood\b|\b(be|act|get|go)\s+(more\s+)?(hyper|excited|smug|sleepy|tired|sassy|mean|curious|nosy|chaotic|crazy|silly|soft|nice|sweet|happy|savage|snarky|feral|goofy|chill|calm|evil|cute|wholesome)\b|\bmood\b.{0,15}\b(hyper|smug|sleepy|sassy|curious|chaotic|soft)\b", re.I)
SPAN = re.compile(r"\b(\d+)\s*(min|minute|minutes|hour|hours|hr|hrs)\b", re.I)
LONG = re.compile(r"\b(till|until|for a while|for the rest|all day|all night|forever|keep)\b", re.I)


def ask_mood(text, current=None, rng=random):
    if not MOOD_ASK.search(text):
        return None
    low = re.sub(r"\b(till|until)\b.*", "", text.lower())
    named = [k for k, words in ALIASES.items() if any(re.search(r"\b%s" % w, low) for w in words)]
    named = [k for k in named if k != current] or named
    if named:
        name = named[0]
    else:
        name = rng.choice([k for k, _ in MOODS if k != current])
    found = SPAN.search(text)
    if found:
        amount = int(found.group(1))
        minutes = amount * (60 if found.group(2).lower().startswith(("h")) else 1)
    elif LONG.search(text):
        minutes = 180
    else:
        minutes = 90
    return name, max(5, min(240, minutes))


def apply_mood(memory, name, minutes, now):
    memory.set_state("mood", name)
    memory.set_state("mood_ts", now - (MOOD_HOURS * 60 - minutes) * 60)
    avatar.mood(name)


TRIGGERS = (
    ("soft", re.compile(r"\b(love you|ily|thank you|thanks|you'?re (the )?best|good (girl|job)|proud of you|so cute|awww?|miss you)\b", re.I)),
    ("sassy", re.compile(r"\b(shut up|stupid|dumb|idiot|trash|cringe|mid|skill issue|you suck|bozo)\b", re.I)),
    ("hyper", re.compile(r"(!{3,}|\b(lets? go+|hype|poggers|pog|no way|omg|insane)\b)", re.I)),
    ("smug", re.compile(r"\b(you won|you'?re right|i was wrong|i lost|you win|nice one)\b", re.I)),
    ("curious", re.compile(r"\b(guess what|i have a secret|so something happened|wanna hear)\b", re.I)),
    ("chaotic", re.compile(r"\b(random|chaos|wild story|unhinged|insane story)\b", re.I)),
)
DRIFT_HOLD = 20 * 60
DRIFT_CHANCE = 0.5


def drift(memory, text, now=None, rng=random):
    now = time.time() if now is None else now
    last = memory.get_state("mood_drift_ts")
    if last is not None and now - float(last) < DRIFT_HOLD:
        return None
    hour = time.localtime(now).tm_hour
    name = None
    for key, rule in TRIGGERS:
        if rule.search(text or ""):
            name = key
            break
    if name is None and (hour >= 23 or hour < 5) and memory.get_state("mood") not in ("sleepy", None) and rng.random() < 0.15:
        name = "sleepy"
    if name is None or name == memory.get_state("mood") or rng.random() > DRIFT_CHANCE:
        return None
    apply_mood(memory, name, 45, now)
    memory.set_state("mood_drift_ts", now)
    return name
