import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent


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


def load(env_path=None, environ=None):
    merged = dict(read_env_file(env_path or ROOT / "cinder.env"))
    merged.update(os.environ if environ is None else environ)
    return Config(
        discord_token=merged.get("DISCORD_TOKEN", ""),
        deepseek_api_key=merged.get("DEEPSEEK_API_KEY", ""),
        ollama_url=merged.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"),
        local_model=merged.get("LOCAL_MODEL", "qwen3:8b"),
        allowed_guild_id=to_int(merged.get("ALLOWED_GUILD_ID")),
        owner_id=to_int(merged.get("OWNER_ID")),
        image_url=merged.get("IMAGE_URL", "http://127.0.0.1:7870").rstrip("/"),
        whisper_url=merged.get("WHISPER_URL", "http://127.0.0.1:7871").rstrip("/"),
        tts_url=merged.get("TTS_URL", "http://127.0.0.1:7872").rstrip("/"),
        ping_hours=to_hours(merged.get("PING_HOURS")),
        screen_display=merged.get("SCREEN_DISPLAY") or merged.get("DESKTOP_DISPLAY") or ":2",
        screen_xauth=merged.get("SCREEN_XAUTH") or merged.get("DESKTOP_XAUTH", ""),
        desktop_display=merged.get("DESKTOP_DISPLAY") or ":2",
        desktop_xauth=merged.get("DESKTOP_XAUTH", ""),
        desktop_apps=merged.get("DESKTOP_APPS") or str(ROOT / "desktop_apps.json"),
        barge_ms=to_int(merged.get("BARGE_MS"), 900),
        web_key=merged.get("WEB_KEY", ""),
        web_port=to_int(merged.get("WEB_PORT"), 8088),
        web_bind=merged.get("WEB_BIND", "127.0.0.1") or "127.0.0.1",
        base_path=merged.get("BASE_PATH", "/cinder"),
        vision_model=merged.get("VISION_MODEL", "qwen2.5vl:3b").strip(),
    )
