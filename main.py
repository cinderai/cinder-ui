import asyncio
import logging
import signal

import discord

import config as settings

settings.apply()

from agent import Agent, read_persona
from bot import CinderClient
from config import load
from core import Cinder
from db import Memory
from decide import Decider
from gpu import SIZES_MB, GpuManager
from llm import DeepSeekClient, OllamaClient
from memory import Reflector
from screen import X11Grabber
from desktop import Desktop, Runner
from shell import Shell
from services import ImageClient, TTSClient, WhisperClient
from profiles import Profile, add_pronouns
from messaging import Messaging
from tools import Tools
from webtools import Fetcher, WebTools
from voice import VoiceManager, debug_logging
import watch
from web import capture, start_web
from web_live import DiscordLive


def stop(client, sig):
    print("got %s, shutting down" % signal.Signals(sig).name, flush=True)
    client.closing = asyncio.ensure_future(client.close())


async def run():
    ok, report = settings.check()
    if not ok:
        print(report, flush=True)
        raise SystemExit(settings.EXIT_CODE)
    config = load()
    if config.web_key:
        capture((config.discord_token, config.deepseek_api_key, config.web_key))
    memory = Memory(config.db_path)
    print("purged %d bad old lines" % memory.purge_bad_own(), flush=True)
    persona = read_persona(config.persona_path)
    llm = OllamaClient(config.ollama_url, config.local_model)
    deepseek = DeepSeekClient(config.deepseek_api_key)
    image = ImageClient(config.image_url)
    whisper = WhisperClient(config.whisper_url)
    tts = TTSClient(config.tts_url)
    clients = {"llm": llm, "image": image, "whisper": whisper, "tts": tts}
    vision = None
    if config.vision_model:
        vision = watch.Vision(config.ollama_url, config.vision_model)
        clients["vision"] = vision
    gpu = GpuManager(clients, budget_mb=config.vram_budget_mb, sizes=dict(SIZES_MB, vision=watch.VISION_MB))
    fetcher = Fetcher()
    voice = VoiceManager(tts=tts, whisper=whisper, gpu=gpu, barge_ms=config.barge_ms)
    keys = (config.discord_token, config.deepseek_api_key, config.web_key)
    shell = Shell(memory, secrets=keys)
    desktop = Desktop(memory, Runner(config.desktop_display, config.desktop_xauth), config.desktop_apps, secrets=keys, launch=shell.open_app)
    tools = Tools(None, memory, image=image, deepseek=deepseek, voice=voice, gpu=gpu, screen=X11Grabber(config.screen_display, config.screen_xauth) if config.desktop_on else None, web=WebTools(memory, fetcher), profile=Profile(memory, fetcher), desktop=desktop if config.desktop_on else None, shell=shell, messaging=Messaging(memory, config.allowed_guild_id))
    watch.watcher.attach(memory, vision=vision, gpu=gpu)
    watch.watcher.tools = tools
    tools.handlers.update(watch.watcher.handlers())
    agent = add_pronouns(Agent(llm, tools, persona, max_rounds=config.max_rounds, gpu=gpu), memory)
    decider = Decider(llm, cooldown=config.cooldown_seconds)

    def make_core(surface):
        tools.surface = surface
        return Cinder(config, memory, agent, decider, surface)

    discord.utils.setup_logging(level=logging.WARNING)
    debug_logging()
    client = CinderClient(config, memory, tools, gpu, voice, make_core)
    client.reflector = Reflector(memory, llm, gpu=gpu, client=client)
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, lambda s=sig: stop(client, s))
    client.reflector.start()
    watch.watcher.start_loop()
    site = await start_web(client, config, DiscordLive(client, config)) if config.web_key else None
    try:
        await client.start(config.discord_token)
    finally:
        await watch.watcher.stop_loop()
        if site is not None:
            await site.cleanup()
        if not client.is_closed():
            await client.close()
        for c in (llm, deepseek, image, whisper, tts, fetcher, *([vision] if vision else [])):
            await c.close()


if __name__ == "__main__":
    asyncio.run(run())
