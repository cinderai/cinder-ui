import os
from pathlib import Path

NAME = "look"
TRIGGER = "cinderlook"


def path():
    return Path(os.environ.get("LOOK_LORA") or "/srv/cinder/loras/cinder_look.safetensors")


def scale(tier="sfw"):
    try:
        return float(os.environ.get("LOOK_LORA_SCALE") or 0.8)
    except ValueError:
        return 0.8


def tiers():
    return {t.strip() for t in os.environ.get("LOOK_LORA_TIERS", "sfw").split(",") if t.strip()}


def ready(tier):
    return tier in tiers() and scale(tier) > 0 and path().is_file()


def tag(look, tier):
    return TRIGGER + ", " + look if ready(tier) else look


def attached(pipe):
    try:
        found = pipe.get_list_adapters()
    except Exception:
        return False
    return any(NAME in names for names in found.values())


def apply(pipe, tier, self_portrait):
    want = bool(self_portrait) and ready(tier)
    have = attached(pipe)
    if want and not have:
        try:
            pipe.load_lora_weights(str(path()), adapter_name=NAME)
        except Exception as e:
            print("look lora failed to load: %s" % e, flush=True)
            return False
        have = True
    if not have:
        return False
    if want:
        pipe.enable_lora()
        pipe.set_adapters([NAME], [scale(tier)])
    else:
        pipe.disable_lora()
    return want
