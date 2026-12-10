import asyncio
import os
import random
import re
import subprocess
import tempfile
import wave
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response

PIPER_DIR = Path(os.environ.get("PIPER_DIR", "/srv/cinder/piper"))
VOICE = os.environ.get("TTS_VOICE", "en_GB-jenny_dioco-medium")
PITCH = float(os.environ.get("TTS_PITCH", "1.1"))
TEMPO = float(os.environ.get("TTS_TEMPO", "1.04"))
LENGTH = float(os.environ.get("TTS_LENGTH_SCALE", "0.92"))
MAX_CHARS = 600

voices = {}
lock = asyncio.Lock()


def clean(text):
    text = re.sub(r"https?://\S+", "a link", text or "")
    text = re.sub(r"[*_`#~>|]", "", text)
    text = re.sub(r"[\U00010000-\U0010ffff☀-➿]", "", text)
    return re.sub(r"\s+", " ", text).strip()[:MAX_CHARS]


TAG = re.compile(r"\[(laugh|giggle|sigh|gasp|hmm|aww)\]", re.I)
SOUNDS = {
    "laugh": (("hahaha", "haha", "ahaha", "hahah"), (1.0, 1.06), (0.8, 1.0)),
    "giggle": (("hehe", "hehehe", "hihi"), (1.04, 1.1), (0.8, 0.95)),
    "sigh": (("haah", "hhaa"), (0.88, 0.95), (1.3, 1.6)),
    "gasp": (("oh!", "ah!"), (1.04, 1.1), (0.75, 0.9)),
    "hmm": (("hmm", "hmmm", "mm"), (0.95, 1.0), (1.2, 1.5)),
    "aww": (("aww", "awww"), (1.0, 1.08), (1.2, 1.4)),
}


def plan(text, rng=random, pitch=None, tempo=None, length=None):
    base_pitch, base_tempo, base_length = pitch or PITCH, tempo or TEMPO, length or LENGTH
    pieces = []
    for i, bit in enumerate(TAG.split(text)):
        if i % 2:
            words, lift, stretch = SOUNDS[bit.lower()]
            pieces.append({"text": rng.choice(words), "pitch": base_pitch * rng.uniform(*lift), "tempo": base_tempo,
                           "length": base_length * rng.uniform(*stretch), "pad": rng.uniform(0.06, 0.14)})
            continue
        for line in re.split(r"(?<=[.!?])\s+", bit):
            if re.search(r"\w", line):
                pieces.append({"text": line.strip(), "pitch": base_pitch * rng.uniform(0.97, 1.03),
                               "tempo": base_tempo * rng.uniform(0.97, 1.03), "length": base_length, "pad": 0.08})
    return pieces


def voice_filter(pitch=PITCH, tempo=TEMPO):
    return "highpass=f=90,rubberband=pitch=%.3f:tempo=%.3f,treble=g=3:f=3500" % (pitch, tempo)


FINISH = "acompressor=threshold=0.12:ratio=3:attack=5:release=60,loudnorm=I=-16:TP=-1.5:LRA=11"


def load_voice(name):
    if name not in voices:
        from piper_tts import PiperVoice
        path = PIPER_DIR / (name + ".onnx")
        if not path.exists():
            raise FileNotFoundError(name)
        voices[name] = PiperVoice.load(str(path))
    return voices[name]


def synth(name, text, out, length=LENGTH):
    from piper_tts import SynthesisConfig
    voice = load_voice(name)
    with wave.open(out, "wb") as f:
        voice.synthesize_wav(text, f, syn_config=SynthesisConfig(length_scale=length, sentence_silence=0.0))


def ffmpeg(src, dst, chain):
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", src,
           "-af", chain, "-ac", "1", "-ar", "48000", "-sample_fmt", "s16", dst]
    subprocess.run(cmd, check=True, timeout=60)


def frames(path):
    with wave.open(path) as w:
        return w.readframes(w.getnframes())


def speak(text, name, rng=random, tune=None):
    with tempfile.TemporaryDirectory() as tmp:
        pcm = bytearray()
        for i, piece in enumerate(plan(text, rng, **(tune or {}))):
            raw = os.path.join(tmp, "raw%d.wav" % i)
            done = os.path.join(tmp, "piece%d.wav" % i)
            synth(name, piece["text"], raw, piece["length"])
            ffmpeg(raw, done, voice_filter(piece["pitch"], piece["tempo"]))
            pcm += frames(done) + bytes(int(48000 * piece["pad"]) * 2)
        joined = os.path.join(tmp, "joined.wav")
        out = os.path.join(tmp, "out.wav")
        with wave.open(joined, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(48000)
            w.writeframes(bytes(pcm))
        ffmpeg(joined, out, FINISH)
        return Path(out).read_bytes()


app = FastAPI()


@app.get("/health")
async def health():
    return {"ok": True, "voice": VOICE}


@app.post("/load")
async def load():
    await asyncio.to_thread(load_voice, VOICE)
    return {"loaded": True}


@app.post("/unload")
async def unload():
    return {"loaded": False}


@app.post("/speak")
async def speak_route(request: Request):
    body = await request.json()
    text = clean(body.get("text", ""))
    if not text:
        raise HTTPException(400, "no text")
    name = body.get("voice") or VOICE
    if "/" in name or ".." in name:
        raise HTTPException(400, "bad voice")
    tune = {}
    for key, low, high in (("pitch", 0.5, 2.0), ("tempo", 0.5, 2.0), ("length", 0.5, 2.0)):
        try:
            value = float(body.get(key)) if body.get(key) is not None else None
        except (TypeError, ValueError):
            raise HTTPException(400, "bad %s" % key)
        if value is not None:
            tune[key] = max(low, min(high, value))
    try:
        async with lock:
            wav = await asyncio.to_thread(speak, text, name, random, tune)
    except FileNotFoundError:
        raise HTTPException(404, "unknown voice")
    return Response(wav, media_type="audio/wav")
