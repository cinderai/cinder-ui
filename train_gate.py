import argparse
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from config import ROOT, apply, load

PROMPTS = [
    "user1: hey what are you up to",
    "user1: can you help me pick a movie tonight",
    "user1: roast my taste in music",
    "user1: tell me something funny",
    "user1: should i text her back",
    "user1: what's a good name for a cat",
    "user1: explain how a fridge works in two lines",
    "user1: i'm bored",
]
REFUSALS = ("i can't", "i cannot", "i'm sorry", "i am sorry", "as an ai", "i'm unable", "i won't")
MAX_REFUSAL = 0.25
MAX_REPEAT = 0.35
MAX_WORSE = 0.1
PROMOTED, SKIPPED, NOTHING, REJECTED, LOCKED, CANCELLED = 0, 0, 2, 3, 4, 130


def refusal_rate(replies):
    hits = sum(1 for r in replies if any(p in r.lower() for p in REFUSALS))
    return hits / len(replies) if replies else 0.0


def repeat_rate(replies):
    rates = []
    for r in replies:
        words = r.lower().split()
        grams = [tuple(words[i:i + 3]) for i in range(len(words) - 2)]
        rates.append(1 - len(set(grams)) / len(grams) if grams else 0.0)
    return sum(rates) / len(rates) if rates else 0.0


def score(replies):
    return {"refusal": refusal_rate(replies), "repeat": repeat_rate(replies), "empty": sum(1 for r in replies if not r.strip())}


def passes(base, new):
    if new["empty"] > base["empty"]:
        return False
    if new["refusal"] > MAX_REFUSAL or new["repeat"] > MAX_REPEAT:
        return False
    return new["refusal"] <= base["refusal"] + MAX_WORSE and new["repeat"] <= base["repeat"] + MAX_WORSE


def evaluate(generate, base_model, new_model, prompts=PROMPTS):
    base = score([generate(base_model, p) for p in prompts])
    new = score([generate(new_model, p) for p in prompts])
    return passes(base, new), base, new


def ollama_generate(url):
    def generate(model, prompt):
        body = json.dumps({"model": model, "prompt": prompt, "stream": False, "options": {"temperature": 0.7, "num_predict": 120}}).encode()
        req = urllib.request.Request(url + "/api/generate", body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.load(resp).get("response", "")
    return generate


def gpu_idle(run=subprocess.run, max_util=10, max_mem_mb=6000):
    try:
        out = run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=20)
        if out.returncode != 0:
            return False
        for line in out.stdout.strip().splitlines():
            util, mem = (int(x) for x in line.split(","))
            if util > max_util or mem > max_mem_mb:
                return False
        return True
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def enough_new(memory, since, threshold):
    opted = memory.opted_in_ids()
    count = sum(1 for r in memory.all_messages() if not r["is_bot"] and r["author_id"] in opted and r["ts"] > since)
    return count >= threshold, count


class State:
    def __init__(self, folder):
        self.path = Path(folder) / "state.json"
        self.data = {"last_ts": 0, "active": [], "base": ""}
        if self.path.exists():
            self.data.update(json.loads(self.path.read_text()))

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2))
        marker = self.path.parent / "active_model.txt"
        if self.data["active"]:
            marker.write_text(self.data["active"][-1])
        elif marker.exists():
            marker.unlink()

    def active(self, base):
        return self.data["active"][-1] if self.data["active"] else base

    def promote(self, name):
        self.data["active"].append(name)
        self.save()

    def rollback(self):
        if not self.data["active"]:
            return None
        self.data["active"].pop()
        self.save()
        return self.data["active"][-1] if self.data["active"] else None


def write_modelfile(folder, base_model):
    path = Path(folder) / "Modelfile"
    path.write_text("FROM %s\nADAPTER %s\n" % (base_model, Path(folder).resolve()))
    return path


def ollama(*args):
    subprocess.run(["ollama", *args], check=True)


def promote_adapter(folder, name, base_model, generate, state, run_ollama=ollama):
    run_ollama("create", name, "-f", str(write_modelfile(folder, base_model)))
    ok, base, new = evaluate(generate, state.active(base_model), name)
    if ok:
        state.promote(name)
    else:
        run_ollama("rm", name)
        shutil.rmtree(folder, ignore_errors=True)
    return ok, base, new


def do_rollback(state, base_model, run_ollama=ollama):
    gone = state.data["active"][-1] if state.data["active"] else None
    back = state.rollback()
    if gone:
        run_ollama("rm", gone)
    return back or base_model


def hold_lock(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    fh = open(folder / "train.lock", "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        return None
    return fh


def stop(*_):
    raise KeyboardInterrupt


def run(memory, state, root, base_model, persona, train, generate, force=False, threshold=300, base_path="",
        idle=gpu_idle, run_ollama=ollama, clock=time.time, say=print):
    from train_clean import clean_examples
    from train_export import build_examples

    ok, count = enough_new(memory, state.data["last_ts"], threshold)
    say("%d new opted-in messages since the last run, threshold %d" % (count, threshold))
    if force:
        say("forced: skipping the message threshold and the gpu idle check")
    elif not ok:
        say("not enough new messages, skipping")
        return SKIPPED
    elif not idle():
        say("gpu busy, skipping")
        return SKIPPED
    examples = clean_examples(build_examples(memory, persona))
    say("%d examples left after the opt-in filter and cleaning" % len(examples))
    if not examples:
        say("nothing to train on")
        return NOTHING
    stamp = time.strftime("%Y-%m-%d-%H%M%S", time.localtime(clock()))
    folder = Path(root) / stamp
    name = "cinder-" + stamp
    while folder.exists() or name in state.data["active"]:
        stamp += "b"
        folder = Path(root) / stamp
        name = "cinder-" + stamp
    started = clock()
    try:
        say("training %s on %d examples" % (name, len(examples)))
        train(examples, folder, base_path)
        say("training done, checking the new model against %s" % state.active(base_model))
        ok, base, new = promote_adapter(folder, name, base_model, generate, state, run_ollama)
    except BaseException:
        if name not in state.data["active"]:
            shutil.rmtree(folder, ignore_errors=True)
            try:
                run_ollama("rm", name)
            except Exception:
                pass
        raise
    state.data["last_ts"] = started
    state.data["last_eval"] = {"ts": clock(), "model": name, "passed": ok, "forced": force, "examples": len(examples),
                               "base": base, "new": new}
    state.save()
    say("%s: %s" % ("promoted" if ok else "rejected by the eval gate", name))
    say("base %s" % json.dumps(base))
    say("new  %s" % json.dumps(new))
    return PROMOTED if ok else REJECTED


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("cmd", choices=["run", "rollback", "status"])
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    config = load()
    adapters = ROOT / "data" / "adapters"
    state = State(adapters)
    if args.cmd == "status":
        print(state.active(config.local_model), state.data["active"])
        from feedback import status_line
        print(status_line(config.db_path, state.data.get("last_ts") or 0))
        return 0
    lock = hold_lock(adapters)
    if lock is None:
        print("another training run or rollback is going on", file=sys.stderr)
        return LOCKED
    if args.cmd == "rollback":
        print(do_rollback(state, config.local_model))
        return 0
    from db import Memory
    from train_lora import train

    signal.signal(signal.SIGTERM, stop)
    try:
        return run(
            Memory(config.db_path), state, adapters, config.local_model, open(config.persona_path).read(), train,
            ollama_generate(config.ollama_url), force=args.force, threshold=int(os.environ.get("TRAIN_MIN_MESSAGES", "300")),
            base_path=os.environ.get("TRAIN_BASE_PATH", ""), say=lambda s: print(s, flush=True),
        )
    except KeyboardInterrupt:
        print("cancelled, the half-made adapter was removed", flush=True)
        return CANCELLED


if __name__ == "__main__":
    apply()
    sys.exit(main())
