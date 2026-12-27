import os
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))


def add_toml(environ):
    try:
        import config
        env, wrong, _ = config.merge({}, environ)
        env, _ = config.tidy(env)
    except (ImportError, AttributeError):
        return
    for line in wrong:
        print(line, flush=True)
    for name in env:
        if not environ.get(name, "").strip():
            environ[name] = env[name]


add_toml(os.environ)


def setting(name, default=""):
    return os.environ.get(name, "").strip() or default


def number(name, default):
    try:
        return float(setting(name, default))
    except ValueError:
        print("%s should be a number, using %s" % (name, default), flush=True)
        return float(default)


def has_gpu():
    try:
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def whisper_device(gpu=has_gpu):
    device = setting("WHISPER_DEVICE", "auto").lower()
    if device not in ("cuda", "cpu"):
        device = "cuda" if gpu() else "cpu"
    return device, setting("WHISPER_COMPUTE", "int8_float16" if device == "cuda" else "int8")
