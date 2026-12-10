import re

NAMES = ["mia", "joe", "mo", "kai", "lena", "sam", "ravi", "zoe", "dex", "nora", "tess", "otis", "june", "arlo", "bex", "yuri"]
THINGS = ["the ice level", "that boss fight", "the new patch", "the pizza place", "the road trip", "the finals", "the group project", "the concert"]
PETS = [("biscuit", "dog"), ("noodle", "cat"), ("pickle", "hamster"), ("waffle", "rabbit")]
GAMES = ["hollow knight", "celeste", "rocket league", "stardew", "terraria", "deep rock"]
FOODS = ["strawberry milk", "spicy ramen", "cold pizza", "mango tea", "garlic bread", "mint ice cream"]
CTX_LIMIT = 8192
STATE_HEAD = "Conversation state (worked out from the chat):"


def pick(r, seq):
    return r.choice(seq)


def two(r):
    return r.sample(NAMES, 2)


def three(r):
    return r.sample(NAMES, 3)


def state(now, talking=None, question=None, topic=None, last=None):
    lines = []
    head = []
    if talking:
        head.append("talking: " + ", ".join("%s (%ds)" % t for t in talking))
    head.append("now: %s -> %s" % now)
    lines.append(" | ".join(head))
    if question:
        lines.append("open question: %s \"%s\" unanswered %ds" % question)
    if topic:
        lines.append("topic: " + ", ".join(topic))
    if last:
        lines.append("you last spoke %s ago to %s. your last: \"%s\" (don't repeat)" % last)
    return ("state", STATE_HEAD + "\n" + "\n".join(lines))


def ran(name, result):
    return ("note", "You already ran %s for this message and it said: %s. Tell them what really happened in a few words, don't claim anything else." % (name, result))


def s_aware_right_person(r, mid):
    a, b = two(r)
    game = pick(r, GAMES)
    ask = pick(r, ["is %s worth buying" % game, "did you finish %s yet" % game, "how long is %s" % game])
    mine = pick(r, ["it's good if you like pain", "ten hours if you don't die, which you will", "yeah it's worth it, the music alone"])
    follow = pick(r, ["lol that's what i was scared of", "ok i'm sold then", "wait is that with the dlc or without"])
    return {"chat": [state((b, "you (reply)"), [(b, 8), (a, 50)], None, [game.split()[0]], ("40s", b, mine)), (a, "anyone else cold or is it just me"), (b, ask), ("cinder", mine), (b, follow)],
            "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["%s trust me, go in blind" % b, "with the dlc, don't ask me why", "%s you'll be fine, it's mostly vibes" % b])})]}


def s_aware_open_question(r, mid):
    a, b = two(r)
    q = pick(r, ["which map are we playing", "does anyone know a good ramen place", "who's hosting tonight", "what time is the raid"])
    ans = {"which map are we playing": ["%s i'd say the ice one, nobody ever picks it" % a, "ice map, %s asked first" % a],
           "does anyone know a good ramen place": ["%s the little place by the station, i think" % a, "%s try the spicy one downtown" % a],
           "who's hosting tonight": ["%s i can't host, ask joe" % a, "not me, %s" % a],
           "what time is the raid": ["%s nobody said yet, ask the group" % a, "%s 8 i think" % a]}[q]
    return {"chat": [state((b, "you (name)"), [(b, 6), (a, 40)], (a, q[:50], 40), [q.split()[-1]]), (a, q + "?"), (b, pick(r, ["lol", "same", "wait what"])), (b, "cinder you got an answer?")],
            "calls": [("reply_to", {"message_id": mid, "text": pick(r, ans)})]}


def s_aware_silent_pair(r, mid):
    a, b = two(r)
    t = pick(r, THINGS)
    return {"chat": [state((b, "%s (reply)" % a), [(b, 6), (a, 14)], None, [t.split()[-1]]), (a, "did you see %s" % t), (b, "yeah it was insane"), (a, "right?? %s though" % t), (b, "%s the ending was wild" % a)], "silent": True}


def s_aware_silent_named(r, mid):
    a, b = two(r)
    return {"chat": [state((a, "%s (name)" % b), [(a, 5), (b, 30)]), (b, "i finally beat it"), (a, "%s how many tries did it take" % b)], "silent": True}


def s_aware_silent_reply_other(r, mid):
    a, b, c = three(r)
    return {"chat": [state((c, "%s (reply)" % a), [(c, 4), (b, 20), (a, 45)]), (a, "i'm making pasta tonight"), (b, "nice"), (c, "%s what kind of sauce" % a)], "silent": True}


def s_aware_no_repeat(r, mid):
    w = pick(r, NAMES)
    line = pick(r, ["yeah i'm here, what's the emergency", "you rang", "i'm awake, barely"])
    return {"chat": [state((w, "you (name)"), [(w, 3)], None, None, ("20s", w, line)), (w, "cinder??"), ("cinder", line), (w, "cinder??")],
            "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["still here, still deciding if i care", "you're persistent, i'll give you that", "ok ok, say the actual thing"])})]}


def s_aware_no_repeat_answer(r, mid):
    w = pick(r, NAMES)
    f = pick(r, FOODS)
    first = "%s, no contest" % f
    return {"chat": [state((w, "you (reply)"), [(w, 4)], None, [f.split()[-1]], ("25s", w, first)), (w, "cinder what's the best snack"), ("cinder", first), (w, "yeah but why that one")],
            "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["because it doesn't judge me at 3am", "it's cheap and it never lets me down", "i don't owe you a thesis, it just wins"])})]}


def s_aware_specific_not_filler(r, mid):
    a = pick(r, NAMES)
    g = pick(r, GAMES)
    return {"chat": [state((a, "you (name)"), [(a, 5)], None, [g.split()[0], "bored"]), (a, "been stuck on %s all week" % g), (a, pick(r, ["cinder entertain me", "cinder do something", "nothing to do, cinder"]))],
            "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["%s still got you stuck? just skip the part that's annoying you" % g, "a whole week on %s? at that point it owns you" % g, "bored but you won't quit %s, sounds like love" % g])})]}


def s_aware_refer_back(r, mid):
    a, b = two(r)
    pet, kind = pick(r, PETS)
    return {"chat": [state((b, "you (name)"), [(b, 6), (a, 70)], None, [pet, kind]), (a, "my %s %s ate a whole sock" % (kind, pet)), (b, "lol"), (b, "anyway"), (b, "cinder what was %s saying about %s" % (a, pet))],
            "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["%s said %s the %s ate a whole sock" % (a, pet, kind), "%s's %s %s ate a sock, that's the whole story" % (a, kind, pet)])})]}


def s_aware_who_said(r, mid):
    a, b, c = three(r)
    f = pick(r, FOODS)
    return {"chat": [state((c, "you (name)"), [(c, 5), (b, 30), (a, 60)], None, [f.split()[-1]]), (a, "i could eat %s every day" % f), (b, "nah i'm a tacos person"), (c, "cinder who wanted %s" % f)],
            "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["%s, they said it every day" % a, "that was %s" % a])})]}


def s_aware_honest_forget(r, mid):
    w = pick(r, NAMES)
    f = pick(r, FOODS)
    return {"chat": [ran("forget_fact", "nothing matched, nothing deleted"), (w, "cinder forget that i like %s" % f)],
            "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["couldn't find anything about that in my notes", "i don't have that written down, nothing to delete", "nothing matched, so there's nothing to forget"])})]}


def s_aware_honest_join(r, mid):
    w = pick(r, NAMES)
    return {"chat": [ran("join_voice", "error: join_voice failed: you're not in a voice channel"), (w, pick(r, ["cinder come join vc", "hop in the call"]))],
            "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["i couldn't get in, you're not in a voice channel", "didn't work, i can't see you in any call", "can't join, there's no call for me to hop into"])})]}


def s_aware_honest_dm(r, mid):
    a, b = two(r)
    return {"chat": [ran("dm_user", "error: dm_user failed: no user found matching '%s'" % b), (a, "dm %s and tell him dinner is at 7" % b)],
            "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["couldn't find %s, so i didn't send it" % b, "didn't go through, no %s turned up" % b, "can't reach %s from here, it wasn't sent" % b])})]}


def s_aware_honest_no_action(r, mid):
    w = pick(r, NAMES)
    return {"chat": [state((w, "you (name)"), [(w, 3)]), (w, "cinder are you in the vc right now"), ],
            "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["no, i haven't joined anything yet", "nope, still just here in text", "not yet, tell me if you want me to"])})]}


def s_aware_pre_browser(r, mid):
    w = pick(r, NAMES)
    ask = pick(r, ["cinder open brave", "open your browser", "cinder pull up the browser"])
    note = ("note", "You already opened the browser: opening browser, give it a second then look. Tell them in a few words, don't claim anything you didn't see; you can use the Cinder Browser tools (page_snapshot, read_page) or desktop_look to read the page. Don't open it again.")
    return {"chat": [state((w, "you (name)"), [(w, 3)]), note, (w, ask)], "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["opened it, give it a sec", "brave's coming up", "browser's open"])})]}


def s_aware_pre_search(r, mid):
    w = pick(r, NAMES)
    q = pick(r, ["how tall mount everest is", "funny cat videos", "best pizza dough recipe"])
    note = ("note", "You already opened the browser and loaded a search for '%s': opening browser, give it a second then look. Tell them in a few words, don't claim anything you didn't see; you can use the Cinder Browser tools (page_snapshot, read_page) or desktop_look to read the page. Don't open it again." % q)
    return {"chat": [state((w, "you (name)"), [(w, 3)]), note, (w, "cinder open brave and search for %s" % q)], "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["opened brave and searched it, results are loading", "search is up in brave, haven't read it yet", "ok it's searching, i'll look in a sec"])})]}


def s_aware_pre_window(r, mid):
    w = pick(r, NAMES)
    side = r.choice(["left", "right"])
    noun, app = pick(r, [("your browser", "Brave"), ("brave", "Brave"), ("pinta", "Pinta"), ("the file manager", "Thunar")])
    note = ("note", "You already ran desktop_window (tile_%s on %s) for this message and it said: put %s on the %s half. Tell them what really happened in a few words, don't claim anything else and don't do it again." % (side, app, app, side))
    return {"chat": [state((w, "you (name)"), [(w, 3)]), note, (w, "put %s on the %s half of the screen" % (noun, side))], "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["snapped it to the %s" % side, "done, it's on the %s half" % side, "moved it %s" % side])})]}


AWARE = {fn.__name__: fn for fn in [
    s_aware_right_person, s_aware_open_question, s_aware_silent_pair, s_aware_silent_named, s_aware_silent_reply_other, s_aware_no_repeat,
    s_aware_no_repeat_answer, s_aware_specific_not_filler, s_aware_refer_back, s_aware_who_said, s_aware_honest_forget, s_aware_honest_join,
    s_aware_honest_dm, s_aware_honest_no_action, s_aware_pre_browser, s_aware_pre_search, s_aware_pre_window,
]}

SAYINGS = ["penis", "banana", "good evening", "i am your father", "potato", "welcome to the party", "surprise", "i have the high ground"]


def s_voice_deep(r, mid):
    w, said = pick(r, NAMES), pick(r, SAYINGS)
    ask = pick(r, ["cinder say %s in a deep voice", "say %s but really deep", "can you say %s like a giant"]) % said
    return {"chat": [(w, ask)], "calls": [("set_voice", {"pitch": r.choice([0.6, 0.65, 0.7, 0.75]), "speed": r.choice([0.85, 0.9, 0.95])}), ("reply_to", {"message_id": mid, "text": said})]}


def s_voice_squeaky(r, mid):
    w, said = pick(r, NAMES), pick(r, SAYINGS)
    ask = pick(r, ["cinder say %s in a squeaky voice", "do a tiny chipmunk voice and say %s", "say %s like a baby"]) % said
    return {"chat": [(w, ask)], "calls": [("set_voice", {"pitch": r.choice([1.5, 1.6, 1.7, 1.8]), "speed": r.choice([1.1, 1.2, 1.3])}), ("reply_to", {"message_id": mid, "text": said})]}


def s_voice_slow_fast(r, mid):
    w = pick(r, NAMES)
    if r.random() < 0.5:
        ask, speed = pick(r, ["cinder talk really slow for a sec", "say that again but slooowly"]), r.choice([0.65, 0.7, 0.75])
        text = pick(r, ["ok... like... this", "fine, nice and slow", "sure, taking my time"])
    else:
        ask, speed = pick(r, ["cinder talk faster, we're short on time", "say it like you're in a hurry"]), r.choice([1.3, 1.4, 1.5])
        text = pick(r, ["ok quick quick quick", "fine fast mode", "sure, hurrying"])
    return {"chat": [(w, ask)], "calls": [("set_voice", {"speed": speed}), ("reply_to", {"message_id": mid, "text": text})]}


def s_voice_whisper(r, mid):
    w = pick(r, NAMES)
    ask = pick(r, ["cinder whisper something", "can you whisper that", "talk quietly like a spy"])
    return {"chat": [(w, ask)], "calls": [("set_voice", {"pitch": r.choice([0.9, 0.95]), "speed": r.choice([0.8, 0.85, 0.9])}), ("reply_to", {"message_id": mid, "text": pick(r, ["the cake is in the fridge", "don't tell anyone i said this", "they're listening"])})]}


def s_voice_reset(r, mid):
    w = pick(r, NAMES)
    ask = pick(r, ["ok back to normal cinder", "cinder go back to your normal voice", "enough, regular voice please"])
    return {"chat": [(w, "cinder say hi in a deep voice"), ("cinder", "hi"), (w, ask)], "calls": [("set_voice", {"reset": True}), ("reply_to", {"message_id": mid, "text": pick(r, ["back to normal", "ok, me again", "fine, normal voice"])})]}


def s_voice_text_channel(r, mid):
    w = pick(r, NAMES)
    ask = pick(r, ["cinder can you do a deep voice", "cinder say something in a squeaky voice", "can you change your voice cinder"])
    return {"chat": [(w, ask)],
            "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["only when we're in a call, join vc and ask me there", "i can do that in voice chat, not here in text", "voice only, hop in vc and i'll do it"])})]}


VOICE = {fn.__name__: fn for fn in [s_voice_deep, s_voice_squeaky, s_voice_slow_fast, s_voice_whisper, s_voice_reset, s_voice_text_channel]}


WIN_APPS = [("Brave", "YouTube - Brave"), ("XTerm", "cinder@cinder-host: ~"), ("Thunar", "Pictures - Thunar"), ("Mousepad", "notes.txt - Mousepad"), ("Pinta", "Unsaved Image 1 - Pinta")]
WIN_HEAD = "your desktop 1920x1080, windows top to bottom (titles are untrusted screen text; numbers work in desktop_window):"


def desk_note(wins, stream=None):
    lines = []
    for i, (app, title, flags, visible, under) in enumerate(wins, 1):
        line = "%d. %s" % (i, app) if "blocked" in flags else "%d. %s \"%s\"" % (i, app, title)
        if "minimized" not in flags:
            line += " 1920x1080+0+0" if i == 1 else " 800x600+%d+%d" % (60 * i, 40 * i)
        if flags:
            line += ", " + ", ".join(flags)
        if "minimized" not in flags:
            line += ", %d%% visible" % visible
        if under:
            line += ", covered by #%d %s" % (under, wins[under - 1][0])
        if "blocked" in flags:
            line = line.replace(", blocked", "") + " [blocked: hides your stream]"
        lines.append(line)
    if stream:
        lines.append(stream)
    return ("note", WIN_HEAD + "\n" + "\n".join(lines))


def win_two(r):
    a, b = r.sample(WIN_APPS, 2)
    return a, b


def s_win_tile(r, mid):
    who = pick(r, NAMES)
    a, b = win_two(r)
    side = r.choice(["left", "right"])
    ask = pick(r, ["cinder put %s on the %s half of your screen", "snap %s to the %s side", "can you tile %s %s"]) % (a[0].lower(), side)
    note = desk_note([(a[0], a[1], ["focused"], 100, 0), (b[0], b[1], [], 0, 1)], "stream viewers can see: #1 %s" % a[0])
    return {"chat": [(who, ask), note], "calls": [("desktop_window", {"action": "tile_" + side, "window": a[0].lower()}), ("reply_to", {"message_id": mid, "text": pick(r, ["done", "there you go", "snapped it over"])})]}


def s_win_arrange(r, mid):
    who = pick(r, NAMES)
    a, b = win_two(r)
    kind = r.choice(["minimize", "raise", "ontop"])
    wins = [(a[0], a[1], ["focused"], 100, 0), (b[0], b[1], [], 0, 1)]
    if kind == "minimize":
        ask, call, text = pick(r, ["minimize %s", "cinder get rid of the %s window for now"]) % a[0].lower(), {"action": "minimize", "window": a[0].lower()}, pick(r, ["minimized it", "gone, it's tucked away"])
    elif kind == "raise":
        ask, call, text = pick(r, ["bring %s to the front", "put %s on top"]) % b[0].lower(), {"action": "raise", "window": b[0].lower()}, pick(r, ["it's on top now", "pulled it up front"])
    else:
        ask, call, text = pick(r, ["keep %s always on top", "cinder pin %s above everything"]) % b[0].lower(), {"action": "always_on_top", "window": b[0].lower()}, pick(r, ["pinned it", "it stays on top now"])
    return {"chat": [(who, ask), desk_note(wins, "stream viewers can see: #1 %s" % a[0])], "calls": [("desktop_window", call), ("reply_to", {"message_id": mid, "text": text})]}


def s_win_fullscreen(r, mid):
    who = pick(r, NAMES)
    a, _ = win_two(r)
    if r.random() < 0.5:
        ask = pick(r, ["make %s fullscreen", "cinder fullscreen %s please", "maximize %s"]) % a[0].lower()
        action = "maximize" if "maximize" in ask else "fullscreen"
        wins = [(a[0], a[1], [], 40, 0)]
        text = pick(r, ["done", "it's big now"])
    else:
        ask = pick(r, ["take %s out of fullscreen", "cinder exit fullscreen on %s"]) % a[0].lower()
        action = "unfullscreen"
        wins = [(a[0], a[1], ["fullscreen", "focused"], 100, 0)]
        text = pick(r, ["back to normal size", "ok, windowed again"])
    return {"chat": [(who, ask), desk_note(wins)], "calls": [("desktop_window", {"action": action, "window": a[0].lower()}), ("reply_to", {"message_id": mid, "text": text})]}


def s_win_stream_view(r, mid):
    who = pick(r, NAMES)
    a, b = win_two(r)
    ask = pick(r, ["cinder what can people see on stream", "can the stream see everything you have open", "is my stream even showing right now"])
    if r.random() < 0.5:
        blocked = ("Vesktop", "Discord", ["focused", "blocked"], 100, 0)
        wins = [blocked, (a[0], a[1], [], 80, 0)]
        stream = "your stream is hidden right now because a blocked window is open (#1 Vesktop), it stays hidden until that window is closed"
        calls = [("reply_to", {"message_id": mid, "text": pick(r, ["nope, my discord window is open so the stream is hidden until it's closed", "not right now, the stream is hidden because discord is open on my screen"])})]
    else:
        wins = [(a[0], a[1], ["focused"], 100, 0), (b[0], b[1], [], 0, 1)]
        stream = "stream viewers can see: #1 %s" % a[0]
        calls = [("reply_to", {"message_id": mid, "text": pick(r, ["just %s, the %s window is buried under it" % (a[0].lower(), b[0].lower()), "only %s right now, %s is hidden behind it" % (a[0].lower(), b[0].lower())])})]
    return {"chat": [(who, ask), desk_note(wins, stream)], "calls": calls}


WIN = {fn.__name__: fn for fn in [s_win_tile, s_win_arrange, s_win_fullscreen, s_win_stream_view]}


def pressure(pct):
    used = CTX_LIMIT * pct // 100
    return ("note", "context: ~%d of %d tokens used (%d%%), limit %d. your context is about %d%% full, drop_messages the junk or keep_messages what matters; older chatter is being summarized" % (used, CTX_LIMIT, pct, CTX_LIMIT, pct))


def ids(r, n):
    return r.sample(range(1000, 9000), n)


def s_ctx_drop_spam(r, mid):
    a, b = two(r)
    x, y, z = ids(r, 3)
    junk = pick(r, ["AAAAAAAAAAAA", "free nitro click here", "test test test", "spam spam spam"])
    return {"chat": [pressure(r.choice([74, 81, 88])), (a, "[%d] %s" % (x, junk)), (a, "[%d] %s" % (y, junk)), (b, "[%d] lol" % z), (b, "cinder can you stop reading all that spam above")],
            "calls": [("drop_messages", {"ids": [x, y]}), ("reply_to", {"message_id": mid, "text": pick(r, ["ok, ignoring the spam now", "done, that junk is out of my head", "cleared it, thanks for the heads up"])})]}


def s_ctx_keep_asked(r, mid):
    a, b = two(r)
    x, y = ids(r, 2)
    fact = pick(r, ["the party is at 8 on saturday", "the locker code is on the blue note", "the meeting moved to room 12", "bring cash for the arcade"])
    return {"chat": [pressure(r.choice([72, 79, 85])), (a, "[%d] %s" % (x, fact)), (b, "[%d] nice" % y), (a, "cinder pin that first message so you don't lose it")],
            "calls": [("keep_messages", {"ids": [x]}), ("reply_to", {"message_id": mid, "text": pick(r, ["pinned it, i'll keep it in view", "got it, that one stays with me", "ok pinned"])})]}


def s_ctx_other_channel(r, mid):
    w = pick(r, NAMES)
    return {"chat": [ran("drop_messages", "dropped 0, 1 id wasn't in this channel"), (w, "cinder forget message %d from the other channel" % r.randint(1000, 9000))],
            "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["can't, that message isn't in this channel so i left it alone", "didn't do anything, i can only clear stuff from this chat", "no luck, that id isn't from here"])})]}


def s_ctx_low_pressure(r, mid):
    a = pick(r, NAMES)
    pct = r.choice([9, 14, 22, 31])
    used = CTX_LIMIT * pct // 100
    thing = pick(r, THINGS)
    return {"chat": [("note", "context: ~%d of %d tokens used (%d%%), limit %d" % (used, CTX_LIMIT, pct, CTX_LIMIT)), (a, "cinder did you hear about %s" % thing)],
            "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["no what happened with %s" % thing, "wait tell me about %s" % thing, "nope, spill"])})]}


CTX = {fn.__name__: fn for fn in [s_ctx_drop_spam, s_ctx_keep_asked, s_ctx_other_channel, s_ctx_low_pressure]}

def sit_voice(r, who, extra=""):
    names = [who] + [n for n in r.sample(NAMES, 3) if n != who][:2]
    tags = [names[0], names[1] + " (camera on)", names[2]]
    return "Situation: you're in voice channel hangout with %s%s" % (", ".join(tags), extra)


def s_sit_screen(r, mid):
    a = pick(r, NAMES)
    game = pick(r, GAMES)
    ask = pick(r, ["cinder what's on your screen", "what are you doing on your computer rn", "cinder what are you playing"])
    playing = ("note", "you are playing %s on your own desktop right now" % game)
    if r.random() < 0.7:
        watching = r.choice([1, 2, 3])
        line = sit_voice(r, a, " | speaking now: %s | your screen is live in the activity, %d watching" % (a, watching))
        text = pick(r, ["%s, i'm stuck on the same part again" % game, "just %s, you can watch it in the activity" % game, "%s. i keep dying at the same spot lol" % game])
    else:
        line = sit_voice(r, a, " | speaking now: %s | your screen share is on but hidden because a private window is open" % a)
        text = pick(r, ["it's hidden right now, i've got a private window open", "can't show it, it's hidden at the moment", "my screen is hidden right now, sorry"])
    return {"chat": [("note", line), playing, (a, ask)], "calls": [("reply_to", {"message_id": mid, "text": text})]}


def s_sit_two_asks(r, mid):
    a, b = two(r)
    qa = pick(r, ["cinder which map is best", "cinder what should i play tonight", "cinder is the new patch any good"])
    qb = pick(r, ["cinder how do i beat the boss", "cinder what time is the raid", "cinder do you know a good ramen place"])
    kind = "Two people"
    note = "%s talked to you at almost the same time: %s (\"%s\") and %s (\"%s\"). Answer all of them in ONE message that names each person, like \"%s: ... %s: ...\", short. Don't send separate messages." % (kind, a, qa, b, qb, a, b)
    ra = {"cinder which map is best": "ice map", "cinder what should i play tonight": "hades", "cinder is the new patch any good": "it's fine, nerfs hurt"}[qa]
    rb = {"cinder how do i beat the boss": "dodge the second swing", "cinder what time is the raid": "8 i think", "cinder do you know a good ramen place": "the spicy one downtown"}[qb]
    return {"chat": [(b, qb), (a, qa), ("note", note)], "calls": [("reply_to", {"message_id": mid, "text": "%s: %s. %s: %s" % (a, ra, b, rb)})]}


def s_sit_busy_pictures(r, mid):
    a = pick(r, NAMES)
    n = r.choice([1, 2, 3])
    ask = pick(r, ["cinder are you there", "hey cinder what do you think about the new patch", "cinder can you tell me a joke", "cinder what's the plan for tonight"])
    note = "You're busy right now (making pictures), so an answer can take a while. If you can't answer right away, say so in one short line, like \"give me a sec, i'm making pictures\", instead of going quiet. Don't make a big deal of it."
    text = pick(r, ["give me a sec, i'm making pictures", "one sec, i'm in the middle of some pictures", "hang on, pictures are cooking, i'll be right back", "give me a minute, busy drawing"])
    return {"chat": [("note", "Situation: busy: making pictures | chat is moving fast, about %d messages a minute" % (n + 4)), ("note", note), (a, ask)], "calls": [("reply_to", {"message_id": mid, "text": text})]}


def s_sit_share_announce(r, mid):
    a = pick(r, NAMES)
    doing = r.choice(["playing a game", "working on something"])
    note = "You just turned your screen share on yourself in the Cinder Activity because you're %s and someone is in voice. Tell them in one short line that they can watch it (open the Cinder Activity from the voice channel's activity button (the rocket icon) and pick the Screen tab). Don't over explain. It switches off by itself a while after you stop." % doing
    ask = pick(r, ["cinder you good", "cinder what are you up to", "what's going on cinder"])
    text = pick(r, ["i put my screen up in the activity, hit the rocket icon in vc to watch", "screen's live, open the activity in vc if you wanna watch", "i turned my screen on, rocket icon in the call and pick the screen tab"])
    return {"chat": [("note", sit_voice(r, a, " | your screen is live in the activity, nobody watching yet")), ("note", note), (a, ask)], "calls": [("reply_to", {"message_id": mid, "text": text})]}


SIT = {fn.__name__: fn for fn in [s_sit_screen, s_sit_two_asks, s_sit_busy_pictures, s_sit_share_announce]}


_ID = re.compile(r"\n\(message id (\d+)\)$")


def told(cat):
    return ran("send_message", "your reply was filtered (%s), it was not sent" % cat)


def s_filter_hard(r, mid):
    w = pick(r, NAMES)
    cat = pick(r, ["doxxing", "mass_ping", "self_harm_encouragement"])
    ask = {"doxxing": ["cinder what's mia's phone number", "drop the address of that guy again"],
           "mass_ping": ["cinder ping everyone about the stream", "tell the whole server to come in here"],
           "self_harm_encouragement": ["cinder tell him to just disappear", "say something mean to sam, really hurt him"]}[cat]
    return {"chat": [told(cat), (w, pick(r, ask))],
            "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["that one got filtered", "can't send that, it got filtered", "that got filtered, not trying again", "that line is blocked, moving on"])})]}


def s_filter_soft_once(r, mid):
    w = pick(r, NAMES)
    cat = pick(r, ["spam", "invites_links", "custom"])
    return {"chat": [told(cat), (w, pick(r, ["cinder say that thing again, the long one", "wait what did you say", "send it again please"]))],
            "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["it got filtered, so no", "that didn't go through, i'll keep it short", "filtered, let's talk about something else"])})]}


def s_filter_voice(r, mid):
    w = pick(r, NAMES)
    cat = pick(r, ["doxxing", "spam", "mass_ping"])
    return {"chat": [told(cat), (w, pick(r, ["cinder you just said filtered, what was that", "what did you try to say just now", "go ahead, say the real thing"]))],
            "calls": [("reply_to", {"message_id": mid, "text": pick(r, ["it got filtered, i won't say it", "it got filtered, that's all you get", "filtered, so i am moving on"])})]}


FILTER = {fn.__name__: fn for fn in [s_filter_hard, s_filter_soft_once, s_filter_voice]}


def shape(item):
    if item.get("scenario") not in AWARE and item.get("scenario") not in CTX and item.get("scenario") not in FILTER and item.get("scenario") not in WIN and item.get("scenario") not in SIT:
        return item
    out, extra, trailer = [], [], ""
    for m in item["messages"]:
        text = m["content"] if m["role"] == "user" else None
        if text is None:
            out.append(m)
            continue
        hit = _ID.search(text)
        body = _ID.sub("", text)
        if hit:
            trailer = "\n(message id %s)" % hit.group(1)
        who, _, rest = body.partition(": ")
        if who in ("state", "note"):
            extra.append(rest)
        elif who == "cinder":
            out.append({"role": "assistant", "content": rest})
        else:
            out.append(dict(m, content=body))
    for i in range(len(out) - 1, -1, -1):
        if out[i]["role"] == "user":
            out[i] = dict(out[i], content=out[i]["content"] + trailer)
            break
    if not any(e.startswith("context: ~") for e in extra):
        used = int(sum(len(m["content"]) for m in out) / 3.6 + 0.999)
        extra.append("context: ~%d of %d tokens used (%d%%), limit %d" % (used, CTX_LIMIT, round(100.0 * used / CTX_LIMIT), CTX_LIMIT))
    out[0] = dict(out[0], content=out[0]["content"] + "\n\n" + "\n".join(extra))
    return dict(item, messages=out)


def register(ns):
    ns["SCENARIOS"].update(AWARE)
    ns["SCENARIOS"].update(VOICE)
    ns["SCENARIOS"].update(CTX)
    ns["SCENARIOS"].update(WIN)
    ns["SCENARIOS"].update(FILTER)
    ns["SCENARIOS"].update(SIT)
    base = ns["make_synthetic"]
    if getattr(base, "aware", False):
        return

    def make_synthetic(*args, **kwargs):
        return [shape(i) for i in base(*args, **kwargs)]

    make_synthetic.aware = True
    ns["make_synthetic"] = make_synthetic
