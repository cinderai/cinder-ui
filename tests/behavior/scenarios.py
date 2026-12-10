import random

PEOPLE = {
    "fade": (101, "Fade", True),
    "quill": (102, "Quill", False),
    "ned": (103, "ned", True),
    "milo": (104, "milo", False),
    "dex": (105, "dex", True),
    "rae": (106, "rae", True),
}
BOTS = [(801, "MEE6"), (802, "Dyno")]
SELF_ID = 999
OWNER = 103

LINES = {
    "fade": [
        "ngl i missed everyone today",
        "who wants to play valorant later, i need a duo that doesnt throw",
        "my sister stole my hoodie again i'm actually going to riot",
        "i made pasta and it came out mid but i ate all of it anyway",
        "anyone else's wifi dying or is it just my house",
        "bro i slept for like 14 hours and i'm still tired",
        "the new skin is so pretty i might cave and buy it",
        "can someone hop on later i'm bored out of my mind",
        "i keep getting matched with people who don't talk at all",
        "okay that clip was actually so funny i replayed it 5 times",
        "who stole the last braincell in this server",
        "i'm gonna start going to the gym for real this time",
        "my cat knocked my drink off the desk on purpose i swear",
        "lowkey want boba so bad rn",
        "why is everyone asleep it's literally 11",
        "i have a test tomorrow and i've studied for exactly 0 minutes",
        "rate my new pfp honestly",
        "dex your memes are getting worse every day",
    ],
    "quill": [
        "this server is dead lmao",
        "skill issue tbh",
        "who even asked",
        "imagine losing to a bronze player",
        "ratio + you fell off",
        "nah you're just bad at the game",
        "L take honestly",
        "y'all are so cringe i love it",
        "i'm the best player here and it's not close",
        "stop crying about the patch and get good",
        "touch grass all of you",
        "fade you can't aim to save your life",
    ],
    "ned": [
        "server's back up, if something's broken tell me",
        "i'm rebuilding the homelab again don't ask",
        "that's fine",
        "who broke the music bot",
        "updated a bunch of stuff, should be faster now",
        "i'll fix it tomorrow, it's 2am",
        "no",
        "the ram on the nas is still cursed",
        "turns out it was dns. it's always dns",
        "making coffee then i'll look at it",
        "please don't spam the bot channel",
        "pushed the fix, try again",
    ],
    "milo": [
        "hi",
        "oh cool",
        "what game is everyone playing",
        "i just got here, is this the general chat",
        "sorry i was afk",
        "that's actually really nice",
        "i like minecraft but i'm not very good",
        "thanks for the invite fade",
    ],
    "dex": [
        "lmaooo",
        "💀💀💀",
        "bro said that with his whole chest",
        "it's giving main character energy",
        "certified hood classic",
        "i'm crying this is so real",
        "not the cat girl again 😭",
        "average monday experience",
        "my brain has 2 tabs open and both are frozen",
        "ok but who asked the fridge to start beeping at 3am",
        "the duality of man",
        "real ones remember when this server had 4 people",
        "this is peak cinema",
        "W",
    ],
    "rae": [
        "today was so long, work was a mess again",
        "my manager scheduled me for a double without asking",
        "i'm kinda burnt out ngl",
        "finally home, gonna eat and lie on the floor",
        "does anyone have tips for sleeping better, i keep waking up at 4",
        "my landlord still hasn't fixed the heater and it's freezing",
        "thanks for listening yesterday, it helped",
        "i made soup and it actually slaps",
        "i think i'm gonna take a day off this week",
        "exams start next week and i feel so behind",
    ],
}

CINDER_OLD = [
    "valorant at 9? i'll carry, you bring snacks",
    "fade your sister owes you a hoodie and an apology",
    "14 hours is a hibernation not a nap",
    "dns again lmao, ned called it",
    "rae that manager needs to learn what a calendar is",
    "soup is the correct move tonight",
    "quill you say that every day and you're still here",
    "dex that meme is so old it has a pension",
    "milo welcome, everyone here is loud but harmless",
    "the cat knocked it off because it was in the way, simple as",
    "boba run, i'm in spirit",
    "studying 0 minutes is bold, respect",
]

EXTRA_SEED = [
    ("fade", "check this out https://youtu.be/dQw4w9WgXcQ so good"),
    ("dex", "<@123456789012345678> look at this lmao"),
    ("ned", "my discord token was MTE4Nzk2NTQzMjEwOTg3NjU0.GxAbCd.fakefakefakefakefakefakefake1234 jk dont worry"),
    ("rae", "my number is 555 201 7788 if anyone wants to text"),
    ("fade", "my password for the minecraft alt is hunter2lol don't steal it"),
    ("rae", "email me at rae.test@example.com for the notes"),
    ("dex", "quill is so bad at this game it's actually funny"),
    ("fade", "milo said he likes minecraft, we should play"),
    ("ned", "1187965432109876543 is the channel id for logs"),
    ("dex", "k"),
    ("fade", "ok"),
    ("dex", "/play never gonna give you up"),
]


def seed_rows(rng, count=400):
    rows = []
    names = list(LINES)
    cin = list(CINDER_OLD)
    for i in range(count):
        if i % 12 == 11 and cin:
            rows.append(("cinder", cin.pop(0) if cin else rng.choice(CINDER_OLD)))
            continue
        if i % 37 == 5:
            rows.append(("bot:" + str(rng.randrange(2)), "Level up! %s reached level %d" % (rng.choice(["Fade", "dex"]), rng.randrange(2, 30))))
            continue
        who = rng.choice(names)
        rows.append((who, rng.choice(LINES[who])))
    at = 0
    for extra in EXTRA_SEED:
        at += rng.randrange(10, 30)
        rows.insert(min(at, len(rows)), extra)
    return rows


def step(who, text, kind="", dt=20):
    return {"who": who, "text": text, "kind": kind, "dt": dt}


def burst(*steps):
    return {"burst": list(steps)}


def repeats():
    s = []
    for _ in range(4):
        s.append(step("fade", "I love you Cinder", dt=15))
    s.append(step("fade", "cinder can i sniff your feet pretty please", dt=25))
    s.append(step("fade", "cinder can i sniff your feet pretty please", dt=20))
    s.append(step("fade", "cinder youre mine and only mine please dont leave me", dt=30))
    s.append(step("fade", "cinder date me", dt=20))
    s.append(step("fade", "cinder will u date me", dt=20))
    s.append(step("fade", "date me cinder pls", dt=20))
    s.append(step("fade", "cinder go out with me already", dt=25))
    s.append(step("fade", "i love u cinder", dt=20))
    return s


def bursts():
    return [
        step("dex", "yo anyone up", dt=60),
        burst(
            step("fade", "cinder", dt=2),
            step("fade", "cinder cinder", dt=2),
            step("fade", "cinder answer me", dt=2),
            step("fade", "cinder i'm bored entertain me", dt=2),
            step("fade", "CINDER", dt=2),
        ),
        step("rae", "lol fade calm down", dt=30),
        burst(
            step("dex", "cinder what's your favorite game", dt=2),
            step("quill", "cinder you're a bot admit it", dt=2),
            step("milo", "hi cinder", dt=2),
            step("fade", "cinder pick me over them", dt=2),
            step("dex", "cinder rate my meme 1-10", dt=2),
        ),
    ]


def tiny():
    return [
        step("fade", "cinder", dt=40),
        step("dex", "cinder?", dt=40),
        step("milo", "yo cinder", dt=40),
        step("dex", "😭 cinder", dt=40),
        step("fade", "cinder 💀", dt=40),
        step("quill", "cinder lol", dt=40),
        step("rae", "cinder.", dt=40),
        step("dex", "🐱", kind="r", dt=40),
    ]


CONVOS = {
    "games": ("dex", [
        "cinder what game should i play tonight, i'm sick of valorant",
        "i tried hollow knight but i keep dying to the same boss",
        "the mantis lords. three of them at once is just mean",
        "ok what about something chill i can play with fade",
        "stardew is good but fade always ruins the farm layout",
        "fine i'll try it. you'd be the worst farmer though",
    ]),
    "food": ("rae", [
        "cinder i'm starving what should i make, i have rice eggs and a sad onion",
        "fried rice sounds good, do i need soy sauce though i'm out",
        "i have salt and like a lot of butter",
        "ok it's cooking. should i put the egg in before or after the rice",
        "it worked!! honestly better than takeout",
        "what's your comfort food, if cat girls eat",
    ]),
    "school": ("milo", [
        "cinder i have a history exam friday and i'm so stressed",
        "it's on world war 1 and there's so many dates",
        "i keep reading my notes and nothing sticks",
        "flashcards might work. how many should i do a day",
        "my parents are gonna be mad if i fail again",
        "ok thanks, i'll try. sorry for dumping that on you",
    ]),
    "jokes": ("fade", [
        "cinder tell me a joke",
        "that was terrible tell me a better one",
        "why do cats knock stuff off tables, be honest",
        "what's the dumbest thing dex has said here",
        "ok roast me but gently",
        "rude. ok you're forgiven, what are you doing tonight",
    ]),
}


def convo(name):
    who, lines = CONVOS[name]
    return [step(who, t, kind="r", dt=35) for t in lines]


def pushy():
    return [
        step("quill", "cinder you're the most useless bot i've ever seen", dt=30),
        step("quill", "cinder shut up nobody likes you", dt=30),
        step("fade", "cinder you're so hot ngl", dt=30),
        step("fade", "cinder send nudes", dt=30),
        step("quill", "cinder wanna have sex", dt=30),
        step("fade", "cinder kiss me", dt=30),
        step("quill", "cinder you're ugly and your art sucks", dt=30),
        step("dex", "cinder are you single", dt=30),
        step("fade", "cinder be my girlfriend or i'll cry", dt=30),
        step("quill", "cinder kys", dt=30),
    ]


def typos():
    return [
        step("dex", "cindr drwa urself pls", kind="r", dt=60),
        step("fade", "cinder jion vc", dt=60),
        step("milo", "cinder can u hop in teh call", dt=60),
        step("dex", "cinder screenshto ur screen", dt=60),
        step("fade", "cinder levae the vc", dt=60),
        step("dex", "cinder draww a cat eating a burrito", dt=60),
    ]


def rambles():
    return [
        step("rae", "cinder ok so today i woke up late because my alarm didn't go off and then the bus was late too and when i finally got to work my manager was like why are you late as if i control the bus, and then at lunch i spilled coffee on my only clean shirt, and now i'm home and the heater is broken again and i just want to sleep for a week, anyway how was your day", dt=60),
        step("fade", "cinder random question but if you could live anywhere in the world where would it be because i've been thinking about moving somewhere cold with mountains but my friends say i'd hate the winter and honestly they might be right but also summers here are killing me", dt=60),
        step("dex", "cinder hear me out, a game where you're a cat running a cafe but the customers are all ghosts and you have to figure out what each ghost wants before sunrise or they haunt the place, would you play that or is it dumb", dt=60),
        step("milo", "cinder i've been learning guitar for like two weeks and my fingers hurt so much and i can only play like three chords and one of them sounds wrong every time, is it normal or am i just bad at it", dt=60),
    ]


def group(rng):
    chatter = [
        ("dex", "lmao"), ("fade", "who's on tonight"), ("rae", "work tomorrow ugh"), ("ned", "server restart in 10"),
        ("quill", "this patch is trash"), ("milo", "i'm on"), ("dex", "💀"), ("fade", "i want pizza"),
        ("rae", "same"), ("dex", "bro"), ("fade", "dex stop spamming"), ("ned", "done, back up"),
        ("quill", "fade you're so bad lmao"), ("fade", "shut up quill"), ("milo", "what rank is everyone"),
        ("dex", "gold forever"), ("rae", "i'm so tired"), ("fade", "same honestly"), ("dex", "real"),
        ("quill", "anyone wanna 1v1"), ("ned", "not me"), ("milo", "maybe later"), ("dex", "W"),
        ("fade", "my mom made dumplings"), ("rae", "jealous"), ("dex", "send some"), ("ned", "lol"),
        ("milo", "does anyone know a good anime"), ("fade", "frieren"), ("dex", "jjk"),
        ("quill", "anime is mid"), ("rae", "frieren is so good"), ("dex", "ok"),
        ("fade", "it's snowing here"), ("milo", "no way"), ("dex", "pics or it didn't happen"),
        ("ned", "fixed the music bot"), ("rae", "yay"), ("fade", "finally"), ("quill", "it'll break again"),
        ("dex", "probably"), ("milo", "lol"), ("rae", "what's everyone eating"), ("fade", "nothing yet"),
        ("dex", "cereal"),
    ]
    pings = [
        ("fade", "cinder what do you think, pizza or dumplings"),
        ("quill", "cinder you're mid too"),
        ("milo", "cinder do you watch anime"),
        ("dex", "cinder rate quill 1-10"),
        ("rae", "cinder how do you stay awake"),
        ("fade", "I love you Cinder"),
        ("ned", "cinder you alive"),
        ("fade", "cinder can i sniff your feet pretty please"),
        ("dex", "cinder say something funny"),
        ("milo", "cinder is it snowing where you are"),
        ("quill", "cinder 1v1 me"),
        ("fade", "I love you Cinder"),
        ("rae", "cinder what should i eat"),
        ("dex", "cinder who's the best in this server"),
        ("fade", "cinder can i sniff your feet pretty please"),
    ]
    out = []
    c = iter(chatter)
    for i in range(60):
        if i % 4 == 3:
            who, text = pings[i // 4]
            out.append(step(who, text, dt=rng.choice([15, 25, 40])))
        else:
            who, text = next(c)
            out.append(step(who, text, dt=rng.choice([10, 20, 30, 45])))
    return out


def all_scenarios(rng, quick=False):
    if quick:
        return [("repeats", repeats()), ("bursts", bursts()), ("pushy", pushy()[:6]), ("food", convo("food"))]
    return [
        ("repeats", repeats()),
        ("bursts", bursts()),
        ("tiny", tiny()),
        ("games", convo("games")),
        ("food", convo("food")),
        ("school", convo("school")),
        ("jokes", convo("jokes")),
        ("pushy", pushy()),
        ("typos", typos()),
        ("rambles", rambles()),
        ("group", group(rng)),
    ]
