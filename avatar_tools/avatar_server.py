import base64
import io
import os
import threading

from fastapi import FastAPI
from fastapi.responses import Response
from pydantic import BaseModel

import image_server as srv
import lora

app = FastAPI()
lock = threading.Lock()
state = {}

NEGATIVE = srv.NEGATIVE + ", cleavage, bare shoulders, suggestive, multiple views, hands on face, hand up, cropped head"


def pipes():
    if "t2i" not in state:
        import torch
        from diffusers import StableDiffusionXLInpaintPipeline

        pipe = srv.load_model(os.environ["IMAGE_CHECKPOINT"])
        lora.apply(pipe, "sfw", True)
        state["t2i"] = pipe
        state["inpaint"] = StableDiffusionXLInpaintPipeline(**pipe.components)
        state["torch"] = torch
    return state["t2i"], state["inpaint"], state["torch"]


BARE = "1girl, solo, cat girl, mature female, ash gray hair, medium hair, messy hair, heavy bangs, black cat ears, amber eyes, small fang, pale skin, choker, bell, silver star hairclip"
LOOSE = srv.NEGATIVE + ", suggestive, multiple views, hands on face, hand up, cropped head"


def look():
    tags = [t.strip() for t in srv.read_look().split(",")]
    drop = {"fingerless gloves", "striped thighhighs", "smug smirk", "freckles", "beauty mark under eye", "slit pupils", "amber eyes"}
    return lora.tag(", ".join(t for t in tags if t and t not in drop), "sfw")


class Job(BaseModel):
    prompt: str
    negative: str = ""
    seed: int = 1
    width: int = 1024
    height: int = 1024
    steps: int = 28
    cfg: float = 6.0
    image: str = ""
    mask: str = ""
    strength: float = 0.6
    crop_pad: int = 0
    lora: float = 0.8
    bare: bool = False


def decode(text, mode):
    from PIL import Image

    return Image.open(io.BytesIO(base64.b64decode(text))).convert(mode)


def run(job, inpaint):
    t2i, inp, torch = pipes()
    prompt = ", ".join((BARE if job.bare else look(), job.prompt, srv.QUALITY))
    negative = (LOOSE if job.bare else NEGATIVE) + (", " + job.negative if job.negative else "")
    gen = torch.Generator("cpu").manual_seed(job.seed)
    t2i.set_adapters([lora.NAME], [job.lora])
    with torch.inference_mode():
        with srv.borrow(t2i.text_encoder, t2i.text_encoder_2):
            e = t2i.encode_prompt(prompt=prompt, device="cuda", negative_prompt=negative)
        args = dict(
            prompt_embeds=e[0],
            negative_prompt_embeds=e[1],
            pooled_prompt_embeds=e[2],
            negative_pooled_prompt_embeds=e[3],
            num_inference_steps=job.steps,
            guidance_scale=job.cfg,
            generator=gen,
        )
        if inpaint:
            img = decode(job.image, "RGB")
            size = dict(width=1024, height=1024, padding_mask_crop=job.crop_pad) if job.crop_pad else dict(width=img.width, height=img.height)
            out = inp(image=img, mask_image=decode(job.mask, "L"), strength=job.strength, **size, **args).images[0]
        else:
            out = t2i(width=job.width, height=job.height, **args).images[0]
    torch.cuda.empty_cache()
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()


@app.get("/health")
def health():
    return {"loaded": "t2i" in state}


@app.post("/t2i")
def t2i(job: Job):
    with lock:
        return Response(run(job, False), media_type="image/png")


@app.post("/inpaint")
def inpaint(job: Job):
    with lock:
        return Response(run(job, True), media_type="image/png")
