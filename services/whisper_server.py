import io
import os
import re

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse

from lazy_model import LazyModel
from settings import number, setting, whisper_device

MODEL = setting("WHISPER_MODEL", "small")
IDLE = number("WHISPER_IDLE_SECONDS", 120)


def load_model():
    from faster_whisper import WhisperModel
    device, compute = whisper_device()
    print("whisper: %s on %s (%s)" % (MODEL, device, compute), flush=True)
    return WhisperModel(MODEL, device=device, compute_type=compute)


HOTWORDS = os.environ.get("WHISPER_HOTWORDS", ",".join(filter(None, [setting("BOT_NAME", "Cinder"), setting("BOT_ALIASES")])))
VAD = {"threshold": 0.35, "min_speech_duration_ms": 120, "min_silence_duration_ms": 400, "speech_pad_ms": 300}
JUNK = {"", "you", "thank you", "thanks", "thanks for watching", "thank you for watching", "thank you so much for watching",
        "bye", "okay", "so", "beep", "music", "bzzz", "subtitles by the amaraorg community", "please subscribe", "cinder", "hotwords cinder"}


def solid(segment):
    return not (segment.no_speech_prob > 0.6 and segment.avg_logprob < -0.7)


def tidy(text, vad):
    low = re.sub(r"[^a-z ]", "", text.lower()).strip()
    if not vad and low in JUNK:
        return ""
    return text


def run(model, wav, vad):
    segments, _ = model.transcribe(
        io.BytesIO(wav), language="en", beam_size=5, vad_filter=vad, vad_parameters=VAD if vad else None,
        condition_on_previous_text=False, hotwords=HOTWORDS or None, temperature=0.0,
    )
    return " ".join(s.text.strip() for s in segments if solid(s)).strip()


def transcribe(model, wav):
    text = tidy(run(model, wav, True), True)
    if text:
        return text
    return tidy(run(model, wav, False), False)


lazy = LazyModel(load_model, IDLE)
app = FastAPI()


@app.get("/health")
async def health():
    return {"ok": True, "loaded": lazy.loaded}


@app.post("/load")
async def load():
    await lazy.load()
    return {"loaded": True}


@app.post("/unload")
async def unload():
    await lazy.unload()
    return {"loaded": False}


@app.post("/transcribe")
async def transcribe_route(request: Request):
    wav = await request.body()
    if len(wav) < 44:
        raise HTTPException(400, "no audio")
    text = await lazy.run(transcribe, wav)
    return PlainTextResponse(text)
