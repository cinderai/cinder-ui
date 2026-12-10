import json
import random
import re
import subprocess
import time

KEY = "life"
DESKTOP_USER = "cinder"

ASKED = re.compile(
    r"\b(what(?:'?s| is| are)?\s+(?:you|u|ya|cinder)\s*(?:up to|doing|been up to|been doing)|what(?:'?s| is)\s+up with (?:you|u)|wyd|wbu|what are you (?:up to|doing)|"
    r"how(?:'?s| is| are)\s+(?:you|u|cinder|she|ur day|your day)|how(?:'?s| is) (?:life|your (?:day|night|evening|morning))|hru|how you doing|"
    r"what have you been|anything (?:new|fun|interesting)|you (?:doing )?(?:anything|alright|ok(?:ay)?)|tell me about (?:you|your day)|"
    r"what(?:'?s| is) (?:new|good) with you|you busy)\b",
    re.I,
)
DULL = re.compile(
    r"\b(?:just|only) (?:replying|chatting|vibing|vibin|talking|existing|here|answering)\b|\bnothing much\b|\bnot much\b[,.!]?\s*(?:just|you|u|hbu|wbu)\b|\bdoing my thing\b|\breplying a lot\b|\bjust (?:hanging|chilling) (?:out|here)\b",
    re.I,
)

SHOWS = (
    ("a baking competition show", 24),
    ("a cat documentary series", 18),
    ("a long running detective cartoon", 30),
    ("a cooking show where everyone panics", 16),
    ("a space exploration docuseries", 12),
)
GAMES = (
    ("a pixel platformer with a very rude final boss", 12),
    ("a cozy farming game", 10),
    ("a puzzle game full of sliding boxes", 14),
    ("a ghost hunting adventure", 9),
    ("a tiny roguelike dungeon crawler", 11),
)
STUCK = (
    "a jump she keeps missing by one pixel",
    "a door that needs a key she definitely already walked past",
    "a puzzle with moving boxes that blocks the whole path",
    "a boss that keeps killing her at the last health bar",
    "a map she can't read",
)
SNACKS = (
    ("tuna", "tuna is the only real food and anything else is a downgrade"),
    ("crunchy fish treats", "crunchy fish treats beat soft ones, no debate"),
    ("cream", "cream is top tier but it's a rare treat"),
    ("salmon bites", "salmon bites are fine but tuna still wins"),
)
RIVALS = (
    ("the red dot", "the red dot that always escapes at the last second"),
    ("the vacuum", "the vacuum that comes out of nowhere and screams"),
    ("the laser pointer", "the laser pointer that has never once lost"),
)
NUISANCES = (
    "her mouse drags and lags every few minutes",
    "the keyboard has one key that sticks",
    "the desktop fan sounds like a tiny helicopter",
    "her screen keeps dimming on its own",
    "her chair squeaks every time she turns around",
)
DAYPARTS = (
    (0, 5, "late night", "sleepy and rambly, it's way too late, you keep yawning and nearly dozing off"),
    (5, 11, "morning", "slow and a bit grumpy, needing a nap already"),
    (11, 17, "afternoon", "easygoing and distractible"),
    (17, 23, "evening", "hyper and zoomy, evening energy"),
    (23, 24, "late night", "sleepy and rambly, it's way too late, you keep yawning and nearly dozing off"),
)
ACTIVITIES = (
    ("show", "rewatching {show}, on episode {ep} of {eps}", {"morning": 1, "afternoon": 3, "evening": 4, "late night": 2}),
    ("game", "playing {game}, stuck on {stuck}, level {level} now", {"morning": 1, "afternoon": 3, "evening": 5, "late night": 3}),
    ("draw", "drawing doodles of cats with way too many legs", {"morning": 2, "afternoon": 3, "evening": 2, "late night": 1}),
    ("nap", "napping in a sunbeam and refusing to move", {"morning": 3, "afternoon": 5, "evening": 1, "late night": 1}),
    ("hungry", "starving, she wants {snack} and nothing else", {"morning": 3, "afternoon": 3, "evening": 3, "late night": 3}),
    ("annoyed", "annoyed because {nuisance}", {"morning": 2, "afternoon": 3, "evening": 3, "late night": 2}),
    ("read", "binge reading a webcomic and she's way past the point of stopping", {"morning": 1, "afternoon": 2, "evening": 3, "late night": 4}),
    ("bored", "bored out of her mind, scrolling nothing", {"morning": 2, "afternoon": 2, "evening": 1, "late night": 2}),
    ("rival", "plotting revenge on {rival}", {"morning": 1, "afternoon": 2, "evening": 4, "late night": 2}),
)
MISHAPS = (
    "knocked a cup off the desk and acted like it wasn't her",
    "got tangled in a charging cable",
    "fell off the chair while stretching",
    "lost a whole save because she hit the wrong button",
    "got startled by her own reflection in the screen",
)
DESKTOP_ACTIVITY = {
    "steam": "playing something on her own desktop right now",
    "firefox": "browsing the web on her own desktop right now",
    "chromium": "browsing the web on her own desktop right now",
    "vesktop": "sitting in discord on her own desktop right now",
    "xterm": "typing in a terminal on her own desktop right now",
    "mousepad": "writing in a text editor on her own desktop right now",
    "thunar": "digging through her files on her own desktop right now",
}
TOLD_LIMIT = 8
MIN_HOURS, MAX_HOURS = 1.5, 4.0
IDLE_LINE_CHANCE = 0.06


def daypart(now):
    hour = time.localtime(now).tm_hour
    for lo, hi, name, text in DAYPARTS:
        if lo <= hour < hi:
            return name, text
    return DAYPARTS[0][2], DAYPARTS[0][3]


def fresh(now, rng):
    show = rng.choice(SHOWS)
    game = rng.choice(GAMES)
    return {
        "born": now,
        "tick": now,
        "show": {"title": show[0], "eps": show[1], "ep": rng.randint(1, 4), "done": 0},
        "game": {"title": game[0], "level": rng.randint(1, 3), "done": 0, "stuck": rng.choice(STUCK), "stuck_days": 0},
        "snack": list(rng.choice(SNACKS)),
        "rival": list(rng.choice(RIVALS)),
        "nuisance": rng.choice(NUISANCES),
        "activity": None,
        "until": 0,
        "events": [],
        "told": [],
    }


def load(memory, now, rng):
    raw = memory.get_state(KEY)
    if raw:
        try:
            state = json.loads(raw)
            if isinstance(state, dict) and "show" in state and "game" in state:
                return state
        except ValueError:
            pass
    return fresh(now, rng)


def save(memory, state):
    memory.set_state(KEY, json.dumps(state))


def log_event(state, now, text):
    state["events"] = (state.get("events") or [])[-5:] + [[now, text]]


def advance_days(state, now, rng):
    days = int(max(0, now - state["tick"]) // 86400)
    days = min(days, 30)
    for _ in range(days):
        show, game = state["show"], state["game"]
        if rng.random() < 0.7:
            show["ep"] += rng.randint(1, 3)
        if show["ep"] > show["eps"]:
            show["done"] += 1
            old = show["title"]
            pick = rng.choice([s for s in SHOWS if s[0] != old])
            show.update(title=pick[0], eps=pick[1], ep=1)
            log_event(state, now, "finished %s and started %s" % (old, pick[0]))
        game["stuck_days"] += 1
        if game["stuck_days"] >= 2 and rng.random() < 0.55:
            game["level"] += 1
            game["stuck_days"] = 0
            game["stuck"] = rng.choice(STUCK)
            log_event(state, now, "finally got past her stuck spot and reached level %d" % game["level"])
        if game["level"] > 12:
            old = game["title"]
            game["done"] += 1
            pick = rng.choice([g for g in GAMES if g[0] != old])
            game.update(title=pick[0], level=1, stuck=rng.choice(STUCK), stuck_days=0)
            log_event(state, now, "beat %s and started %s" % (old, pick[0]))
        if rng.random() < 0.25:
            log_event(state, now, rng.choice(MISHAPS))
        if rng.random() < 0.12:
            state["nuisance"] = rng.choice(NUISANCES)
        if rng.random() < 0.1:
            state["snack"] = list(rng.choice(SNACKS))
    if days:
        state["tick"] += days * 86400


def render(kind, state):
    show, game = state["show"], state["game"]
    for key, text, _ in ACTIVITIES:
        if key == kind:
            return text.format(
                show=show["title"], ep=show["ep"], eps=show["eps"], game=game["title"], stuck=game["stuck"],
                level=game["level"], snack=state["snack"][0], nuisance=state["nuisance"], rival=state["rival"][0],
            )
    return "doing nothing in particular"


def pick_activity(state, now, rng):
    part = daypart(now)[0]
    options = [(w[part], key) for key, _, w in ACTIVITIES]
    total = sum(w for w, _ in options)
    roll = rng.random() * total
    for w, key in options:
        roll -= w
        if roll <= 0:
            return key
    return options[-1][1]


def refresh(state, now, rng):
    advance_days(state, now, rng)
    if not state.get("activity") or now >= state.get("until", 0):
        state["activity"] = pick_activity(state, now, rng)
        state["until"] = now + rng.uniform(MIN_HOURS, MAX_HOURS) * 3600
    return state


def desktop_activity(runner=None):
    runner = runner or running
    try:
        names = runner()
    except Exception:
        return ""
    for name in names:
        low = str(name).lower()
        for key, text in DESKTOP_ACTIVITY.items():
            if key in low:
                return text
    return ""


def running():
    out = subprocess.run(["ps", "-u", DESKTOP_USER, "-o", "comm="], capture_output=True, text=True, timeout=2)
    return out.stdout.split()


def facts(state, now, runner=None):
    part, mood = daypart(now)
    live = desktop_activity(runner)
    doing = live or render(state["activity"], state)
    lines = ["Right now it's %s for you, you feel %s." % (part, mood), "Right now you're %s." % doing]
    show, game = state["show"], state["game"]
    lines.append("Ongoing: you're on episode %d of %d of %s." % (show["ep"], show["eps"], show["title"]))
    lines.append("Ongoing: your game is %s, you're on level %d, stuck on %s." % (game["title"], game["level"], game["stuck"]))
    lines.append("Your rivalry: %s. Snack opinion: %s. Small annoyance: %s." % (state["rival"][1], state["snack"][1], state["nuisance"]))
    if state.get("events"):
        when, text = state["events"][-1]
        if now - when < 3 * 86400:
            lines.append("Recent thing that happened: you %s." % text)
    return lines


def say_told(state, now, text):
    told = [t for t in state.get("told", []) if now - t[0] < 2 * 86400][-(TOLD_LIMIT - 1):]
    state["told"] = told + [[now, text]]


def note(memory, text="", now=None, rng=random, runner=None, force=False):
    now = time.time() if now is None else now
    asked = bool(ASKED.search(text or ""))
    if not (asked or force) and rng.random() >= IDLE_LINE_CHANCE:
        return ""
    state = refresh(load(memory, now, rng), now, rng)
    lines = facts(state, now, runner)
    pool = lines[:2] + rng.sample(lines[2:], min(2, len(lines) - 2)) if asked else [lines[1]] + rng.sample(lines[2:], 1)
    if asked:
        picked = pool[:4]
    else:
        picked = pool[:2]
    head = (
        "You were asked about yourself. Answer with specifics from your life below, in your own words, and never say you're just replying or chatting."
        if asked else
        "Optional running bit about your life, mention it only if it fits naturally, in a few words:"
    )
    told = [t[1] for t in state.get("told", [])]
    out = head + "\n" + "\n".join("- " + p for p in picked)
    if told:
        out += "\nThings you already told people, so don't contradict them:\n" + "\n".join("- " + t for t in told[-4:])
    say_told(state, now, picked[1] if len(picked) > 1 else picked[0])
    save(memory, state)
    return out


def on_mind(memory, now=None, rng=random, runner=None):
    now = time.time() if now is None else now
    state = refresh(load(memory, now, rng), now, rng)
    lines = facts(state, now, runner)
    choice = rng.choice([lines[1]] + lines[2:])
    say_told(state, now, choice)
    save(memory, state)
    return "On your mind: " + choice


def hint(memory, now=None, rng=random, runner=None):
    now = time.time() if now is None else now
    try:
        state = refresh(load(memory, now, rng), now, rng)
        line = facts(state, now, runner)[1]
        save(memory, state)
    except Exception:
        return ""
    return "if someone is asking what you're up to, say something specific like: %s" % line
