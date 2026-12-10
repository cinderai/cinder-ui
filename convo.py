import os
import re
import time
import random

from decide import Decider

SECS = float(os.environ.get("CONVO_SECS") or 150)
MOST = float(os.environ.get("CONVO_MAX_SECS") or 360)
QUICK = 20

ASK = (
    "Cinder is a cat girl in a small friends' discord server. She just said something in the chat. "
    "Is the LAST message a reply to Cinder's last message, or meant for her? "
    "YES if it answers her, reacts to what she said, or keeps talking to her. "
    "NO if it is aimed at somebody else, starts a new topic with someone else, or carries on a talk she wasn't part of. "
    "Answer with one word, YES or NO."
)
ASK_SHOTS = [
    ("Cinder: dumplings, and it isn't close\njoe: nah pizza wins", "YES"),
    ("Cinder: told you day old rice hits different\nmia: joe are you coming tonight", "NO"),
    ("Cinder: hades if you want to die a lot\nmia: wait is it on switch", "YES"),
    ("Cinder: lol same\njoe: mia did you send it\nmia: yeah check your dms", "NO"),
]
FOLLOW_NOTE = "They're probably still talking to you, so answer if it makes sense, but stay quiet if it was meant for someone else."
LEAN = ("She's feeling chatty today: also say YES when the last message is a question to the room, a joke, some news, "
        "or something that invites a reaction, unless it's clearly between two people or someone is upset.")
REACT_NOTE = "If all you'd add is agreement or a laugh, skip the text and just put one emoji reaction on their message with the react tool."
QUESTION_NOTE = "If it fits, end with a short follow-up question to keep it going."

AT = re.compile(r"@\w")
GOES_ON = re.compile(r"^\W*(?:you|u|ur|your|yours|yeah|yea|yes|yep|ya|nah|no|nope|lol|lmao|haha\w*|what|why|how|wait|wdym|huh|ok|okay|true|same|fr|really|and|but|so|exactly|agreed|thats|that's|wym)\b|\?\s*$", re.I)
QUIET_ASK = re.compile(
    r"\b(?:shu+t+\s*(?:u+p+|it)|shutup|stfu|sh+\s*up|b(?:e|ee)?\s+qu?(?:ie|ei|i|e)a?t+e?|quiet\s+down|stop\s+(?:ta?l?k\w*|yap\w*|spam\w*|chatt?\w*)|"
    r"go\s+a+wa+y+|leave\s+(?:us|me)\s+(?:a+lone|alon)|(?<!un)mute(?:\s+(?:yourself|urself|it))?|zip\s+it|hush)\b", re.I)
UNQUIET = re.compile(r"\b(?:un-?mute\w*|un-?quiet|you\s+can\s+(?:talk|speak|chat)\s+(?:again|now)|u\s+can\s+(?:talk|speak)\s+(?:again|now)|talk\s+again)\b", re.I)
COME_BACK = re.compile(r"\bcome\s+back\b", re.I)
NOT = re.compile(r"\b(?:don'?t|dont|do\s+not|no\s+need\s+to|never|not|didn'?t|didnt)\W+(?:\w+\W+){0,2}$", re.I)
RUDE = re.compile(r"\b(?:stfu|fuck\w*|shut\s+(?:the|your|ur)\b|stupid|dumb\w*|idiot\w*|nobody\s+asked|bitch\w*|annoying|cringe|useless|trash)\b", re.I)
ACKS = ("ok ok, going quiet", "fine, zipping it", "got it, i'll stay quiet for a bit", "alright, shutting up now", "say less, going quiet")
VENT = re.compile(r"\b(sad|depressed|depressing|vent\w*|crying|cried|lonely|anxious|anxiety|panic\w*|hate\s+my\s+life|my\s+life\s+sucks|breakup|broke\s+up|funeral|died|passed\s+away|grief|kms|kill\s*my\s*self|kill\s+me|suicid\w*|self\s*harm|wanna\s+die|want\s+to\s+die|end\s+it\s+all|unalive\w*|hurt\s+my\s*self)\b", re.I)


def squeeze(text):
    return re.sub(r"(.)\1{2,}", r"\1\1", str(text).lower())


def wants_quiet(text):
    low = squeeze(text)
    if UNQUIET.search(low):
        return False
    hit = QUIET_ASK.search(low)
    return bool(hit) and not NOT.search(low[:hit.start()])


def wants_back(text, direct=False):
    low = squeeze(text)
    return bool(UNQUIET.search(low)) or (direct and bool(COME_BACK.search(low)))


class Convo:
    def __init__(self, llm=None, gpu=None, clock=time.monotonic, secs=SECS, most=MOST):
        self.clock = clock
        self.secs = secs
        self.most = most
        self.open = {}
        self.ask = Decider(llm, cooldown=0, clock=clock, gpu=gpu, prompt=ASK, shots=ASK_SHOTS)

    def spoke(self, channel_id, author_id=0):
        now = self.clock()
        w = self.live(channel_id, now)
        if w is None:
            w = self.open[channel_id] = {"with": set(), "start": now, "last": now}
        w["last"] = now
        if author_id:
            w["with"].add(author_id)

    def live(self, channel_id, now=None):
        now = self.clock() if now is None else now
        w = self.open.get(channel_id)
        if w and now - w["last"] < self.secs and now - w["start"] < self.most:
            return w
        self.open.pop(channel_id, None)
        return None

    def end(self, channel_id):
        self.open.pop(channel_id, None)

    def rule(self, msg, recent=()):
        now = self.clock()
        w = self.live(msg.channel_id, now)
        if w is None or msg.from_bot:
            return None
        if getattr(msg, "replied_other", False) or AT.search(msg.text):
            return None
        rows = list(recent)
        if rows and rows[-1].get("message_id") == msg.id:
            rows = rows[:-1]
        after = 0
        for row in reversed(rows):
            if row.get("is_bot"):
                break
            after += 1
        names = {r.get("author_name", "") for r in rows[-12:] if not r.get("is_bot") and r.get("author_id") != msg.author_id}
        if any(len(n) >= 3 and re.search(r"\b%s\b" % re.escape(n), msg.text, re.I) for n in names):
            return "maybe"
        if msg.author_id in w["with"]:
            return "yes"
        if after == 0 and (now - w["last"] <= QUICK or GOES_ON.search(msg.text)):
            return "yes"
        return "maybe"

    async def follows(self, msg, recent, transcript):
        verdict = self.rule(msg, recent)
        if verdict == "maybe":
            return await self.ask.should_speak(msg.channel_id, transcript)
        return verdict == "yes"

    def voice_follows(self, channel_id, author_id):
        w = self.live(channel_id)
        return w is not None and author_id in w["with"]


def extras(init, rng=random.random):
    knobs = init.knobs()
    out = []
    if rng() < knobs["react"]:
        out.append(REACT_NOTE)
    if rng() < 0.25:
        out.append(QUESTION_NOTE)
    return out


async def acknowledge(core, msg, line):
    from tools import RunContext
    ctx = RunContext(channel_id=msg.channel_id, guild_id=msg.guild_id, trigger_message_id=msg.id, author_id=msg.author_id,
                     author_name=msg.author_name, trigger_text=msg.text, via_voice=msg.via_voice)
    await core.say_plain(msg, ctx, line)


async def hush(core, msg, direct, recent, transcript, info):
    init = core.initiative
    now = init.clock()
    init.saw(msg, now)
    if init.quiet(now):
        if wants_back(msg.text, direct):
            init.unquiet(now, "asked")
            return None
        if direct and wants_quiet(msg.text):
            return "hushed"
        return None if direct else "quiet"
    follow = False
    if not direct:
        if msg.via_voice:
            follow = core.convo.voice_follows(msg.channel_id, msg.author_id)
        else:
            follow = await core.convo.follows(msg, recent, transcript)
    if (direct or follow) and wants_quiet(msg.text):
        init.hush(now)
        core.convo.end(msg.channel_id)
        voice = getattr(core.agent.tools, "voice", None)
        if voice is not None and getattr(voice, "connected", False):
            here = msg.via_voice
            if not here:
                spot = getattr(core.surface, "voice_channel_of", None)
                here = spot is not None and await spot(msg.author_id) == voice.channel_id
            if here:
                init.left(voice.channel_id, now)
                try:
                    await voice.leave_vc("told to be quiet")
                except Exception as err:
                    print("leaving on quiet failed: %r" % err, flush=True)
        if not RUDE.search(msg.text):
            await acknowledge(core, msg, random.choice(ACKS))
        return "hushed"
    if follow:
        info["follow"] = True
        info["talk"] = "\n\n".join([FOLLOW_NOTE] + extras(init))
        core.poked = core.clock()
    return None


async def chime(core, msg, transcript, info):
    init = core.initiative
    ok, _ = init.allowed("reply", msg.channel_id, init.clock())
    if not ok or VENT.search(msg.text):
        return False
    if str(core.memory.get_state("verify_channel") or "") == str(msg.channel_id):
        return False
    restricted = getattr(core.surface, "restricted_channel", None)
    if restricted is not None and await restricted(msg.channel_id):
        return False
    if not await core.decider.should_speak(msg.channel_id, transcript, LEAN):
        return False
    info["chime"] = True
    info["talk"] = "\n\n".join(extras(init))
    return True


def sent(core, msg, info, result):
    if not result.sent:
        return
    core.convo.spoke(msg.channel_id, msg.author_id)
    init = core.initiative
    now = init.clock()
    if getattr(msg, "dm", False):
        return
    init.saw_own(msg.channel_id, now, voice=msg.via_voice)
    if info.get("chime"):
        init.mark("reply", msg.channel_id, now, "sent")
