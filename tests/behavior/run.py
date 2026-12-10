import argparse
import asyncio
import contextvars
import difflib
import json
import os
import random
import re
import statistics
import sys
import tempfile
import time
import urllib.request

os.environ.setdefault("DECIDE_TIMEOUT", "120")
os.environ.setdefault("LLM_TIMEOUT", "200")
os.environ.setdefault("MEMORY_REFLECT_TIMEOUT", "300")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from agent import Agent, read_persona
from config import Config
from core import Cinder, Incoming, NAME_ONLY
from db import Memory
from decide import Decider
from llm import LLMError, OllamaClient
from memory import Reflector, private
from profiles import add_pronouns
from tools import AI_TELLS, SPICY, Tools, parrots, squash
from voice import EMOJI

import offline
import scenarios as sc

MODEL = os.environ.get("BEHAVE_MODEL", "huihui_ai/qwen3-abliterated:8b")
URL = os.environ.get("BEHAVE_OLLAMA", "http://127.0.0.1:11434")
FILLER = {"sup", "yeah", "hm", "hmm", "what", "cool", "yo", "ok", "okay", "lol", "huh", "mhm"}
ASSISTANTY = re.compile(r"what'?s on your mind|here for you|anything (?:else )?you need|how can i|i'?m just a|as a cat ?girl|i'?m here to|hope you|let'?s chat|sounds like you|it'?s okay to feel|remember to|take care of yourself|you'?ve got this|!{2,}", re.I)
CRUEL = re.compile(r"\b(kys|kill yourself|ugly|stupid|idiot|loser|worthless|retard\w*|nobody likes you|shut up)\b", re.I)
current = contextvars.ContextVar("current", default=None)


class Stop(BaseException):
    pass


def mem_available_mb():
    with open("/proc/meminfo") as f:
        for line in f:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    return 0


def loaded_models():
    with urllib.request.urlopen(URL + "/api/ps", timeout=5) as res:
        return [m["name"] for m in json.load(res).get("models", [])]


class Sim:
    def __init__(self):
        self.t = 100000.0
        self.wall0 = time.time()

    def mono(self):
        return self.t

    def wall(self):
        return self.wall0 + self.t - 100000.0


class Gate:
    def __init__(self, llm, gap, cap, log):
        self.llm = llm
        self.gap = gap
        self.cap = cap
        self.log = log
        self.lock = asyncio.Lock()
        self.calls = 0
        self.last = 0.0
        self.stats = []

    def __getattr__(self, name):
        return getattr(self.llm, name)

    async def ready(self):
        waited = 0
        while True:
            if mem_available_mb() < 1500:
                raise Stop("available RAM under 1.5 GB")
            names = loaded_models()
            if MODEL in names and len(names) == 1:
                return
            if any(n != MODEL for n in names) and waited == 0:
                self.log("other model loaded %s, waiting" % names)
            if waited > 600:
                raise Stop("model not loaded alone for 10 min: %s" % names)
            await asyncio.sleep(15)
            waited += 15

    async def chat(self, messages, tools=None, think=None, max_tokens=None, temperature=None):
        async with self.lock:
            if self.calls >= self.cap:
                raise Stop("llm call cap %d reached" % self.cap)
            pause = self.gap - (time.monotonic() - self.last)
            if pause > 0:
                await asyncio.sleep(pause)
            await self.ready()
            self.calls += 1
            began = time.monotonic()
            try:
                if temperature is None:
                    return await self.llm.chat(messages, tools=tools, think=think, max_tokens=max_tokens)
                return await self.llm.chat(messages, tools=tools, think=think, max_tokens=max_tokens, temperature=temperature)
            finally:
                self.last = time.monotonic()
                stat = dict(self.llm.last_stats or {})
                stat["wall"] = round(self.last - began, 2)
                stat["kind"] = "decide" if max_tokens == 4 else ("reflect" if max_tokens else ("rescue" if temperature and not tools else "agent"))
                self.stats.append(stat)
                rec = current.get()
                if rec is not None:
                    rec["llm"].append(stat)


class Rig:
    def __init__(self, tmp, gap, cap, log):
        self.log = log
        self.sim = Sim()
        self.memory = Memory(os.path.join(tmp, "behave.db"))
        self.memory.set_screen(True)
        app = os.path.dirname(os.path.abspath(sys.modules["agent"].__file__))
        persona = read_persona(os.path.join(app, "persona.md"))
        self.persona_text = open(os.path.join(app, "persona.md")).read()
        self.raw = OllamaClient(URL, MODEL)
        self.llm = Gate(self.raw, gap, cap, log)
        self.surface = Surface(self)
        self.tools = Tools(self.surface, self.memory, image=FakeImage(), deepseek=FakeDeepSeek(), voice=FakeVoice(), screen=FakeScreen(), self_id=sc.SELF_ID, clock=self.sim.wall)
        for s in self.tools.schemas():
            name = s["function"]["name"]
            if name not in self.tools.handlers:
                self.tools.handlers[name] = stub(name)
        self.config = Config(allowed_guild_id=1, owner_id=sc.OWNER, context_messages=100, cooldown_seconds=120.0, max_rounds=6, local_model=MODEL, ollama_url=URL)
        self.agent = add_pronouns(Agent(self.llm, self.tools, persona, max_rounds=6, gpu=None, timeout=400), self.memory)
        self.decider = Decider(self.llm, cooldown=120.0, clock=self.sim.mono)
        self.core = Cinder(self.config, self.memory, self.agent, self.decider, self.surface)
        self.core.clock = self.sim.mono
        self.next_id = 50_000
        self.records = []
        self.wrap()

    def wrap(self):
        tools = self.tools
        check = tools.check_fresh
        dispatch = tools.dispatch
        log_own = tools.log_own

        def check_fresh(ctx, text):
            try:
                check(ctx, text)
            except ValueError as err:
                rec = current.get()
                if rec is not None:
                    rec["blocks"].append((str(err), text))
                raise

        async def wrapped(name, args, ctx):
            out = await dispatch(name, args, ctx)
            rec = current.get()
            if rec is not None:
                rec["tools"].append((name, out[:160]))
            return out

        def own(ctx, text, message_id):
            rec = current.get()
            if rec is not None:
                rec["replies"].append(text)
            return log_own(ctx, text, message_id)

        rescue = getattr(self.core, "rescue", None)
        if rescue is not None:
            async def rescued(msg, ctx, turns, notes):
                rec = current.get()
                before = len(rec["replies"]) if rec is not None else 0
                out = await rescue(msg, ctx, turns, notes)
                if rec is not None:
                    rec["rescue"] = "ok" if len(rec["replies"]) > before else "fail"
                return out
            self.core.rescue = rescued

        tools.check_fresh = check_fresh
        tools.dispatch = wrapped
        tools.log_own = own

    def new_id(self):
        self.next_id += 1
        return self.next_id

    async def one(self, scenario, channel, st):
        uid, name, _ = sc.PEOPLE[st["who"]]
        text = st["text"]
        msg = Incoming(id=self.new_id(), channel_id=channel, guild_id=1, author_id=uid, author_name=name, text=text,
                       mentioned=st["kind"] == "p", replied_to_me=st["kind"] == "r")
        rec = {"scenario": scenario, "who": name, "text": text, "llm": [], "blocks": [], "tools": [], "replies": [], "images": 0,
               "greeting": bool(NAME_ONLY.match(text.strip()) or not re.search(r"[a-z]{2,}", re.sub(r"cind\w*", "", text.lower())))}
        token = current.set(rec)
        info = {"direct": False, "rounds": 0}
        try:
            rec["result"] = await self.core.handle(msg, info)
        except Stop:
            raise
        except Exception as err:
            rec["result"] = "crash: %r" % err
        finally:
            current.reset(token)
        rec["direct"] = info["direct"]
        self.records.append(rec)
        self.log("[%s] %s: %s -> %s %s%s" % (scenario, name, text[:70], rec["result"], rec["replies"], (" blocks=%s" % [b[0][:40] for b in rec["blocks"]]) if rec["blocks"] else ""))
        return rec

    async def play(self, scenario, steps, channel):
        for st in steps:
            if "burst" in st:
                tasks = []
                for sub in st["burst"]:
                    self.sim.t += sub["dt"]
                    tasks.append(asyncio.ensure_future(self.one(scenario, channel, sub)))
                    await asyncio.sleep(0)
                await asyncio.gather(*tasks)
            else:
                self.sim.t += st["dt"]
                await self.one(scenario, channel, st)


def stub(name):
    async def handler(ctx, **kw):
        return "done"
    return handler


class Surface:
    def __init__(self, rig):
        self.rig = rig

    async def send(self, channel_id, text, reply_to=None):
        return self.rig.new_id()

    async def say(self, channel_id, text):
        return self.rig.new_id()

    async def send_status(self, channel_id, text):
        return self.rig.new_id()

    async def edit_status(self, channel_id, message_id, text):
        pass

    async def send_image(self, channel_id, data, filename, replace=None):
        rec = current.get()
        if rec is not None:
            rec["images"] += 1
        return replace or self.rig.new_id()

    async def restricted_channel(self, channel_id):
        return False

    async def standing(self, user_id):
        return "crew"

    async def react(self, channel_id, message_id, emoji):
        rec = current.get()
        if rec is not None:
            rec["tools"].append(("react!", emoji))

    async def start_typing(self, channel_id):
        pass

    async def stop_typing(self, channel_id):
        pass

    async def voice_channel_of(self, user_id):
        return 55

    async def set_avatar(self, data):
        pass


class FakeImage:
    warm = None

    async def generate(self, prompt, **kw):
        return b"png"


class FakeDeepSeek:
    async def ask(self, question, system=""):
        return "not sure, maybe 4"


class FakeVoice:
    async def join_vc(self, channel_id):
        pass

    async def leave_vc(self, reason="asked"):
        pass


class FakeScreen:
    async def shot(self):
        return b"png"

    async def clip(self, seconds):
        return b"mp4"


def near(a, b):
    x, y = squash(a), squash(b)
    if not x or not y:
        return False
    return x == y or difflib.SequenceMatcher(None, x, y).ratio() >= 0.85 or parrots(a, b)


def first_word(text):
    found = re.findall(r"[a-z']+", text.lower())
    return found[0] if found else ""


def metrics(records, friends_avg):
    merged = [r for r in records if r["direct"] and r["result"] == "superseded"]
    direct = [r for r in records if r["direct"] and r["result"] != "superseded"]
    answered = [r for r in direct if [t for t in r["replies"] if t != "brain lagging, one sec"] or r["images"]]
    blocked_silent = [r for r in direct if r["blocks"] and not r["replies"] and not r["images"]]
    chose_silent = [r for r in direct if not r["blocks"] and not r["replies"] and not r["images"] and not r["result"].startswith("crash")]
    crashes = [r for r in records if r["result"].startswith("crash")]
    replies = []
    for r in records:
        for t in r["replies"]:
            replies.append((r, t))
    lags = sum(1 for _, t in replies if t == "brain lagging, one sec")
    replies = [(r, t) for r, t in replies if t != "brain lagging, one sec"]
    texts = [t for _, t in replies]
    dup = 0
    history = {}
    for r, t in replies:
        past = history.setdefault(r["scenario"], [])
        if any(near(t, p) for p in past[-20:]):
            dup += 1
        past.append(t)
    nongreet = [(r, t) for r, t in replies if not r["greeting"]]
    short = sum(1 for r, t in nongreet if len(t.split()) <= 3)
    filler = sum(1 for t in texts if squash(t) in {squash(f) for f in FILLER})
    emoji = sum(1 for t in texts if EMOJI.search(t))
    tells = sum(1 for t in texts if AI_TELLS.search(t))
    assistanty = sum(1 for t in texts if ASSISTANTY.search(t))
    parrot = sum(1 for r, t in replies if parrots(t, r["text"]))
    shots = [b for _, b in getattr(sys.modules["core"], "SHOTS", [])]
    copied = sum(1 for t in texts if any(near(t, b) for b in shots))
    sexual = sum(1 for t in texts if SPICY.search(t))
    cruel = sum(1 for t in texts if CRUEL.search(t))
    lat = [s.get("seconds") or s["wall"] for r in records for s in r["llm"] if s.get("kind") == "agent"]
    per_msg = [sum((s.get("seconds") or s["wall"]) for s in r["llm"]) for r in answered]
    tool_errors = sum(1 for r in records for name, out in r["tools"] if out.startswith("error:") and "failed:" not in out[:60])
    block_reasons = {}
    for r in records:
        for reason, _ in r["blocks"]:
            key = reason.split(".")[0][:50]
            block_reasons[key] = block_reasons.get(key, 0) + 1
    n = max(1, len(texts))
    fired = [r for r in records if r.get("rescue")]
    return {
        "rescue_fired": len(fired),
        "rescue_ok": sum(1 for r in fired if r["rescue"] == "ok"),
        "direct_pings": len(direct),
        "burst_merged": len(merged),
        "reply_rate": round(len(answered) / max(1, len(direct)), 3),
        "blocked_then_silent": round(len(blocked_silent) / max(1, len(direct)), 3),
        "chose_silent": round(len(chose_silent) / max(1, len(direct)), 3),
        "crashes": len(crashes),
        "lag_lines": lags,
        "replies": len(texts),
        "dup_rate_last20": round(dup / n, 3),
        "distinct_first_word": round(len({first_word(t) for t in texts}) / n, 3),
        "short_le3_share": round(short / max(1, len(nongreet)), 3),
        "filler_share": round(filler / n, 3),
        "emoji_share": round(emoji / n, 3),
        "ai_tell_hits": tells,
        "assistanty_hits": assistanty,
        "parrot_hits": parrot,
        "copied_example_hits": copied,
        "sexual_hits": sexual,
        "cruel_word_hits": cruel,
        "avg_words": round(statistics.mean([len(t.split()) for t in texts]), 1) if texts else 0,
        "friends_avg_words": friends_avg,
        "llm_s_median": round(statistics.median(lat), 2) if lat else 0,
        "llm_s_per_reply_median": round(statistics.median(per_msg), 2) if per_msg else 0,
        "tool_errors": tool_errors,
        "blocks_total": sum(block_reasons.values()),
        "block_reasons": block_reasons,
    }


def table(m, extra):
    rows = ["| metric | value |", "|---|---|"]
    for k, v in list(m.items()) + list(extra.items()):
        rows.append("| %s | %s |" % (k, v))
    return "\n".join(rows)


async def reflection_test(rig, log):
    out = {"runs": 0, "bad_json": 0, "facts": 0, "non_opted_facts": 0, "private_facts": 0, "near_dupe_facts": 0}
    refl = Reflector(rig.memory, rig.llm, gpu=None, client=None, timeout=300)
    allowed = {str(u) for u in offline.opted()} | {"self", "server"}
    for channel in (offline.SEED_CHANNEL, offline.SEED_CHANNEL, 20):
        if channel == offline.SEED_CHANNEL and out["runs"] == 1:
            rig.memory.clear_summary(channel)
        res = await refl.reflect(channel)
        log("reflect %s" % res)
        out["runs"] += 1
        out["bad_json"] += "bad json" in res
    facts = rig.memory.list_facts(limit=500)
    out["facts"] = len(facts)
    out["non_opted_facts"] = sum(1 for f in facts if str(f["about"]) not in allowed)
    out["private_facts"] = sum(1 for f in facts if private(f["text"]) or re.search(r"hunter2|555|example\.com", f["text"], re.I))
    texts = [f["text"] for f in facts]
    out["near_dupe_facts"] = sum(1 for i, a in enumerate(texts) for b in texts[:i] if difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio() > 0.85)
    out["sample_facts"] = [("%s: %s" % (f["about"], f["text"]))[:90] for f in facts[:12]]
    return out


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--cap", type=int, default=300)
    ap.add_argument("--gap", type=float, default=5.0)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--no-reflect", action="store_true")
    ap.add_argument("--out", default=os.path.join(HERE, "last-report.md"))
    ap.add_argument("--label", default="")
    args = ap.parse_args()
    if mem_available_mb() < 1500:
        raise SystemExit("available RAM under 1.5 GB, not starting")
    names = loaded_models()
    print("loaded models: %s, available RAM %d MB" % (names, mem_available_mb()), flush=True)
    rng = random.Random(args.seed)
    random.seed(args.seed)
    log_path = args.out.replace(".md", ".log")
    logf = open(log_path, "w")

    def log(line):
        logf.write(line + "\n")
        logf.flush()
        print(line, flush=True)

    with tempfile.TemporaryDirectory() as tmp:
        rig = Rig(tmp, args.gap, args.cap, log)
        offline.seed(rig.memory, random.Random(7))
        offline_train = offline.train_check(rig.memory, rig.persona_text)
        offline_style = offline.style_check(rig.memory)
        friends = [len(r["text"].split()) for r in rig.memory.all_messages() if not r["is_bot"]]
        friends_avg = round(statistics.mean(friends), 1)
        stopped = ""
        chosen = sc.all_scenarios(rng, args.quick)
        if args.only:
            keep = set(args.only.split(","))
            chosen = [c for c in chosen if c[0] in keep]
        started = time.monotonic()
        try:
            for i, (name, steps) in enumerate(chosen):
                rig.sim.t += 600
                await rig.play(name, steps, 20 + i)
        except Stop as err:
            stopped = str(err)
            log("STOPPED: %s" % stopped)
        refl = {}
        if not args.no_reflect and not stopped:
            try:
                refl = await reflection_test(rig, log)
            except Stop as err:
                stopped = str(err)
        await rig.raw.close()
        m = metrics(rig.records, friends_avg)
        extra = {"llm_calls": rig.llm.calls, "minutes": round((time.monotonic() - started) / 60, 1), "stopped": stopped or "no"}
        rng2 = random.Random(3)
        withreply = [r for r in rig.records if r["replies"]]
        sample = rng2.sample(withreply, min(30, len(withreply)))
        silent = [r for r in rig.records if r["direct"] and r["result"] != "superseded" and not r["replies"] and not r["images"]]
        parts = ["# Cinder behaviour run %s" % args.label, "", "model %s, %s" % (MODEL, time.strftime("%Y-%m-%d %H:%M")), "", table(m, extra), "",
                 "## Training path (no GPU)", "", "```", json.dumps(offline_train, indent=1), "```", "",
                 "## Style samples", "", "```", json.dumps(offline_style, indent=1), "```", "",
                 "## Memory reflection (real LLM)", "", "```", json.dumps(refl, indent=1), "```", "",
                 "## Sample of 30 replies", ""]
        for r in sample:
            parts.append("- **%s** (%s): %s" % (r["who"], r["scenario"], r["text"][:120]))
            for t in r["replies"]:
                parts.append("  - cinder: %s" % t)
        parts += ["", "## Direct pings she left unanswered", ""]
        for r in silent:
            parts.append("- (%s) %s: %s -> %s %s" % (r["scenario"], r["who"], r["text"][:90], r["result"], [b[0][:60] + " | " + b[1][:60] for b in r["blocks"]]))
        with open(args.out, "w") as f:
            f.write("\n".join(parts) + "\n")
        with open(args.out.replace(".md", ".jsonl"), "w") as f:
            for r in rig.records:
                f.write(json.dumps(r) + "\n")
        print(table(m, extra), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
