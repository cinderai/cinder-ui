import difflib
import json
import math
import os
import re
import shutil
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
EXIT_CODE = 78
SWITCH = {"1": "1", "on": "1", "true": "1", "yes": "1", "0": "0", "off": "0", "false": "0", "no": "0"}
CHOICES = {"IMAGE_OFFLOAD": ("on", "off", "full", "1", "0"), "WHISPER_DEVICE": ("auto", "cuda", "cpu"), "TRAIN_PROMOTE": ("merge", "adapter")}
FLAGS = {"IMAGE_NEGATIVE"}
EMPTY_COUNTS = {"VISION_MODEL", "BASE_PATH", "TRAIN_LLAMA_DIR", "WHISPER_HOTWORDS", "LOOK_LORA_TIERS"}


def read_env_file(path):
    values = {}
    p = Path(path)
    if not p.exists():
        return values
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        values[key.strip()] = val.strip().strip('"').strip("'")
    return values


def rules():
    path = ROOT / "settings.json"
    return json.loads(path.read_text()) if path.exists() else {}


def env_only(name):
    return secret(name) or name in ("CINDER_ROOT", "CINDER_CONFIG")


def flat(table):
    for key, value in table.items():
        if isinstance(value, dict):
            yield from flat(value)
        else:
            yield key, value


def one(value):
    if isinstance(value, bool):
        return "on" if value else "off"
    return str(value) if isinstance(value, (str, int, float)) else None


def read_toml(path):
    values, wrong = {}, []
    try:
        table = tomllib.loads(Path(path).read_text())
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as err:
        return values, ["isn't written right: %s. Words need quotes, like bot_name = \"Luna\"" % err]
    except OSError as err:
        return values, ["can't be read: %s" % err]
    for key, value in flat(table):
        parts = [one(v) for v in value] if isinstance(value, list) else [one(value)]
        if None in parts:
            wrong.append(key + " should be text, a number, true or false, or a list of those")
        elif key.upper() in values:
            wrong.append(key + " is in there twice")
        else:
            values[key.upper()] = ",".join(parts)
    return values, wrong


def find_toml(env, env_path=None):
    here = Path(env_path or ROOT / "cinder.env").resolve().parent
    if env.get("CINDER_CONFIG"):
        return here / env["CINDER_CONFIG"]
    beside = here / "cinder.toml"
    if not beside.exists() and env.get("CINDER_ROOT"):
        return Path(env["CINDER_ROOT"]) / "cinder.toml"
    return beside


def merge(in_file, environ, env_path=None):
    env = {**in_file, **environ}
    path = find_toml(env, env_path)
    if not path.exists():
        return env, ["CINDER_CONFIG points at %s, but that file isn't there" % path] if env.get("CINDER_CONFIG") else [], []
    values, wrong = read_toml(path)
    wrong = ["%s: %s" % (path, w) for w in wrong]
    notes, known = [], defaults()
    for name, value in values.items():
        above = env.get(name)
        if env_only(name):
            wrong.append("%s belongs in cinder.env, take it out of %s" % (name, path))
        elif name not in known:
            near = difflib.get_close_matches(name, known, 1, 0.85)
            wrong.append("%s in %s isn't a setting%s" % (name.lower(), path, ", did you mean %s?" % near[0].lower() if near else ""))
        elif above is not None and (above.strip() or name in EMPTY_COUNTS):
            if above.strip() != value.strip():
                where = "environment" if name in environ else "cinder.env"
                notes.append("%s is set in %s and in the %s, the %s wins" % (name, path, where, where))
        else:
            env[name] = value
    return env, wrong, notes


def broken(kind, value):
    if kind == "switch":
        return None if value.lower() in SWITCH else "should be on or off"
    if "|" in kind:
        return None if value.lower() in kind.split("|") else "should be one of " + ", ".join(kind.split("|"))
    if ".." in kind:
        whole = kind.startswith("int ")
        low, high = kind.removeprefix("int ").split("..")
        if not is_number(value) or whole and float(value) % 1:
            return "should be a whole number" if whole else "should be a number"
        return None if float(low) <= float(value) <= float(high) else "should be between %s and %s" % (low, high)
    if kind == "ids":
        bad = [x.strip() for x in value.split(",") if x.strip() and not re.fullmatch(r"[0-9]+", x.strip())]
        return "should be ids separated by commas, %s isn't one" % bad[0] if bad else None
    if kind == "duration":
        return None if re.fullmatch(r"-1|([0-9]+[smh])+", value) else "should be a time like 30m or 2h, or -1"
    return None


def to_int(val, default=0):
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


@dataclass
class Config:
    discord_token: str = ""
    deepseek_api_key: str = ""
    ollama_url: str = "http://127.0.0.1:11434"
    local_model: str = "qwen3:8b"
    allowed_guild_id: int = 0
    owner_id: int = 0
    image_url: str = "http://127.0.0.1:7870"
    whisper_url: str = "http://127.0.0.1:7871"
    tts_url: str = "http://127.0.0.1:7872"
    db_path: str = str(ROOT / "data" / "cinder.db")
    persona_path: str = str(ROOT / "persona.md")
    cooldown_seconds: float = 45.0
    max_rounds: int = 6
    context_messages: int = 100
    vram_budget_mb: int = 16000
    ping_hours: float = 2.0
    screen_display: str = ":2"
    desktop_display: str = ":2"
    desktop_xauth: str = ""
    desktop_on: bool = True
    desktop_apps: str = str(ROOT / "desktop_apps.json")
    screen_xauth: str = ""
    barge_ms: int = 900
    web_key: str = ""
    web_port: int = 8088
    web_bind: str = "127.0.0.1"
    base_path: str = "/cinder"
    vision_model: str = "qwen2.5vl:3b"


def to_hours(val, default=2.0):
    try:
        hours = float(val)
    except (TypeError, ValueError):
        return default
    return hours if hours > 0 else default


def to_number(val, default):
    return float(val) if val and is_number(val) else default


def load(env_path=None, environ=None):
    merged, _, _ = merge(read_env_file(env_path or ROOT / "cinder.env"), os.environ if environ is None else environ, env_path)
    return Config(
        discord_token=merged.get("DISCORD_TOKEN", ""),
        deepseek_api_key=merged.get("DEEPSEEK_API_KEY", ""),
        ollama_url=(merged.get("OLLAMA_URL") or "http://127.0.0.1:11434").rstrip("/"),
        local_model=merged.get("LOCAL_MODEL") or "qwen3:8b",
        allowed_guild_id=to_int(merged.get("ALLOWED_GUILD_ID")),
        owner_id=to_int(merged.get("OWNER_ID")),
        image_url=(merged.get("IMAGE_URL") or "http://127.0.0.1:7870").rstrip("/"),
        whisper_url=(merged.get("WHISPER_URL") or "http://127.0.0.1:7871").rstrip("/"),
        tts_url=(merged.get("TTS_URL") or "http://127.0.0.1:7872").rstrip("/"),
        ping_hours=to_hours(merged.get("PING_HOURS")),
        cooldown_seconds=to_number(merged.get("REPLY_COOLDOWN"), 45.0),
        max_rounds=int(to_number(merged.get("TOOL_ROUNDS"), 6)),
        context_messages=int(to_number(merged.get("CONTEXT_MESSAGES"), 100)),
        vram_budget_mb=int(to_number(merged.get("VRAM_BUDGET_MB"), 16000)),
        persona_path=str(ROOT / (merged.get("PERSONA_FILE") or "persona.md")),
        screen_display=merged.get("SCREEN_DISPLAY") or merged.get("DESKTOP_DISPLAY") or ":2",
        screen_xauth=merged.get("SCREEN_XAUTH") or merged.get("DESKTOP_XAUTH", ""),
        desktop_display=merged.get("DESKTOP_DISPLAY") or ":2",
        desktop_on=SWITCH.get(merged.get("CINDER_DESKTOP", "").strip().lower()) != "0",
        desktop_xauth=merged.get("DESKTOP_XAUTH", ""),
        desktop_apps=merged.get("DESKTOP_APPS") or str(ROOT / "desktop_apps.json"),
        barge_ms=to_int(merged.get("BARGE_MS"), 900),
        web_key=merged.get("WEB_KEY", ""),
        web_port=to_int(merged.get("WEB_PORT"), 8088),
        web_bind=merged.get("WEB_BIND", "127.0.0.1") or "127.0.0.1",
        base_path=merged.get("BASE_PATH", "/cinder"),
        vision_model=merged.get("VISION_MODEL", "qwen2.5vl:3b").strip(),
    )


def defaults(path=None):
    found = {}
    path = Path(path or ROOT / "cinder.env.example")
    for line in path.read_text().splitlines() if path.exists() else ():
        hit = re.match(r"#?([A-Z][A-Z0-9_]*)=(.*)$", line)
        if hit:
            found[hit[1]] = hit[2]
    return found


def secret(name):
    return name.endswith(("_TOKEN", "_KEY", "_SECRET"))


def is_number(text):
    try:
        return math.isfinite(float(text))
    except ValueError:
        return False


def tidy(values):
    clean, notes, checked = dict(values), [], rules()
    for name, default in defaults().items():
        if name not in values:
            continue
        value = values[name].strip()
        why = None
        if not value:
            if name not in EMPTY_COUNTS:
                del clean[name]
        elif name in checked:
            clean[name] = SWITCH.get(value.lower(), value) if checked[name] == "switch" else value
            why = broken(checked[name], value)
        elif name in CHOICES:
            clean[name] = value.lower()
            if value.lower() not in CHOICES[name]:
                why = "should be one of " + ", ".join(CHOICES[name])
        elif default in ("on", "off") or name in FLAGS:
            clean[name] = SWITCH.get(value.lower())
            if clean[name] is None:
                why = "should be on or off"
        elif is_number(default) and not is_number(value):
            why = "should be a number"
        if why:
            del clean[name]
            notes.append("%s %s, using the default (%s). Comments need a line of their own" % (name, why, default or "empty"))
    return clean, notes


def apply(env_path=None, environ=None):
    environ = os.environ if environ is None else environ
    in_file = read_env_file(env_path or ROOT / "cinder.env")
    env, wrong, _ = merge(in_file, environ, env_path)
    for line in wrong:
        print("fix   " + line, file=sys.stderr, flush=True)
    clean, _ = tidy(env)
    for name in {**defaults(), **in_file}:
        if name not in clean:
            environ.pop(name, None)
        elif name in environ or not secret(name):
            environ[name] = clean[name]


def plain(url):
    parts = urlsplit(url)
    host = parts.netloc.rpartition("@")[2]
    return "%s://%s%s" % (parts.scheme, host, parts.path.rstrip("/"))


def is_url(url):
    try:
        parts = urlsplit(url.strip())
        return parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False


def bot_problems(env):
    token = env.get("DISCORD_TOKEN", "").strip()
    if not token:
        yield "DISCORD_TOKEN is empty. Get one at https://discord.com/developers/applications (your app, Bot, Reset Token) and put it in cinder.env"
    elif token.count(".") != 2 or re.search(r"\s", token):
        yield "DISCORD_TOKEN doesn't look like a bot token, it has three parts with dots between them. Copy it again from the Bot page, not the client secret"
    for name, who in (("ALLOWED_GUILD_ID", "your server and pick Copy Server ID"), ("OWNER_ID", "your own name and pick Copy User ID")):
        value = env.get(name, "").strip()
        if not value and name == "OWNER_ID":
            continue
        if not value:
            yield "%s is empty. Turn on Developer Mode in Discord, right click %s" % (name, who)
        elif not re.fullmatch(r"[0-9]+", value) or not int(value):
            yield "%s has to be a number, not a name. Turn on Developer Mode in Discord, right click %s" % (name, who)


def cuda():
    try:
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return shutil.which("nvidia-smi") is not None


def features(env, gpu):
    hosted = {part: env.get(part + "_PROVIDER", "").strip().lower() for part in ("LLM", "WHISPER", "TTS", "IMAGE")}
    local = {part: name in ("", "local", "ollama") for part, name in hosted.items()}
    c = load("/nonexistent/cinder.env", env)
    yield "chat", True, "Ollama at %s, model %s" % (plain(c.ollama_url), c.local_model) if local["LLM"] else "%s, checked by cinder config check" % hosted["LLM"]
    yield "vision", bool(c.vision_model), c.vision_model or "VISION_MODEL is empty"
    device = env.get("WHISPER_DEVICE") or "auto"
    device = ("cuda" if gpu else "cpu") if device == "auto" else device
    yield "hearing", local["WHISPER"], "model %s on %s" % (env.get("WHISPER_MODEL") or "small", device) if local["WHISPER"] else "not local, %s does it" % hosted["WHISPER"]
    voice = Path(env.get("PIPER_DIR") or "/srv/cinder/piper") / ((env.get("TTS_VOICE") or "en_GB-jenny_dioco-medium") + ".onnx")
    yield "speaking", local["TTS"] and voice.is_file(), "not local, %s does it" % hosted["TTS"] if not local["TTS"] else str(voice) if voice.is_file() else "%s isn't there" % voice
    checkpoint = env.get("IMAGE_CHECKPOINT", "")
    why = "not local, %s does it" % hosted["IMAGE"] if not local["IMAGE"] else "IMAGE_CHECKPOINT is empty" if not checkpoint else "%s isn't there" % checkpoint if not Path(checkpoint).is_file() else "no NVIDIA GPU found" if not gpu else ""
    yield "pictures", not why, why or checkpoint
    yield "desktop", c.desktop_on, "display " + c.desktop_display if c.desktop_on else "CINDER_DESKTOP is off"
    yield "dashboard", bool(c.web_key), "%s:%s%s" % (c.web_bind, c.web_port, c.base_path) if c.web_key else "WEB_KEY is empty"
    base = env.get("TRAIN_BASE_PATH", "")
    why = "only works with a local chat model" if not local["LLM"] else "TRAIN_BASE_PATH is empty" if not base else "%s has no config.json" % base if not (Path(base) / "config.json").is_file() else ""
    yield "training", not why, why or base


def check(env_path=None, environ=None, bot=True, gpu=None):
    path = Path(env_path or ROOT / "cinder.env")
    in_file = read_env_file(path)
    env, wrong, twice = merge(in_file, os.environ if environ is None else environ, env_path)
    env, notes = tidy(env)
    notes += twice
    fixes = (list(bot_problems(env)) if bot else []) + wrong
    strict = tuple(name + " " for name in rules())
    fixes += [n.partition(", using the default")[0] for n in notes if n.startswith(strict) and ", using the default" in n]
    notes = [n for n in notes if not (n.startswith(strict) and ", using the default" in n)]
    if bot and not env.get("OWNER_ID"):
        notes.append("OWNER_ID is empty, so she takes whoever made the Discord app as her owner. Right click your own name in Discord and pick Copy User ID")
    known = defaults()
    for name in ("OLLAMA_URL", "WHISPER_URL", "TTS_URL", "IMAGE_URL"):
        if name in env and not is_url(env[name]):
            fixes.append("%s has to be a full address like %s" % (name, getattr(Config, name.lower())))
            del env[name]
    for name in in_file:
        if name.startswith("export "):
            notes.append("take the word export off the %s line, it's ignored like this" % name[7:])
        elif name not in known:
            near = difflib.get_close_matches(name, known, 1, 0.85)
            if near:
                notes.append("%s isn't a setting, did you mean %s?" % (name, near[0]))
    lines = ["settings file: %s (%s)" % (path, "%d values set" % sum(bool(v) for v in in_file.values()) if path.exists() else "not there, copy cinder.env.example to it"), ""]
    lines += ["  fix   " + f for f in fixes] + ["  note  " + n for n in notes] or ["no problems found"]
    lines += ["", "features:"]
    lines += ["  %-5s%-12s%s" % ("on" if on else "off", name, why) for name, on, why in features(env, cuda() if gpu is None else gpu)]
    text = "\n".join(lines)
    for name, value in env.items():
        if secret(name) and len(value) >= 6:
            text = text.replace(value, "[hidden]")
    return not fixes, text


def main(args):
    env_path = None
    if "--env" in args[:-1]:
        at = args.index("--env")
        env_path = args[at + 1]
        args = args[:at] + args[at + 2:]
    if "--check" not in args or set(args) - {"--check", "--services"}:
        print("usage: python config.py --check [--services] [--env path/to/cinder.env]", file=sys.stderr)
        return 2
    ok, text = check(env_path, environ={} if env_path else None, bot="--services" not in args)
    print(text)
    return 0 if ok else EXIT_CODE


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
