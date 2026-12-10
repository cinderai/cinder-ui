import asyncio
import io
import itertools
import time

import discord
from discord import app_commands
from discord.ext import tasks

import feedback
from core import Incoming
from screen import screen_command
from desktop import desktop_command
from shell import shell_command
from gate import ROLE_NAME, ConsentView, Gate, VerifyView
from initiative import TICK, Drive, talk_command
from watch import watch_command
from mentions import resolve
from profiles import Account, profile_command
from webtools import web_command
from messaging import DiscordDirectory, dms_command, messaging_command, nodm_command
from voice import discord_connector, drop_stale_voice, plain, shutdown_voice


def chunks(text, size=2000):
    text = text.strip()
    while len(text) > size:
        cut = text.rfind("\n", 0, size)
        if cut < size // 2:
            cut = text.rfind(" ", 0, size)
        if cut < size // 2:
            cut = size
        yield text[:cut].rstrip()
        text = text[cut:].lstrip()
    if text:
        yield text


DAY = 86400
DM_POINTER = "hey, i only chat in dms once you are verified in the server. hit the Verify button there and answer the quick question, then message me again."
PLAIN_TEXT = {discord.ChannelType.text, discord.ChannelType.news}
THREADS = {discord.ChannelType.public_thread, discord.ChannelType.private_thread, discord.ChannelType.news_thread}


def age_ok(channel):
    if channel is None or getattr(channel, "guild", None) is None:
        return False
    if getattr(channel, "type", None) in THREADS:
        channel = getattr(channel, "parent", None)
        if channel is None:
            return False
    return getattr(channel, "type", None) in PLAIN_TEXT and getattr(channel, "nsfw", False) is True


class DiscordSurface:
    def __init__(self, client):
        self.client = client
        self.typing = {}

    async def channel(self, channel_id):
        found = self.client.get_channel(channel_id)
        return found or await self.client.fetch_channel(channel_id)

    async def send(self, channel_id, text, reply_to=None):
        channel = await self.channel(channel_id)
        await self.stop_typing(channel_id)
        first = None
        text = plain(text) or text
        guild = getattr(channel, "guild", None)
        if guild is not None:
            text = resolve(text, guild.members)
        allowed = discord.AllowedMentions(users=True, roles=False, everyone=False, replied_user=True)
        for part in chunks(text):
            if first is None and reply_to:
                ref = discord.MessageReference(message_id=reply_to, channel_id=channel_id, fail_if_not_exists=False)
                sent = await channel.send(part, reference=ref, allowed_mentions=allowed)
            else:
                sent = await channel.send(part, allowed_mentions=allowed)
            first = first or sent
        return first.id

    async def say(self, channel_id, text):
        voice = self.client.voice
        if not voice.connected:
            return await self.send(channel_id, text)
        asyncio.ensure_future(self.say_aloud(voice, text))
        return next(self.client.voice_ids)

    async def say_aloud(self, voice, text):
        try:
            await voice.speak(text)
        except Exception as err:
            print("speaking failed: %r" % err, flush=True)

    async def restricted_channel(self, channel_id):
        try:
            return age_ok(await self.channel(channel_id))
        except Exception:
            return False

    async def standing(self, user_id):
        if await self.client.is_owner(user_id):
            return "owner"
        guild = self.client.get_guild(self.client.config.allowed_guild_id)
        member = guild.get_member(user_id) if guild else None
        if member is None:
            return ""
        role = discord.utils.get(guild.roles, name=ROLE_NAME)
        return "crew" if role is None or role in member.roles else ""

    async def send_status(self, channel_id, text):
        channel = await self.channel(channel_id)
        sent = await channel.send(text, allowed_mentions=discord.AllowedMentions.none())
        return sent.id

    async def edit_status(self, channel_id, message_id, text):
        channel = await self.channel(channel_id)
        message = await channel.fetch_message(message_id)
        await message.edit(content=text)

    async def send_image(self, channel_id, data, filename, replace=None):
        channel = await self.channel(channel_id)
        await self.stop_typing(channel_id)
        file = discord.File(io.BytesIO(data), filename=filename)
        if replace is not None:
            message = await channel.fetch_message(replace)
            await message.edit(content="", attachments=[file])
            return message.id
        sent = await channel.send(file=file)
        return sent.id

    async def react(self, channel_id, message_id, emoji):
        channel = await self.channel(channel_id)
        message = await channel.fetch_message(message_id)
        await message.add_reaction(emoji)

    async def start_typing(self, channel_id):
        if channel_id in self.typing:
            return
        channel = await self.channel(channel_id)
        ctx = channel.typing()
        await ctx.__aenter__()
        self.typing[channel_id] = ctx

    async def stop_typing(self, channel_id):
        ctx = self.typing.pop(channel_id, None)
        if ctx is not None:
            await ctx.__aexit__(None, None, None)

    async def voice_channel_of(self, user_id):
        guild = self.client.get_guild(self.client.config.allowed_guild_id)
        member = guild.get_member(user_id) if guild else None
        if member and member.voice and member.voice.channel:
            return member.voice.channel.id
        return None

    async def set_avatar(self, data):
        await self.client.user.edit(avatar=data)


class CinderClient(discord.Client):
    def __init__(self, config, memory, tools, gpu, voice, make_core):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        intents.voice_states = True
        super().__init__(intents=intents)
        self.config = config
        self.memory = memory
        self.tools = tools
        self.gpu = gpu
        self.voice = voice
        self.tree = app_commands.CommandTree(self)
        self.surface = DiscordSurface(self)
        self.core = make_core(self.surface)
        self.owner_cache = config.owner_id
        self.gate = Gate(memory, config)
        self.ping_loop = tasks.loop(minutes=5)(self.ping_tick)
        self.drive = Drive(self)
        self.talk_loop = tasks.loop(seconds=TICK)(self.drive.tick)
        self.voice_ids = itertools.count(1 << 60)
        voice.connector = discord_connector(self)
        voice.set_listener(self.heard)
        voice.namer = self.member_name
        voice.crowd = self.voice_humans
        if getattr(tools, "profile", None) is not None:
            tools.profile.account = Account(self)
        if getattr(tools, "messaging", None) is not None:
            tools.messaging.directory = DiscordDirectory(self, config.allowed_guild_id)
        self.register_commands()

    def member_name(self, user_id):
        guild = self.get_guild(self.config.allowed_guild_id)
        member = guild.get_member(user_id) if guild else None
        return member.display_name if member else None

    async def close(self):
        await shutdown_voice(self.voice)
        await super().close()

    def voice_humans(self):
        channel = self.get_channel(self.voice.channel_id) if self.voice.channel_id else None
        return sum(1 for m in getattr(channel, "members", []) if not m.bot)

    async def heard(self, user_id, name, text, directed=False, small=False, quiet=False):
        await self.core.on_message(
            Incoming(
                id=next(self.voice_ids),
                channel_id=self.voice.channel_id,
                guild_id=self.config.allowed_guild_id,
                author_id=user_id,
                author_name=name,
                text=text,
                mentioned=directed,
                via_voice=True,
                small_call=small,
                listen_only=quiet,
            )
        )

    async def setup_hook(self):
        self.add_view(VerifyView(self.gate))
        self.add_view(ConsentView(self.gate))
        guild = discord.Object(id=self.config.allowed_guild_id)
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)

    async def on_ready(self):
        self.tools.self_id = self.user.id
        print("cinder is up as %s" % self.user, flush=True)
        try:
            await drop_stale_voice(self.get_guild(self.config.allowed_guild_id), self.voice)
        except Exception as err:
            print("voice: dropping stale voice failed: %r" % err, flush=True)
        if not self.ping_loop.is_running():
            self.ping_loop.start()
        if not self.talk_loop.is_running():
            self.talk_loop.start()
        if getattr(self.tools, "profile", None) is not None:
            try:
                await self.tools.profile.restore()
            except Exception as err:
                print("putting my status back failed: %r" % err, flush=True)

    async def ping_tick(self):
        guild = self.get_guild(self.config.allowed_guild_id)
        if guild is None:
            return
        if not self.gate.ping_due(self.config.ping_hours):
            return
        try:
            await self.gate.ping_unverified(guild)
            self.gate.mark_pinged()
        except Exception as err:
            print("ping round failed: %r" % err)

    async def on_message(self, message):
        if message.author.id == self.user.id:
            return
        if message.guild is None:
            if not message.author.bot:
                await self.on_dm_message(message)
            return
        ref = message.reference.resolved if message.reference else None
        replied = isinstance(ref, discord.Message) and ref.author.id == self.user.id
        incoming = Incoming(
            id=message.id,
            channel_id=message.channel.id,
            guild_id=message.guild.id if message.guild else 0,
            author_id=message.author.id,
            author_name=message.author.display_name,
            text=message.clean_content,
            mentioned=self.user in message.mentions,
            replied_to_me=replied,
            replied_other=isinstance(ref, discord.Message) and not replied,
            from_bot=message.author.bot,
        )
        try:
            await self.core.on_message(incoming)
        except Exception as err:
            print("message handling failed: %r" % err)

    async def on_dm_message(self, message):
        user = message.author
        mess = getattr(self.tools, "messaging", None)
        if mess is not None:
            try:
                handled = await mess.on_dm(user.id, user.display_name, message.clean_content, bool(message.attachments))
            except Exception as err:
                print("dm relay failed: %r" % err, flush=True)
                handled = None
            if handled is not None:
                return
        try:
            verdict = await self.dm_verdict(user.id)
            if verdict == "pointer":
                await self.dm_pointer(message)
            elif verdict == "chat":
                await self.core.on_message(
                    Incoming(
                        id=message.id,
                        channel_id=message.channel.id,
                        guild_id=0,
                        author_id=user.id,
                        author_name=user.display_name,
                        text=message.clean_content,
                        mentioned=True,
                        dm=True,
                    )
                )
        except Exception as err:
            print("dm handling failed: %r" % err, flush=True)

    async def dm_verdict(self, user_id):
        if await self.is_owner(user_id):
            return "chat"
        guild = self.get_guild(self.config.allowed_guild_id)
        if guild is None or guild.get_member(user_id) is None:
            return ""
        if not self.memory.has_answered(user_id):
            return "pointer"
        return "chat" if await self.surface.standing(user_id) == "crew" else ""

    async def dm_pointer(self, message):
        key = "dmhint:%d" % message.author.id
        now = time.time()
        last = self.memory.get_state(key)
        if last and now - float(last) < DAY:
            return
        self.memory.set_state(key, now)
        await message.channel.send(DM_POINTER)

    async def on_voice_state_update(self, member, before, after):
        if member.guild.id != self.config.allowed_guild_id:
            return
        try:
            await self.drive.moved(member, before, after)
        except Exception as err:
            print("voice state handling failed: %r" % err, flush=True)

    async def on_raw_reaction_add(self, payload):
        await self.rated(payload, True)

    async def on_raw_reaction_remove(self, payload):
        await self.rated(payload, False)

    async def rated(self, payload, added):
        if payload.guild_id != self.config.allowed_guild_id or self.user is None or payload.user_id == self.user.id:
            return
        if getattr(payload.emoji, "id", None):
            return
        try:
            await self.is_owner(payload.user_id)
            feedback.react(self.memory, payload.message_id, payload.channel_id, payload.user_id, str(payload.emoji), added,
                           owner_id=self.owner_cache, self_id=self.user.id, author_id=getattr(payload, "message_author_id", None))
        except Exception as err:
            print("reaction feedback failed: %r" % err, flush=True)

    async def on_member_join(self, member):
        if member.guild.id != self.config.allowed_guild_id:
            return
        try:
            await self.gate.on_join(member)
        except Exception as err:
            print("join gate failed: %r" % err)

    async def is_owner(self, user_id):
        if not self.owner_cache:
            info = await self.application_info()
            self.owner_cache = info.owner.id
        return user_id == self.owner_cache

    def register_commands(self):
        group = app_commands.Group(name="cinder", description="cinder stuff", guild_only=True)

        async def owner_only(inter):
            if await self.is_owner(inter.user.id):
                return True
            await inter.response.send_message("owner only sorry", ephemeral=True)
            return False

        @group.command(name="say", description="make cinder say something")
        async def say(inter: discord.Interaction, text: str):
            if not await owner_only(inter):
                return
            await inter.response.send_message("sent", ephemeral=True)
            sent_id = await self.surface.send(inter.channel_id, text)
            self.memory.log_message(inter.channel_id, self.user.id, "Cinder", text, message_id=sent_id, is_bot=True)

        @group.command(name="image", description="have cinder draw something")
        async def image(inter: discord.Interaction, prompt: str):
            if not await owner_only(inter):
                return
            await inter.response.defer()
            try:
                await self.gpu.ensure("image")
                data = await self.tools.image.generate(prompt)
            except Exception as err:
                await inter.followup.send("image broke: %s" % err)
                return
            self.tools.last_image = data
            self.tools.keep_image(data, prompt)
            await inter.followup.send(file=discord.File(io.BytesIO(data), filename="image.png"))

        @group.command(name="join", description="join your voice channel")
        async def join(inter: discord.Interaction):
            if not await owner_only(inter):
                return
            target = await self.surface.voice_channel_of(inter.user.id)
            if target is None:
                await inter.response.send_message("you're not in voice", ephemeral=True)
                return
            try:
                await self.voice.join_vc(target)
            except Exception as err:
                await inter.response.send_message("couldn't join: %s" % err, ephemeral=True)
                return
            await inter.response.send_message("joined", ephemeral=True)

        @group.command(name="leave", description="leave voice")
        async def leave(inter: discord.Interaction):
            if not await owner_only(inter):
                return
            try:
                await self.voice.leave_vc("/cinder leave")
            except Exception as err:
                await inter.response.send_message("couldn't leave: %s" % err, ephemeral=True)
                return
            await inter.response.send_message("left", ephemeral=True)

        @group.command(name="status", description="show how cinder is doing")
        async def status(inter: discord.Interaction):
            gpu = self.gpu.status()
            lines = [
                "model: %s" % self.config.local_model,
                "messages logged: %d" % self.memory.count("messages"),
                "facts: %d" % self.memory.count("facts"),
                "gpu: %s (%d/%d MB)" % (", ".join(gpu["resident"]) or "nothing loaded", gpu["used_mb"], gpu["budget_mb"]),
                "voice: %s" % ("connected" if self.voice.connected else "off"),
            ]
            await inter.response.send_message("\n".join(lines), ephemeral=True)

        @group.command(name="forget", description="delete your messages and opt out")
        async def forget(inter: discord.Interaction):
            feedback.forget(self.memory, inter.user.id)
            count = self.memory.forget_user(inter.user.id)
            await inter.response.send_message("deleted %d of your messages and opted you out" % count, ephemeral=True)

        @group.command(name="optin", description="let cinder learn from your messages")
        async def optin(inter: discord.Interaction):
            self.memory.set_optin(inter.user.id, True)
            await inter.response.send_message("you're in. /cinder forget undoes it", ephemeral=True)

        @group.command(name="optout", description="stop cinder learning from your messages")
        async def optout(inter: discord.Interaction):
            feedback.forget(self.memory, inter.user.id)
            count = self.memory.forget_user(inter.user.id)
            await inter.response.send_message("you're out, and %d of your stored messages are gone" % count, ephemeral=True)

        @group.command(name="feedback", description="how my reactions feedback works and the counts")
        async def rating(inter: discord.Interaction):
            await inter.response.send_message(feedback.summary(self.memory), ephemeral=True)

        @group.command(name="setup", description="lock chat behind the crew role and post Verify")
        @app_commands.describe(undo="remove what setup changed")
        async def setup(inter: discord.Interaction, undo: bool = False):
            if not await owner_only(inter):
                return
            if inter.guild_id != self.config.allowed_guild_id:
                await inter.response.send_message("wrong server", ephemeral=True)
                return
            await inter.response.defer(ephemeral=True)
            self.gate.owner_id = inter.user.id
            if undo:
                text = await self.gate.undo(inter.guild)
            else:
                text = await self.gate.setup(inter.guild)
            await inter.followup.send(text[:1900], ephemeral=True)

        @group.command(name="pings", description="reminder pings on or off")
        @app_commands.choices(mode=[app_commands.Choice(name="on", value="on"), app_commands.Choice(name="off", value="off")])
        async def pings(inter: discord.Interaction, mode: app_commands.Choice[str]):
            if not await owner_only(inter):
                return
            self.gate.set_pings(mode.value == "on")
            await inter.response.send_message("reminder pings %s" % mode.value, ephemeral=True)

        @group.command(name="screen", description="screen sharing on, off or status")
        @app_commands.choices(mode=[app_commands.Choice(name=m, value=m) for m in ("on", "off", "status")])
        async def screen(inter: discord.Interaction, mode: app_commands.Choice[str]):
            text = screen_command(self.memory, await self.is_owner(inter.user.id), mode.value)
            await inter.response.send_message(text, ephemeral=True)

        @group.command(name="desktop", description="let cinder use her computer: on, off or status")
        @app_commands.choices(mode=[app_commands.Choice(name=m, value=m) for m in ("on", "off", "status")])
        async def desktop(inter: discord.Interaction, mode: app_commands.Choice[str]):
            text = desktop_command(self.memory, await self.is_owner(inter.user.id), mode.value)
            await inter.response.send_message(text, ephemeral=True)

        @group.command(name="shell", description="let cinder run commands on her computer: on, off or status")
        @app_commands.choices(mode=[app_commands.Choice(name=m, value=m) for m in ("on", "off", "status")])
        async def shell(inter: discord.Interaction, mode: app_commands.Choice[str]):
            text = shell_command(self.memory, await self.is_owner(inter.user.id), mode.value)
            await inter.response.send_message(text, ephemeral=True)

        @group.command(name="web", description="web search and pictures on, off or status")
        @app_commands.choices(mode=[app_commands.Choice(name=m, value=m) for m in ("on", "off", "status")])
        async def web(inter: discord.Interaction, mode: app_commands.Choice[str]):
            text = web_command(self.memory, await self.is_owner(inter.user.id), mode.value)
            await inter.response.send_message(text, ephemeral=True)

        @group.command(name="profile", description="let cinder change her own profile: on, off or status")
        @app_commands.choices(mode=[app_commands.Choice(name=m, value=m) for m in ("on", "off", "status")])
        async def profile(inter: discord.Interaction, mode: app_commands.Choice[str]):
            text = profile_command(self.memory, await self.is_owner(inter.user.id), mode.value)
            await inter.response.send_message(text, ephemeral=True)

        @group.command(name="talk", description="her talking on her own: on, off, status, quiet, normal or chatty")
        @app_commands.choices(mode=[app_commands.Choice(name=m, value=m) for m in ("status", "on", "off", "quiet", "normal", "chatty")])
        async def talk(inter: discord.Interaction, mode: app_commands.Choice[str]):
            text = talk_command(self.core.initiative, await self.is_owner(inter.user.id), mode.value)
            await inter.response.send_message(text, ephemeral=True)

        @group.command(name="watch", description="her watching shared screens and cameras: on, off, stop everyone or status")
        @app_commands.choices(mode=[app_commands.Choice(name=m, value=m) for m in ("status", "on", "off", "stop")])
        async def watch(inter: discord.Interaction, mode: app_commands.Choice[str]):
            text = watch_command(await self.is_owner(inter.user.id), mode.value)
            await inter.response.send_message(text, ephemeral=True)

        @group.command(name="messaging", description="her messaging channels and people: on, off or status")
        @app_commands.choices(mode=[app_commands.Choice(name=m, value=m) for m in ("on", "off", "status")])
        async def messaging(inter: discord.Interaction, mode: app_commands.Choice[str]):
            text = messaging_command(self.memory, await self.is_owner(inter.user.id), mode.value)
            await inter.response.send_message(text, ephemeral=True)

        @group.command(name="dms", description="her sending dms when asked: on, off or status")
        @app_commands.choices(mode=[app_commands.Choice(name=m, value=m) for m in ("on", "off", "status")])
        async def dms(inter: discord.Interaction, mode: app_commands.Choice[str]):
            text = dms_command(self.memory, await self.is_owner(inter.user.id), mode.value)
            await inter.response.send_message(text, ephemeral=True)

        @group.command(name="nodm", description="stop her from dming you: off means no dms, on means she may")
        @app_commands.choices(mode=[app_commands.Choice(name=m, value=m) for m in ("on", "off", "status")])
        async def nodm(inter: discord.Interaction, mode: app_commands.Choice[str]):
            await inter.response.send_message(nodm_command(self.memory, inter.user.id, mode.value), ephemeral=True)

        @group.command(name="wipe", description="wipe everything cinder remembers")
        async def wipe(inter: discord.Interaction):
            if not await owner_only(inter):
                return
            self.memory.wipe_facts()
            await inter.response.send_message("facts wiped", ephemeral=True)

        @group.command(name="unload", description="free all gpu models")
        async def unload(inter: discord.Interaction):
            if not await owner_only(inter):
                return
            await inter.response.defer(ephemeral=True)
            await self.gpu.release_all()
            await inter.followup.send("unloaded", ephemeral=True)

        self.tree.add_command(group)
