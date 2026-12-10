import asyncio
import base64
import io
import json
import threading
import time
from contextlib import contextmanager
from pathlib import Path
import os
import re
from typing import List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from lazy_model import LazyModel
import lora

CHECKPOINT = os.environ.get("IMAGE_CHECKPOINT", "")
IDLE = float(os.environ.get("IMAGE_IDLE_SECONDS", "180"))
OFFLOAD = os.environ.get("IMAGE_OFFLOAD", "1").strip().lower()
BASE = "stabilityai/stable-diffusion-xl-base-1.0"
ADAPTER_REPO = "h94/IP-Adapter"
ADAPTER_DIR = "sdxl_models"
ADAPTER_FILE = "ip-adapter-plus_sdxl_vit-h.safetensors"
ENCODER_DIR = "models/image_encoder"
MAX_REFS = 4
MAX_REF_BYTES = 4 * 1024 * 1024
REF_SIDE = 512
REF_KINDS = {"PNG", "JPEG", "WEBP"}
MAX_PIXELS = 1024 * 1216
REF_FREE_MB = int(os.environ.get("IMAGE_REF_FREE_MB", "2500"))
TIMES = os.environ.get("IMAGE_LOAD_TIMES", "/srv/cinder/image_load_times.json")


class Progress:
    def __init__(self, times=TIMES, clock=time.monotonic):
        self.lock = threading.Lock()
        self.times = times
        self.clock = clock
        self.state = {"phase": "idle", "tier": None, "percent": 0, "step": 0, "steps": 0}
        self.began = None
        self.key = None
        self.total = 0
        self.done = 0
        self.guess = 0

    def last(self, key):
        try:
            return float(json.loads(Path(self.times).read_text()).get(key) or 0)
        except (OSError, ValueError, AttributeError, TypeError):
            return 0

    def keep(self, key, seconds):
        try:
            path = Path(self.times)
            try:
                old = json.loads(path.read_text())
            except (OSError, ValueError):
                old = {}
            old[key] = round(seconds, 1)
            path.write_text(json.dumps(old))
        except (OSError, TypeError):
            pass

    def start(self, phase, tier, steps=0, key=None):
        guess = self.last(key) if key else 0
        with self.lock:
            self.state = {"phase": phase, "tier": tier, "percent": 0, "step": 0, "steps": steps}
            self.began = self.clock()
            self.key = key
            self.total = self.done = 0
            self.guess = guess

    def plan(self, total):
        with self.lock:
            self.total, self.done = total, 0

    def add(self, n):
        with self.lock:
            self.done += n

    def step(self, i, steps):
        with self.lock:
            self.state.update(step=i, steps=steps, percent=min(97, int(i * 97 / max(1, steps))))

    def stop(self, ok=True):
        with self.lock:
            spent = self.clock() - self.began if self.began is not None else 0
            key = self.key if ok else None
            self.state = {"phase": "idle", "tier": self.state["tier"], "percent": 100 if ok else 0, "step": self.state["step"], "steps": self.state["steps"]}
            self.began = self.key = None
            self.total = self.done = 0
        if key:
            self.keep(key, spent)

    def snap(self):
        with self.lock:
            out = dict(self.state)
            spent = self.clock() - self.began if self.began is not None else 0
            if out["phase"] == "loading":
                if self.total:
                    out["percent"] = min(99, int(self.done * 100 / self.total))
                elif self.guess:
                    out["percent"] = min(99, int(spent * 100 / self.guess))
        out["elapsed"] = round(spent, 1)
        return out


prog = Progress()

def read_look():
    path = Path(os.environ.get("LOOK_FILE", Path(__file__).resolve().parent.parent / "look.txt"))
    if path.exists():
        return path.read_text().strip()
    return "1girl, cat girl, ash gray hair, black cat ears, black cat tail"


LOOK = read_look()
NEGATIVE = (
    "lowres, bad anatomy, bad hands, extra fingers, worst quality, low quality, "
    "jpeg artifacts, watermark, text, nsfw, nude, child, loli, "
    "signature, speech bubble, scribble, multiple views, extra limbs, deformed"
)
TIERS = {
    "sfw": {"cfg": 6.0, "steps": 28, "clip_skip": None, "scheduler": None},
}

MINOR = re.compile(
    r"\b(child|children|kid|kids|minor|minors|underage|under-age|toddler|infant|baby|"
    r"loli|lolicon|shota|shotacon|preteen|pre-teen|schoolgirl|schoolboy|"
    r"(?:[1-9]|1[0-7])[ -]?(?:yo|y/o|years? old|year-old))\b",
    re.I,
)
SEXUAL = re.compile(
    r"\b(nsfw|nude|nudes|naked|topless|nipples?|genitals?|pussy|penis|sex|sexual|sexy|"
    r"erotic|porn|porno|hentai|explicit|lewd|fellatio|cum|masturbat\w*|bondage|undressed)\b",
    re.I,
)


def blocked(prompt, negative=False):
    if re.search(r"\b(loli|lolicon|shota|shotacon)\b", prompt, re.I):
        return "no"
    if SEXUAL.search(prompt) and (not negative or MINOR.search(prompt)):
        return "no"
    return None


def clamp(value, low, high):
    return max(low, min(high, value))


def fit(width, height):
    width = clamp(width, 512, 1536)
    height = clamp(height, 512, 1536)
    if width * height > MAX_PIXELS:
        shrink = (MAX_PIXELS / (width * height)) ** 0.5
        width, height = int(width * shrink), int(height * shrink)
    return width // 8 * 8, height // 8 * 8


def bad_ref(why):
    return HTTPException(400, "bad ref: " + why)


def decode_refs(items):
    from PIL import Image

    if len(items) > MAX_REFS:
        raise bad_ref("max %d" % MAX_REFS)
    out = []
    for item in items:
        if not isinstance(item, str) or len(item) > MAX_REF_BYTES * 4 // 3 + 200:
            raise bad_ref("too big")
        if item.startswith("data:"):
            item = item.split(",", 1)[-1]
        try:
            raw = base64.b64decode(item, validate=True)
        except ValueError:
            raise bad_ref("not base64")
        if len(raw) > MAX_REF_BYTES:
            raise bad_ref("too big")
        try:
            img = Image.open(io.BytesIO(raw))
            if img.format not in REF_KINDS:
                raise ValueError(img.format)
            if img.width * img.height > 40_000_000:
                raise ValueError("huge")
            img = img.convert("RGB")
        except Exception:
            raise bad_ref("png, jpeg or webp only")
        img.thumbnail((REF_SIDE, REF_SIDE))
        out.append(img)
    return out


def split_tags(text):
    out, seen = [], set()
    for tag in re.split(r"\s*,\s*", text):
        tag = tag.strip()
        if tag and tag.lower() not in seen:
            seen.add(tag.lower())
            out.append(tag)
    return out


def tag_chunks(text, count, limit=75):
    chunks, cur, used = [], [], 0
    for tag in split_tags(text):
        size = count(tag) + 1
        if cur and used + size > limit:
            chunks.append(", ".join(cur))
            cur, used = [], 0
        cur.append(tag)
        used += size
    if cur:
        chunks.append(", ".join(cur))
    return chunks or [""]


class Gen(BaseModel):
    prompt: str
    negative: str = ""
    self_portrait: bool = False
    tier: str = "sfw"
    width: int = 832
    height: int = 1216
    steps: Optional[int] = None
    seed: Optional[int] = None
    refs: Optional[List[str]] = None
    ref_scale: Optional[float] = None


def offload(pipe):
    if OFFLOAD == "full":
        pipe.enable_model_cpu_offload()
    elif OFFLOAD not in ("0", "off", "no", "false"):
        pipe.unet.to("cuda")
        pipe.vae.to("cuda")
        for part in (pipe.text_encoder, pipe.text_encoder_2, getattr(pipe, "image_encoder", None)):
            if part is not None:
                part.to("cpu")
    else:
        pipe.to("cuda")
    return pipe


def weights(path, prefix, device):
    import torch
    from safetensors import safe_open

    out = {}
    with safe_open(path, "pt", device=device) as f:
        for k in f.keys():
            if k.startswith(prefix):
                t = f.get_tensor(k)
                prog.add(t.numel() * t.element_size())
                out[k] = t.to(torch.float16)
    return out


def sizes(path, prefixes):
    with open(path, "rb") as f:
        n = int.from_bytes(f.read(8), "little")
        head = json.loads(f.read(n))
    got = dict.fromkeys(prefixes, 0)
    for k, v in head.items():
        for p in prefixes:
            if k.startswith(p):
                got[p] += v["data_offsets"][1] - v["data_offsets"][0]
    return got


def build(path, local):
    import torch
    from diffusers import AutoencoderKL, EulerDiscreteScheduler, StableDiffusionXLPipeline, UNet2DConditionModel
    from diffusers.loaders.single_file_utils import create_diffusers_clip_model_from_ldm
    from transformers import CLIPTextModel, CLIPTextModelWithProjection, CLIPTokenizer

    dev = "cpu" if OFFLOAD == "full" else "cuda"
    half = torch.float16
    parts = {}
    size = sizes(path, ("model.diffusion_model.", "first_stage_model.", "conditioner."))
    prog.plan(2 * sum(size.values()))
    for name, cls, prefix in (("unet", UNet2DConditionModel, "model.diffusion_model."), ("vae", AutoencoderKL, "first_stage_model.")):
        parts[name] = cls.from_single_file(weights(path, prefix, dev), config=BASE, subfolder=name, torch_dtype=half, device=dev, local_files_only=local)
        prog.add(size[prefix])
    sd = weights(path, "conditioner.", "cpu")
    for name, cls in (("text_encoder", CLIPTextModel), ("text_encoder_2", CLIPTextModelWithProjection)):
        parts[name] = create_diffusers_clip_model_from_ldm(cls, sd, subfolder=name, config=BASE, torch_dtype=half, local_files_only=local)
        prog.add(size["conditioner."] // 2)
    del sd
    for name in ("tokenizer", "tokenizer_2"):
        parts[name] = CLIPTokenizer.from_pretrained(BASE, subfolder=name, local_files_only=local)
    parts["scheduler"] = EulerDiscreteScheduler.from_pretrained(BASE, subfolder="scheduler", local_files_only=local)
    return StableDiffusionXLPipeline(**parts)


def load_model(path=None):
    path = path or CHECKPOINT
    pipe = None
    try:
        pipe = build(path, True)
    except OSError:
        pass
    pipe = pipe or build(path, False)
    pipe.vae.enable_tiling()
    pipe.vae.tile_sample_min_size = 512
    pipe.vae.tile_latent_min_size = 64
    return offload(pipe)


@contextmanager
def borrow(*parts):
    import torch

    lent = [] if OFFLOAD == "full" else [p for p in parts if p is not None and p.device.type == "cpu"]
    for p in lent:
        p.to("cuda")
    try:
        yield
    finally:
        for p in lent:
            p.to("cpu")
        if lent:
            torch.cuda.empty_cache()


def has_adapter(pipe):
    return getattr(pipe, "image_encoder", None) is not None


def set_adapter(pipe, on, tier="sfw"):
    if on == has_adapter(pipe):
        return
    if OFFLOAD == "full":
        pipe.remove_all_hooks()
    if on:
        prog.start("loading", tier, key="adapter")
        try:
            pipe.load_ip_adapter(ADAPTER_REPO, subfolder=ADAPTER_DIR, weight_name=ADAPTER_FILE, image_encoder_folder=ENCODER_DIR, local_files_only=True)
        except BaseException:
            prog.stop(False)
            raise
        prog.stop()
    else:
        pipe.unload_ip_adapter()
    offload(pipe)


def free_mb():
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except OSError:
        pass
    return 1 << 20


def adapter_downloaded():
    try:
        from huggingface_hub import try_to_load_from_cache
    except ImportError:
        return False
    names = (ADAPTER_DIR + "/" + ADAPTER_FILE, ENCODER_DIR + "/config.json", ENCODER_DIR + "/model.safetensors")
    return all(isinstance(try_to_load_from_cache(ADAPTER_REPO, n), str) for n in names)


def usable_refs(pipe, refs):
    if refs and not has_adapter(pipe) and free_mb() < REF_FREE_MB:
        print("skipping refs, only %d MB ram free" % free_mb(), flush=True)
        return []
    return refs


def render(pipe, job):
    import torch

    gen = torch.Generator("cpu")
    if job["seed"] is not None:
        gen.manual_seed(job["seed"])
    else:
        gen.seed()
    job = dict(job, gen=gen)
    refs = usable_refs(pipe, job.get("refs") or [])
    set_adapter(pipe, bool(refs), job.get("tier", "sfw"))
    lora.apply(pipe, job.get("tier", "sfw"), job.get("self_portrait"))
    steps = job["steps"]
    prog.start("generating", job.get("tier", "sfw"), steps)

    def tick(p, i, t, kw):
        prog.step(i + 1, steps)
        return kw

    try:
        image = draw(pipe, job, refs, tick)
    except BaseException:
        prog.stop(False)
        raise
    prog.stop()
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def encode_long(pipe, prompt, negative, skip):
    import torch

    def count(tag):
        return len(pipe.tokenizer(tag, add_special_tokens=False).input_ids)

    pos, neg = tag_chunks(prompt, count), tag_chunks(negative, count)
    rows = max(len(pos), len(neg))
    pos += [""] * (rows - len(pos))
    neg += [""] * (rows - len(neg))
    parts = [
        pipe.encode_prompt(prompt=a, device="cuda", negative_prompt=b, clip_skip=skip)
        for a, b in zip(pos, neg)
    ]
    return (
        torch.cat([p[0] for p in parts], dim=1),
        torch.cat([p[1] for p in parts], dim=1),
        parts[0][2],
        parts[0][3],
    )


def draw(pipe, job, refs, tick):
    import torch

    with torch.inference_mode():
        skip = (job.get("clip_skip") or 2) - 2 or None
        with borrow(pipe.text_encoder, pipe.text_encoder_2):
            embeds = encode_long(pipe, job["prompt"], job["negative"], skip)
        extra = {}
        if refs:
            pipe.set_ip_adapter_scale(job["ref_scale"])
            with borrow(pipe.image_encoder):
                extra["ip_adapter_image_embeds"] = pipe.prepare_ip_adapter_image_embeds([refs], None, "cuda", 1, True)
        image = pipe(
            prompt_embeds=embeds[0],
            negative_prompt_embeds=embeds[1],
            pooled_prompt_embeds=embeds[2],
            negative_pooled_prompt_embeds=embeds[3],
            width=job["width"],
            height=job["height"],
            num_inference_steps=job["steps"],
            guidance_scale=job.get("cfg", 6.0),
            generator=job["gen"],
            callback_on_step_end=tick,
            **extra,
        ).images[0]
    torch.cuda.empty_cache()
    return image


def tracked(tier, fn):
    def go():
        prog.start("loading", tier, key=tier)
        try:
            pipe = fn()
        except BaseException:
            prog.stop(False)
            raise
        prog.stop()
        return pipe
    return go


lazy = LazyModel(tracked("sfw", load_model), IDLE)
swap = asyncio.Lock()
app = FastAPI()


def models():
    return {"sfw": lazy}


def resident():
    return next((name for name, m in models().items() if m.loaded), None)


async def only(tier):
    for name, m in models().items():
        if name != tier and m.loaded:
            await m.unload()
    return models()[tier]


class Load(BaseModel):
    tier: Optional[str] = None


@app.get("/health")
async def health():
    return {"ok": True, "loaded": resident() is not None, "tier": resident()}


@app.get("/progress")
async def progress():
    return prog.snap()


@app.get("/refs/status")
async def refs_status():
    return {"adapter_downloaded": adapter_downloaded(), "loaded": lazy.loaded and has_adapter(lazy.model)}


@app.post("/load")
async def load(body: Optional[Load] = None):
    tier = (body.tier if body else None) or resident() or "sfw"
    if tier not in TIERS:
        raise HTTPException(400, "unknown tier")
    async with swap:
        await (await only(tier)).load()
    return {"loaded": True, "tier": tier}


@app.post("/unload")
async def unload():
    async with swap:
        for m in models().values():
            await m.unload()
    return {"loaded": False}


@app.post("/generate")
async def generate(body: Gen):
    text = body.prompt.strip()
    tier = body.tier
    if tier not in TIERS:
        raise HTTPException(400, "unknown tier")
    if not text:
        raise HTTPException(400, "empty prompt")
    if blocked(text) or blocked(body.negative, negative=True):
        raise HTTPException(400, "refused")
    spec = TIERS[tier]
    refs = decode_refs(body.refs) if body.refs else []
    if refs and not adapter_downloaded():
        raise HTTPException(503, "ip-adapter not downloaded")
    width, height = fit(body.width, body.height)
    prompt = (lora.tag(read_look(), tier) + ", " + text) if body.self_portrait else text
    negative = NEGATIVE + (", " + body.negative if body.negative else "")
    job = {
        "tier": tier,
        "prompt": prompt,
        "negative": negative,
        "width": width,
        "height": height,
        "steps": clamp(spec["steps"] if body.steps is None else body.steps, 1, 40),
        "cfg": spec["cfg"],
        "clip_skip": spec["clip_skip"],
        "scheduler": spec["scheduler"],
        "seed": body.seed,
        "self_portrait": body.self_portrait,
        "refs": refs,
        "ref_scale": clamp(0.6 if body.ref_scale is None else body.ref_scale, 0.0, 1.0),
    }
    async with swap:
        model = await only(tier)
        png = await model.run(render, job)
    return Response(png, media_type="image/png")
