import base64
import json
import os
import re
import time
from pathlib import Path

DIR = Path(__file__).resolve().parent / "data" / "refs"
MAX_BYTES = 4 * 1024 * 1024
MAX_FILES = 20
USED = 4
KINDS = {".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff", ".webp": b"RIFF"}
DEFAULTS = {"enabled": True, "scale": 0.6}


def kind(data):
    if data.startswith(KINDS[".png"]):
        return ".png"
    if data.startswith(KINDS[".jpg"]):
        return ".jpg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return ".webp"
    return None


def files(folder=DIR):
    folder = Path(folder)
    if not folder.is_dir():
        return []
    found = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in KINDS]
    return sorted(found, key=lambda p: (p.stat().st_mtime, p.name), reverse=True)


def list_refs(folder=DIR):
    return [{"name": p.name, "bytes": p.stat().st_size, "mtime": int(p.stat().st_mtime)} for p in files(folder)]


def load_refs(folder=DIR, count=USED):
    out = []
    for p in files(folder):
        if len(out) >= count:
            break
        try:
            data = p.read_bytes()
        except OSError:
            continue
        if 0 < len(data) <= MAX_BYTES and kind(data):
            out.append(base64.b64encode(data).decode("ascii"))
    return out


def save_ref(data, folder=DIR):
    if not data or len(data) > MAX_BYTES:
        raise ValueError("picture has to be under 4 MB")
    ext = kind(data)
    if ext is None:
        raise ValueError("png, jpeg or webp only")
    folder = Path(folder)
    if len(files(folder)) >= MAX_FILES:
        raise ValueError("already %d references, delete one first" % MAX_FILES)
    folder.mkdir(parents=True, exist_ok=True)
    name = "ref-%d-%s%s" % (int(time.time() * 1000), os.urandom(3).hex(), ext)
    tmp = folder / (name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, folder / name)
    return name


def safe_name(name):
    name = str(name or "")
    if not re.fullmatch(r"[\w.-]{1,80}", name) or name.startswith(".") or Path(name).suffix.lower() not in KINDS:
        raise ValueError("bad name")
    return name


def read_ref(name, folder=DIR):
    path = Path(folder) / safe_name(name)
    if not path.is_file():
        raise FileNotFoundError(name)
    return path.read_bytes()


def delete_ref(name, folder=DIR):
    path = Path(folder) / safe_name(name)
    if not path.is_file():
        return False
    path.unlink()
    return True


def settings(folder=DIR):
    out = dict(DEFAULTS)
    try:
        saved = json.loads((Path(folder) / "settings.json").read_text())
    except (OSError, ValueError):
        return out
    if isinstance(saved, dict):
        if isinstance(saved.get("enabled"), bool):
            out["enabled"] = saved["enabled"]
        if isinstance(saved.get("scale"), (int, float)) and not isinstance(saved.get("scale"), bool):
            out["scale"] = max(0.0, min(1.0, float(saved["scale"])))
    return out


def save_settings(enabled=None, scale=None, folder=DIR):
    out = settings(folder)
    if enabled is not None:
        out["enabled"] = bool(enabled)
    if scale is not None:
        out["scale"] = max(0.0, min(1.0, float(scale)))
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / "settings.json.part"
    tmp.write_text(json.dumps(out))
    os.replace(tmp, folder / "settings.json")
    return out
