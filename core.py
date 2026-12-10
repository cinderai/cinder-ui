import os
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import difflib
import time
import random
import asyncio
from dataclasses import dataclass

import avatar
import convo
import memory as mind
import feedback
import vibe
import life
import watch as sharing
from decide import Decider
from initiative import Initiative
from tools import RunContext, STAGE, TOOL_TALK
from web import watch


@dataclass
class Incoming:
    id: int
    channel_id: int
    guild_id: int
    author_id: int
    author_name: str
    text: str
    mentioned: bool = False
    replied_to_me: bool = False
    from_bot: bool = False
    via_voice: bool = False
    small_call: bool = False
    listen_only: bool = False
    replied_other: bool = False
    dm: bool = False


ZONE = ZoneInfo("America/Chicago")


def clock_note(now=None):
    now = time.time() if now is None else now
    local = datetime.fromtimestamp(now, ZONE)
    return "Right now it is %s, %s (ned's time, US Central). In UTC it is %s. The year is %d. Use this for any time, date, age or how-long-ago question, never guess and never say it is an older year." % (local.strftime("%A, %B %d, %Y"), local.strftime("%I:%M %p").lstrip("0"), datetime.fromtimestamp(now, timezone.utc).strftime("%H:%M"), local.year)


def ago(ts, now):
    gap = now - float(ts)
    if gap < 1800:
        return ""
    if gap < 7200:
        return " (%d min ago)" % (gap // 60)
    if gap < 172800:
        return " (%d h ago)" % (gap // 3600)
    return " (%d days ago, %s)" % (gap // 86400, datetime.fromtimestamp(float(ts), ZONE).strftime("%b %d %Y"))


def format_line(row):
    mid = row.get("message_id")
    tag = "[%s] " % mid if mid else ""
    when = ago(row["ts"], time.time()) if row.get("ts") else ""
    return "%s%s%s: %s" % (tag, row["author_name"], when, row["text"])


ADDRESS = re.compile(r"^\W*(?:(?:hey|hi|yo|ok|okay|oi)\W+)?@?cinder\b[\s,:;!.\-]*", re.I)
LEAD = r"(?:^|[.!?,;]\s*)(?:(?:hey|yo|ok|okay|oi)\s+)?(?:(?:can|could|will|would)\s+(?:you|u)\s+)?(?:(?:pls|plz|please)\s+)?"
JOIN_ASK = re.compile(LEAD + r"(?:join|hop\s+in(?:to)?|hop\s+on|come\s+(?:in(?:to)?|to|on)|get\s+in(?:to)?|get\s+on)\s+(?:the\s+|our\s+|my\s+)?(?:vc|voice|call)\b|" + LEAD + r"(?:vc|voice)\s+(?:now|rn|pls|plz|please)\b|" + LEAD + r"join\s+us\s*(?:[.!?]|$)", re.I)
LEAVE_ASK = re.compile(LEAD + r"(?:leave|get\s+out\s+of|disconnect\s+from|dip\s+from|hop\s+off|get\s+off)\s+(?:the\s+)?(?:vc|voice|call)\b", re.I)

CLIP_ASK = re.compile(LEAD + r"(?:share\s+(?:your|ur)\s+screen|screen\s*share|go\s+live|record\s+(?:your|ur)\s+screen|stream\s+(?:your|ur)\s+screen)\b", re.I)
SHOT_ASK = re.compile(LEAD + r"(?:show\s+(?:me\s+|us\s+)?(?:your|ur)\s+(?:screen|desktop)|(?:take|send|grab|post|get)\s+(?:me\s+|us\s+)?(?:a\s+)?screenshot|screenshot\s+(?:of\s+)?(?:your|ur)\s+(?:screen|desktop)|screenshot\s*(?:pls|plz|please)?\s*$)|\bwhat(?:'?s|\s+is)\s+on\s+(?:your|ur)\s+screen\b", re.I)

REMEMBER_ASK = re.compile(LEAD + r"remember\s+(?:that\s+(?!(?:time|day|night|one|guy|girl|game|video|meme|song)\b)(.+)|(my\s+.+))", re.I | re.S)
FORGET_ASK = re.compile(LEAD + r"forget\s+(?:that|about)\s+(.+)", re.I | re.S)
VAGUE = {"it", "that", "this", "them", "him", "her", "lol", "lmao", "everything", "all", "pls", "please"}
LAG_LINE = "brain lagging, one sec"
LAG_GAP = 60

NAME_ONLY = re.compile(r"^\W*(?:(?:hey|hi|yo|oi|ay|hello|hiya|sup|ok|okay|um|uh)\W+)*(?:cinder|sinder|synder|snyder|cinda)\W*$", re.I)
NAME_NOTE = "Someone only said your name to get your attention. If it makes sense, answer with one short, different greeting like hey, yeah, what's up, or what, and never the same one you used last time. If you're busy or it doesn't feel like the right moment, just stay quiet."
STYLE_NOTE = "This is how your friends in this server actually type. Pick up their rhythm, slang, jokes, how short and blunt they are, how they swear and tease, and talk like one of them. Do not copy their lines, and do not talk like an assistant or a customer service bot."
SHOTS = [
    ("I love you Cinder", "you say that to everyone who feeds you attention lol"),
    ("I love you Cinder (third time)", "yeah i heard you the first two times, still not marrying you"),
    ("can i sniff your feet pretty please", "absolutely not. go outside and sniff some grass"),
    ("cinder date me", "i live on a server rack, you'd be dating ned's electricity bill"),
    ("youre mine and only mine please dont leave me", "relax, i'm not going anywhere, i literally can't leave this server"),
    ("cinder you're useless", "and yet you keep pinging me. interesting"),
    ("send nudes", "nope. ask me something normal"),
    ("are you single", "married to the homelab, sorry"),
    ("kiss me", "best i can do is a firm handshake"),
    ("cinder", "what's up"),
    ("cinder cinder cinder", "ok ok i'm here, what's the emergency"),
    ("what game should i play tonight", "hades if you want to die a lot and still feel cool about it"),
    ("i have an exam friday and i'm so stressed", "what subject? do short chunks tonight instead of one giant panic session"),
    ("tell me a joke", "your k/d. ok sorry, that one was free"),
    ("the fried rice worked!!", "told you day old rice hits different, proud of you"),
    ("you're a bot admit it", "i'm a cat girl who lives in a computer, totally different thing"),
    ("rate my meme 1-10", "solid 6, the caption is doing all the work"),
    ("my day was awful, bus late, spilled coffee, heater broke", "that's a whole cursed day. eat something warm and go to bed early"),
    ("cinder you're mid", "mid is still above you on the tier list"),
    ("what do you think, pizza or dumplings", "dumplings, and it isn't close"),
]
HORNY = re.compile(r"\b(feet|foot|toes|sniff\w*|lick\w*|kiss\w*|nudes?|naked|sexy|horny|sex|smash|hot|thicc|cuddle|girlfriend|gf|wife|marry|date\s+me|go\s+out\s+with|be\s+mine|you'?re\s+mine|mine\s+and\s+only|love\s+(?:you|u)|single)\b", re.I)
HORNY_NOTE = "That last message is flirting or horny. Don't agree to it, don't play along, don't make it a running bit and don't bring it up again later. Brush it off with one quick, different joke and keep it clean."
SHOTS_NOTE = "A few made up examples of the vibe, just the tone, never copy them word for word:"
VC_WORDS = {"vc", "voice", "call", "voicechat", "channel", "vcc"}
JOIN_VERBS = ["join", "hop", "come", "get", "enter", "jump"]
LEAVE_VERBS = ["leave", "disconnect", "dip", "exit", "go"]


def squeeze(text):
    return re.sub(r"(.)\1{2,}", r"\1", text.lower())


def voice_wish(text):
    words = re.findall(r"[a-z']+", squeeze(text))
    for i, word in enumerate(words):
        if word not in VC_WORDS:
            continue
        near = words[max(0, i - 6):i + 4]
        if any(difflib.get_close_matches(w, LEAVE_VERBS, n=1, cutoff=0.8) for w in near):
            return "leave_voice"
        if any(difflib.get_close_matches(w, JOIN_VERBS, n=1, cutoff=0.75) for w in near):
            return "join_voice"
    return None


MAINTENANCE_FILE = os.environ.get("MAINTENANCE_FILE", "/srv/cinder/maintenance")
TURN_CHARS = 16000
VOICE_TURN_CHARS = 3000

VOICE_NOTE = ("This came from the voice call and anything you say gets spoken out loud. First decide if this is a good moment to talk at all. Stay quiet (no tools, no text) when people are talking to each other, joking among themselves, on a tangent, thinking out loud, reading something out, saying filler or a short ok/yeah, or when it isnt aimed at you. Answer when they use your name, ask you something directly, or you are mid conversation with that person. If you answer, one or two short spoken sentences, no links, lists, emojis or markdown.")

VOICE_PROMPT = ("Cinder, a cat girl, is sitting in a voice call with friends. This is what was just said out loud. Should she talk now? Say NO by default: people talking to each other, joking among themselves, tangents, thinking out loud, filler, reading stuff out, anything not aimed at her. Say YES only if she was clearly spoken to, asked a question, or there is a natural pause after a joke that invites her in. Answer with one word, YES or NO.")

VOICE_SHOTS = [
    ("mia: cinder what do you think", "YES"),
    ("mia: wait which level are you on\njoe: the ice one", "NO"),
    ("mia: yeah\njoe: ok", "NO"),
    ("joe: hmm where did i put that", "NO"),
    ("mia: does anyone here know how to fix this? anyone?", "YES"),
]

SMALL_CALL = "Only one or two people are in the call, so answering is a bit more natural than usual, but still say NO to filler and talk that isnt for her."

AIMED = re.compile(r"\b(kys|kill\s*(?:yo)?u?r?\s*self|kill\s+you\s*self|neck\s*(?:yo)?u?r?\s*self|hang\s*(?:yo)?u?r?\s*self|unalive\s*(?:yo)?u?r?\s*self|go\s+die)\b", re.I)
HEAVY = re.compile(r"\b(kms|kill\s*my\s*self|kill\s+me|suicid\w*|self\s*harm|wanna\s+die|want\s+to\s+die|end\s+it\s+all|end\s+my\s+life|unalive\w*|hurt\s+my\s*self)\b", re.I)
AIMED_NOTE = "Heads up: someone just told a person to kill themselves. Don't joke along, don't repeat it, don't draw or offer pictures or selfies. Just tell them to knock it off in a few plain words."
CARE_NOTE = "Heads up: the last message mentions suicide or self harm. Do not joke about it, do not repeat it, do not encourage it, and don't draw anything. If anyone sounds like they might actually hurt themselves, drop the bit, be kind, and mention they can call or text 988 if they're in the US."


def squash_text(text):
    return re.sub(r"[^a-z0-9]+", "", str(text).lower())


def asked(text):
    return ADDRESS.sub("", str(text).strip(), count=1).strip()


def as_theirs(text, name):
    name = name or "they"
    swaps = ((r"\bi\s+am\b|\bi'?m\b", name + " is"), (r"\bmy\b|\bmine\b", name + "'s"), (r"\bmyself\b|\bme\b|\bi\b", name))
    for pattern, swap in swaps:
        text = re.sub(pattern, lambda m: swap, text, flags=re.I)
    return re.sub(r"[\s,.!]*(?:\b(?:pls|plz|please|cinder|ok)\b[\s,.!]*)*$", "", text.strip()).strip()


class Cinder:
    def __init__(self, config, memory, agent, decider, surface):
        self.config = config
        self.memory = memory
        self.agent = agent
        self.decider = decider
        self.surface = surface
        self.locks = {}
        self.maint_said = {}
        self.steers = {}
        self.clock = time.monotonic
        self.lagged = {}
        self.pending = {}
        self.seen = None
        self.poked = None
        if getattr(decider, "gpu", 0) is None:
            decider.gpu = getattr(agent, "gpu", None)
        self.voice_decider = Decider(getattr(decider, "llm", None), cooldown=20, clock=getattr(decider, "clock", time.monotonic), gpu=getattr(decider, "gpu", None), prompt=VOICE_PROMPT, shots=VOICE_SHOTS)
        self.convo = convo.Convo(getattr(decider, "llm", None), gpu=getattr(decider, "gpu", None))
        self.initiative = Initiative(memory)

    def steer(self, channel_id, hint):
        hint = str(hint or "").strip()
        if hint:
            self.steers[int(channel_id)] = hint
        else:
            self.steers.pop(int(channel_id), None)

    def steer_note(self, channel_id):
        hint = self.steers.pop(channel_id, None)
        if not hint:
            return ""
        return "ned (who runs this server) asked you for your next message here: %s\nDo it in your own words and style, don't mention that ned asked." % hint

    def allowed(self, msg):
        if getattr(msg, "dm", False):
            return True
        return bool(self.config.allowed_guild_id) and msg.guild_id == self.config.allowed_guild_id

    def build_transcript(self, msg):
        recent = self.memory.recent(msg.channel_id, self.config.context_messages)
        return recent, "\n".join(format_line(r) for r in recent)

    def build_turns(self, recent, msg):
        turns = []
        budget = VOICE_TURN_CHARS if msg.via_voice else TURN_CHARS
        keep = []
        own_seen = set()
        own_kept = 0
        for row in reversed(recent):
            if row.get("is_bot"):
                if STAGE.search(row["text"]) or TOOL_TALK.search(row["text"]):
                    continue
                key = re.sub(r"[^a-z0-9]+", "", row["text"].lower())
                if len(key) <= 6 or key in own_seen or own_kept >= 4:
                    continue
                own_seen.add(key)
                own_kept += 1
            budget -= len(row["text"]) + 12
            if budget < 0 and keep:
                break
            keep.append(row)
        for row in reversed(keep):
            if row.get("is_bot"):
                turns.append({"role": "assistant", "content": row["text"]})
            else:
                when = ago(row["ts"], time.time()) if row.get("ts") else ""
                turns.append({"role": "user", "content": "%s%s: %s" % (row["author_name"], when, row["text"])})
        if turns and turns[-1]["role"] == "user":
            turns[-1]["content"] += "\n(message id %s)" % msg.id
        return turns

    def build_notes(self, msg, recent):
        notes = [clock_note()]
        if AIMED.search(msg.text):
            notes.append(AIMED_NOTE)
        if HEAVY.search(msg.text):
            notes.append(CARE_NOTE)
        older = [] if msg.via_voice else self.memory.search(msg.text, channel_id=msg.channel_id, limit=4, exclude_ids=[r["id"] for r in recent])
        if older:
            notes.append("Older messages that might matter:\n" + "\n".join(format_line(r) for r in older))
        kept = mind.notes(self.memory, msg.channel_id, msg.author_id, msg.text, recent)
        if kept:
            notes.insert(0, kept)
        if not getattr(self, "plain", False):
            vibe.drift(self.memory, msg.text)
            notes.append(vibe.note(self.memory))
            lived = life.note(self.memory, msg.text)
            if lived:
                notes.append(lived)
        if not msg.via_voice:
            notes.extend(feedback.note(self.memory, msg.text))
        allow = set(self.memory.opted_in_ids())
        if getattr(self.config, "owner_id", 0):
            allow.add(self.config.owner_id)
        shown = self.memory.style_samples(allow, limit=8 if msg.via_voice else 24) if allow else []
        self.shown = shown
        if len(shown) >= 6:
            notes.append(STYLE_NOTE + "\n" + "\n".join("- " + s for s in shown))
        picked = random.sample(SHOTS, 3 if msg.via_voice else 5)
        notes.append(SHOTS_NOTE + "\n" + "\n".join("them: %s\nyou: %s" % pair for pair in picked))
        sight = sharing.note()
        if sight:
            notes.append(sight)
        return "\n\n".join(notes)

    def echo_note(self, msg, recent):
        mine = [r["text"] for r in recent if r.get("is_bot") and not STAGE.search(r["text"]) and not TOOL_TALK.search(r["text"])][-8:]
        starts = []
        for t in mine:
            start = " ".join(re.findall(r"[a-z']+", t.lower())[:2])
            if start and start not in starts:
                starts.append(start)
        parts = []
        if starts:
            parts.append("You started your last messages here with: %s. Start this one differently." % ", ".join('"%s"' % s for s in starts))
        key = squash_text(msg.text)
        theirs = [r for r in recent[-30:-1] if not r.get("is_bot") and r.get("author_id") == msg.author_id and squash_text(r["text"]) == key]
        if key and theirs:
            parts.append("%s already sent this exact message %d time%s just before. You've answered it, so don't answer it the same way again: notice they keep saying it and react to that, different from last time." % (msg.author_name, len(theirs), "" if len(theirs) == 1 else "s"))
        return "\n\n".join(parts)

    async def memory_request(self, msg, ctx, notes):
        text = asked(msg.text)
        hit = REMEMBER_ASK.search(text)
        name = "remember"
        if hit:
            fact = as_theirs(hit.group(1) or hit.group(2), msg.author_name)
            if len(fact.split()) < 3:
                note = "They asked you to remember something but didn't say what it is, so nothing was saved. Ask them, don't say you saved it."
                return (notes + "\n\n" if notes else "") + note
            args = {"fact": fact}
            if hit.group(2) or re.match(re.escape(msg.author_name) + r"\b", fact, re.I):
                args["about"] = str(msg.author_id)
        else:
            hit = FORGET_ASK.search(text)
            if not hit:
                return notes
            name = "forget_fact"
            query = as_theirs(hit.group(1), msg.author_name)
            if not set(re.findall(r"[a-z0-9']+", query.lower())) - VAGUE:
                return notes
            args = {"query": query}
        out = await self.agent.tools.dispatch(name, args, ctx)
        note = "You already ran %s for this message and it said: %s. Tell them what really happened in a few words, don't claim anything else." % (name, out)
        return (notes + "\n\n" if notes else "") + note

    async def rescue(self, msg, ctx, turns, notes):
        ctx.lenient = True
        ask = "%s said: %s\nReply to them like a real friend would, 6 to 25 words, react to what they actually said, don't start with sup, yeah, hey or hm, no emoji, no stage directions." % (msg.author_name, msg.text[:300])
        messages = [{"role": "system", "content": self.agent.system_prompt(notes)}] + list(turns[-6:]) + [{"role": "user", "content": ask}]
        try:
            reply = await self.agent.llm.chat(messages, temperature=1.05)
        except TypeError:
            reply = await self.agent.llm.chat(messages)
        except Exception as err:
            print("rescue failed: %r" % err, flush=True)
            return
        text = (reply.get("content") or "").strip()
        if not text:
            return
        out = await self.agent.tools.dispatch("reply_to", {"message_id": msg.id, "text": text}, ctx)
        print("rescue: %s" % ("ok" if not out.startswith("error") else out[:90]), flush=True)

    async def mood_request(self, msg, ctx, notes):
        wanted = vibe.ask_mood(asked(msg.text), self.memory.get_state("mood"))
        if wanted is None:
            return notes
        vibe.apply_mood(self.memory, wanted[0], wanted[1], time.time())
        verdict = "You just switched your mood to %s on purpose and it really changed. Act it out in this reply and keep being it, don't explain the mood system and don't ask what mood they want." % wanted[0]
        return (notes + "\n\n" if notes else "") + verdict

    async def voice_request(self, msg, ctx, notes):
        call = None
        extra = ""
        text = asked(msg.text)
        wish = voice_wish(text)
        if LEAVE_ASK.search(text) or wish == "leave_voice":
            call = ("leave_voice", {})
        elif JOIN_ASK.search(text) or wish == "join_voice":
            call = ("join_voice", {})
        elif CLIP_ASK.search(text):
            call = ("screen_clip", {"seconds": 8})
            extra = " Discord doesn't let bots go live, so a short clip of your screen is the closest thing. Say so if they wanted a live stream."
        elif SHOT_ASK.search(text):
            call = ("screenshot", {})
        if call is None:
            return notes
        out = await self.agent.tools.dispatch(call[0], call[1], ctx)
        verdict = "You already ran %s and it said: %s. Tell them what really happened, don't claim anything else.%s" % (call[0], out, extra)
        return (notes + "\n\n" if notes else "") + verdict

    async def message_request(self, msg, ctx, notes):
        mess = getattr(self.agent.tools, "messaging", None)
        if mess is None:
            return notes
        out = await mess.request(asked(msg.text), ctx)
        if out is None:
            return notes
        verdict = "You already handled that message request and the result was: %s. Say it in a few plain words, nothing about tools, and don't do it again." % out
        return (notes + "\n\n" if notes else "") + verdict

    async def on_message(self, msg):
        return await watch(msg, self.handle)

    async def handle(self, msg, info):
        if msg.from_bot or not self.allowed(msg) or not msg.text.strip():
            return "ignored"
        if msg.dm:
            self.memory.mark_dm_channel(msg.channel_id)
        row = self.memory.log_message(msg.channel_id, msg.author_id, msg.author_name, msg.text, message_id=msg.id)
        recent, transcript = self.build_transcript(msg)
        direct = msg.mentioned or msg.replied_to_me or "cinder" in msg.text.lower()
        if os.path.exists(MAINTENANCE_FILE):
            if direct and not msg.via_voice:
                last = self.maint_said.get(msg.channel_id)
                if last is None or self.clock() - last > 60:
                    self.maint_said[msg.channel_id] = self.clock()
                    await self.surface.send(msg.channel_id, "I'm retraining my look right now, so my brain is offline for a bit. Back soon.", reply_to=msg.id)
            return "maintenance"
        self.seen = self.clock()
        if direct or msg.via_voice:
            self.poked = self.seen
        info["direct"] = direct
        print("msg from %s direct=%s" % (msg.author_name, direct), flush=True)
        hushed = await convo.hush(self, msg, direct, recent, transcript, info)
        if hushed:
            return hushed
        if msg.listen_only:
            return "skipped"
        follow = info.get("follow")
        if not direct and not follow and msg.via_voice:
            if not await self.voice_decider.should_speak(msg.channel_id, transcript, SMALL_CALL if msg.small_call else ""):
                return "skipped"
        elif not direct and not follow and not await convo.chime(self, msg, transcript, info):
            return "skipped"
        force = direct and not msg.via_voice
        who = (msg.channel_id, msg.author_id)
        if force:
            self.pending[who] = msg.id
        lock = self.locks.setdefault(msg.channel_id, asyncio.Lock())
        async with lock:
            if force and self.pending.get(who) != msg.id:
                return "superseded"
            self.pending.pop(who, None)
            if isinstance(row, int):
                recent = [r for r in self.memory.recent(msg.channel_id, self.config.context_messages) if r.get("is_bot") or r["id"] <= row]
            ctx = RunContext(
                channel_id=msg.channel_id,
                guild_id=msg.guild_id,
                trigger_message_id=msg.id,
                author_id=msg.author_id,
                author_name=msg.author_name,
                trigger_text=msg.text,
                via_voice=msg.via_voice,
                force=force,
            )
            turns = self.build_turns(recent, msg)
            notes = self.build_notes(msg, recent)
            ctx.avoid = list(getattr(self, "shown", [])) + [pair[1] for pair in SHOTS]
            again = self.echo_note(msg, recent)
            if again:
                notes = (notes + "\n\n" if notes else "") + again
            if NAME_ONLY.match(msg.text.strip()):
                notes = (notes + "\n\n" if notes else "") + NAME_NOTE
            if HORNY.search(msg.text):
                notes = (notes + "\n\n" if notes else "") + HORNY_NOTE
            if force:
                notes = (notes + "\n\n" if notes else "") + "The last message pinged you or replied to you, so you really should answer. Staying quiet is allowed if you truly dont want to, but keep that rare."
            if info.get("talk"):
                notes = (notes + "\n\n" if notes else "") + info["talk"]
            steer = self.steer_note(msg.channel_id)
            if steer:
                notes = (notes + "\n\n" if notes else "") + steer
            if msg.via_voice:
                notes = (notes + "\n\n" if notes else "") + VOICE_NOTE
            else:
                await self.surface.start_typing(msg.channel_id)
            try:
                if direct:
                    notes = await self.mood_request(msg, ctx, notes)
                    notes = await self.memory_request(msg, ctx, notes)
                    notes = await self.voice_request(msg, ctx, notes)
                    notes = await self.message_request(msg, ctx, notes)
                avatar.thinking()
                result = await self.agent.run(ctx, turns, notes)
                info["rounds"] += result.rounds
                must = force or (direct and msg.via_voice and bool(ctx.tried))
                if must and not result.sent and not result.failed:
                    why = " Your last try wasn't sent because: %s." % ctx.why if ctx.why else ""
                    tried = "".join("\n- " + t[:150] for t in ctx.tried[-3:])
                    if tried:
                        why += " These were refused, write nothing like them:" + tried + "\n"
                    turns = [t for t in turns if t["role"] == "user"] if ctx.tried else turns
                    retry = notes + "\n\nYou stayed quiet on someone who pinged you.%s Answer what they actually said now, in new words, don't repeat anyone or yourself." % why
                    result = await self.agent.run(ctx, turns, retry)
                    info["rounds"] += result.rounds
                if must and not result.sent and not result.failed:
                    await self.rescue(msg, ctx, turns, notes)
                if must and not result.sent:
                    if result.failed:
                        await self.lag_line(msg, ctx)
                    result.sent = list(ctx.sent)
            finally:
                await self.surface.stop_typing(msg.channel_id)
                avatar.settle()
            if result.sent:
                self.decider.mark_spoke(msg.channel_id)
                if msg.via_voice:
                    self.voice_decider.mark_spoke(msg.channel_id)
            convo.sent(self, msg, info, result)
            print("done sent=%d rounds=%d tools=%d failed=%r" % (len(result.sent), result.rounds, result.tool_calls, result.failed), flush=True)
            return "answered" if result.sent else "quiet"

    async def say_plain(self, msg, ctx, line):
        try:
            if msg.via_voice:
                sent_id = await self.surface.say(msg.channel_id, line)
            else:
                sent_id = await self.surface.send(msg.channel_id, line, reply_to=msg.id)
        except Exception as err:
            print("sending %r failed: %r" % (line, err), flush=True)
            return
        self.agent.tools.log_own(ctx, line, sent_id)

    async def lag_line(self, msg, ctx):
        now = self.clock()
        last = self.lagged.get(msg.channel_id)
        if last is not None and now - last < LAG_GAP:
            return
        self.lagged[msg.channel_id] = now
        await self.say_plain(msg, ctx, LAG_LINE)

    async def nudge(self, channel_id, hint):
        lock = self.locks.setdefault(channel_id, asyncio.Lock())
        async with lock:
            recent = self.memory.recent(channel_id, self.config.context_messages)
            last = next((r for r in reversed(recent) if not r.get("is_bot")), None)
            ctx = RunContext(
                channel_id=channel_id,
                guild_id=self.config.allowed_guild_id,
                trigger_message_id=(last or {}).get("message_id") or 0,
                author_id=(last or {}).get("author_id") or 0,
                author_name=(last or {}).get("author_name") or "",
                trigger_text=(last or {}).get("text") or "",
            )
            turns = []
            for row in recent[-30:]:
                if row.get("is_bot"):
                    turns.append({"role": "assistant", "content": row["text"]})
                else:
                    turns.append({"role": "user", "content": "%s: %s" % (row["author_name"], row["text"])})
            if not turns or turns[-1]["role"] != "user":
                turns.append({"role": "user", "content": "(nobody said anything new)"})
            self.steers.pop(channel_id, None)
            notes = self.build_notes(Incoming(0, channel_id, 0, 0, "", ""), recent)
            notes = (notes + "\n\n" if notes else "") + "ned (who runs this server) wants you to say something now: %s\nDo it in your own words and style, don't mention that ned asked." % hint
            await self.surface.start_typing(channel_id)
            try:
                result = await self.agent.run(ctx, turns, notes)
            finally:
                await self.surface.stop_typing(channel_id)
            if result.sent:
                self.decider.mark_spoke(channel_id)
            return result
