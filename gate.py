import time
import discord

ROLE_NAME = "Cinder crew"
START_NAME = "start-here"
MENTIONS_PER_MESSAGE = 90
MESSAGE_BUDGET = 1900
PING_LIFETIME = 6
PING_TEXT = "yo you still can't talk here, read the pinned post and hit Verify"

START_POST = (
    "hey I'm Cinder. you can't chat here yet, takes like a minute to fix.\n\n"
    "1. turn on DMs from server members: Server Settings > Privacy Settings > Direct Messages. "
    "i gotta DM you one quick question.\n"
    "2. hit the Verify button right under this.\n\n"
    "that's it. I'll DM you and the second it goes through you can talk everywhere. "
    "if the DM fails your DMs are still off, flip the switch and hit Verify again."
)

TEXT_LOCK = ("send_messages", "send_messages_in_threads", "add_reactions")
VOICE_LOCK = ("send_messages", "speak")

CONSENT_TEXT = (
    "hey its Cinder. before you start chatting in the server, one quick thing.\n\n"
    "I learn from how the server talks so i get funnier over time. it all lives on ned's own "
    "server at home, nothing gets sold or shared with anyone, and its only for dumb funny stuff.\n\n"
    "to learn i keep the messages I learn from, stored there until you tell me to stop. "
    "so yeah, if you say yes your messages are saved. either way they're kept for search context "
    "until you use /cinder forget.\n\n"
    "saying yes would be real fun and helps me a ton. saying no is totally fine too, you still get "
    "full access to chat, I just won't learn from you. switch any time with /cinder optin or /cinder optout."
)

YES_REPLY = "nice, thanks. I'll learn from you. change your mind any time with /cinder optout."
NO_REPLY = "no prob, you're all set and i won't learn from you. change it any time with /cinder optin."

DM_CLOSED = (
    "couldn't DM you. turn on direct messages from server members "
    "(Server settings > Privacy) and hit Verify again."
)


def perm_state(overwrite, perm):
    value = getattr(overwrite, perm)
    return {True: "allow", False: "deny", None: "none"}[value]


def state_value(name):
    return {"allow": True, "deny": False, "none": None}[name]


class Gate:
    def __init__(self, memory, config):
        self.memory = memory
        self.config = config
        self.owner_id = config.owner_id

    def enabled(self):
        return self.memory.get_state("verify_channel") is not None

    def crew_role(self, guild):
        return discord.utils.get(guild.roles, name=ROLE_NAME)

    async def apply_overwrite(self, channel, target, wanted):
        overwrite = channel.overwrites_for(target)
        changed = []
        for perm, value in wanted.items():
            if getattr(overwrite, perm) == value:
                continue
            self.memory.note_gate_change(channel.id, target.id, perm, perm_state(overwrite, perm))
            setattr(overwrite, perm, value)
            changed.append(perm)
        if changed:
            await channel.set_permissions(target, overwrite=overwrite, reason="Cinder setup")
        return changed

    def start_channel(self, guild):
        channel_id = self.memory.get_state("verify_channel")
        return guild.get_channel(int(channel_id)) if channel_id else None

    def pings_on(self):
        return self.memory.get_state("pings") != "off"

    def set_pings(self, on):
        self.memory.set_state("pings", "on" if on else "off")

    async def ensure_start_channel(self, guild):
        channel = self.start_channel(guild) or discord.utils.get(guild.text_channels, name=START_NAME)
        if channel is None:
            overwrites = {
                guild.default_role: discord.PermissionOverwrite(
                    view_channel=True,
                    read_message_history=True,
                    send_messages=False,
                    send_messages_in_threads=False,
                    create_public_threads=False,
                    create_private_threads=False,
                    add_reactions=False,
                ),
                guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_messages=True),
            }
            owner = guild.get_member(self.owner_id)
            if owner is not None:
                overwrites[owner] = discord.PermissionOverwrite(view_channel=True, send_messages=True)
            channel = await guild.create_text_channel(START_NAME, overwrites=overwrites, position=0, reason="Cinder setup")
            self.memory.set_state("start_created", channel.id)
            note = "created #%s at the top" % START_NAME
        else:
            note = "#%s already there" % START_NAME
        if channel.position != 0:
            await channel.edit(position=0, reason="Cinder setup")
        return channel, note

    async def setup(self, guild):
        report = []
        start, note = await self.ensure_start_channel(guild)
        report.append(note)
        role = self.crew_role(guild)
        if role is None:
            role = await guild.create_role(name=ROLE_NAME, reason="Cinder setup")
            report.append("created role %s" % ROLE_NAME)
        everyone = guild.default_role
        locked, skipped = [], []
        channels = list(guild.text_channels) + list(guild.voice_channels)
        for channel in channels:
            if channel.id == start.id:
                continue
            if not channel.permissions_for(guild.me).manage_roles:
                skipped.append(channel.name)
                continue
            perms = VOICE_LOCK if channel in guild.voice_channels else TEXT_LOCK
            try:
                denied = await self.apply_overwrite(channel, everyone, {p: False for p in perms})
                allowed = await self.apply_overwrite(channel, role, {p: True for p in perms})
            except discord.HTTPException:
                skipped.append(channel.name)
                continue
            if denied or allowed:
                locked.append("%s (everyone denied: %s, crew allowed: %s)" % (channel.name, ", ".join(denied) or "-", ", ".join(allowed) or "-"))
        if locked:
            report.append("changed %d channels:\n%s" % (len(locked), "\n".join(locked)))
        else:
            report.append("channels already set up, nothing changed")
        if skipped:
            report.append("skipped (no permission): %s" % ", ".join(skipped))
        report.extend(await self.give_crew_to_owner_and_bot(guild, role))
        report.append(await self.post_verify(start))
        return "\n".join(report)

    async def give_crew_to_owner_and_bot(self, guild, role):
        lines = []
        for member in (guild.me, guild.get_member(self.owner_id)):
            if member is None or role in member.roles:
                continue
            try:
                await member.add_roles(role, reason="Cinder setup")
            except discord.HTTPException:
                lines.append("could not give %s the crew role" % member.display_name)
                continue
            self.memory.set_state("role_given_%d" % member.id, 1)
            lines.append("gave %s the crew role" % member.display_name)
        return lines

    async def post_verify(self, channel):
        current = self.memory.get_state("verify_channel")
        if current == str(channel.id):
            return "verify button already in %s" % channel.name
        message = await channel.send(START_POST, view=VerifyView(self))
        self.memory.set_state("verify_channel", channel.id)
        self.memory.set_state("verify_message", message.id)
        try:
            await message.pin()
        except discord.HTTPException:
            return "posted verify button in %s but could not pin it" % channel.name
        return "posted and pinned verify button in %s" % channel.name

    async def undo(self, guild):
        lines = []
        role = self.crew_role(guild)
        by_channel = {}
        for row in self.memory.gate_changes():
            by_channel.setdefault(row["channel_id"], []).append(row)
        for channel_id, rows in by_channel.items():
            channel = guild.get_channel(channel_id)
            if channel is None:
                lines.append("channel %d gone, forgot its records" % channel_id)
                continue
            if not channel.permissions_for(guild.me).manage_roles:
                lines.append("skipped %s (no permission), records kept" % channel.name)
                continue
            restored = await self.restore_channel(channel, guild, role, rows)
            if restored is None:
                lines.append("skipped %s (discord refused), records kept" % channel.name)
                continue
            self.memory.db.execute("DELETE FROM gate_changes WHERE channel_id=?", (channel_id,))
            self.memory.db.commit()
            if restored:
                lines.append("%s: restored %s" % (channel.name, ", ".join(restored)))
        for key in self.memory.state_keys("role_given_"):
            member = guild.get_member(int(key.rsplit("_", 1)[1]))
            if member is not None and role is not None and role in member.roles:
                try:
                    await member.remove_roles(role, reason="Cinder setup undo")
                except discord.HTTPException:
                    continue
            self.memory.drop_state(key)
        lines.append(await self.remove_start(guild))
        lines.append("verify gate off, the %s role is kept" % ROLE_NAME)
        return "\n".join(lines)

    async def restore_channel(self, channel, guild, role, rows):
        restored = []
        targets = {guild.default_role.id: guild.default_role}
        if role is not None:
            targets[role.id] = role
        for target_id in sorted({r["target_id"] for r in rows}):
            target = targets.get(target_id)
            if target is None:
                continue
            overwrite = channel.overwrites_for(target)
            touched = []
            for row in rows:
                if row["target_id"] != target_id:
                    continue
                wanted_now = row["perm"] in TEXT_LOCK + VOICE_LOCK and perm_state(overwrite, row["perm"]) != row["before"]
                if wanted_now:
                    setattr(overwrite, row["perm"], state_value(row["before"]))
                    touched.append(row["perm"])
            if touched:
                try:
                    await channel.set_permissions(target, overwrite=None if overwrite.is_empty() else overwrite, reason="Cinder setup undo")
                except discord.HTTPException:
                    return None
                restored.extend(touched)
        return restored

    async def remove_start(self, guild):
        created = self.memory.get_state("start_created")
        channel = self.start_channel(guild)
        line = "no start channel to remove"
        if channel is not None and created == str(channel.id):
            try:
                await channel.delete(reason="Cinder setup undo")
                line = "removed #%s" % channel.name
            except discord.HTTPException:
                line = "could not remove #%s, delete it by hand" % channel.name
        elif channel is not None:
            await self.drop_verify_message(guild)
            line = "removed the verify post, kept #%s since setup did not create it" % channel.name
        for key in ("verify_channel", "verify_message", "start_created"):
            self.memory.drop_state(key)
        return line

    async def drop_verify_message(self, guild):
        channel_id = self.memory.get_state("verify_channel")
        message_id = self.memory.get_state("verify_message")
        channel = guild.get_channel(int(channel_id)) if channel_id else None
        if channel is None or not message_id:
            return
        try:
            message = await channel.fetch_message(int(message_id))
            await message.delete()
        except discord.HTTPException:
            pass

    def unverified(self, guild, role):
        return [
            m for m in guild.members
            if not m.bot and m.id != self.owner_id and role not in m.roles
        ]

    def mention_batches(self, members):
        batch, size = [], 0
        for member in members:
            mention = "<@%d>" % member.id
            if batch and (len(batch) >= MENTIONS_PER_MESSAGE or size + len(mention) + 1 > MESSAGE_BUDGET):
                yield batch
                batch, size = [], 0
            batch.append(mention)
            size += len(mention) + 1
        if batch:
            yield batch

    def ping_due(self, hours):
        last = self.memory.get_state("last_ping")
        return last is None or time.time() - float(last) >= hours * 3600

    def mark_pinged(self):
        self.memory.set_state("last_ping", time.time())

    async def ping_unverified(self, guild):
        if not self.enabled() or not self.pings_on():
            return 0
        channel = self.start_channel(guild)
        role = self.crew_role(guild)
        if channel is None or role is None:
            print("ping skipped: start channel or crew role missing")
            return 0
        sent = 0
        for batch in self.mention_batches(self.unverified(guild, role)):
            try:
                await channel.send(
                    "%s %s" % (" ".join(batch), PING_TEXT),
                    delete_after=PING_LIFETIME,
                    allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False),
                )
            except discord.HTTPException as err:
                print("ping skipped: %r" % err)
                return sent
            sent += len(batch)
        return sent

    async def verify(self, member):
        guild = member.guild
        role = self.crew_role(guild)
        if role is None:
            return False, "this server isn't set up yet, ask ned"
        if self.memory.has_answered(member.id):
            return await self.grant(member, role, "you're all set, your choice is saved. change it with /cinder optin or /cinder optout.")
        try:
            await member.send(CONSENT_TEXT, view=ConsentView(self))
        except discord.Forbidden:
            return False, DM_CLOSED
        except discord.HTTPException:
            return False, "couldn't DM you right now, try again in a bit"
        return await self.grant(member, role, "check your DMs, I asked you something quick. you can chat now.")

    async def grant(self, member, role, text):
        if role in member.roles:
            return True, text
        try:
            await member.add_roles(role, reason="Cinder verify")
        except discord.HTTPException:
            return False, "couldn't give you the role, ask ned"
        return True, text

    def choose(self, user_id, yes):
        self.memory.set_optin(user_id, yes)
        return YES_REPLY if yes else NO_REPLY

    async def on_join(self, member):
        if member.bot or not self.enabled():
            return None
        return await self.verify(member)


class VerifyView(discord.ui.View):
    def __init__(self, gate):
        super().__init__(timeout=None)
        self.gate = gate

    @discord.ui.button(label="Verify", style=discord.ButtonStyle.success, custom_id="cinder:verify")
    async def press(self, inter: discord.Interaction, button: discord.ui.Button):
        if inter.guild is None or inter.guild.id != self.gate.config.allowed_guild_id:
            await inter.response.send_message("not here", ephemeral=True)
            return
        await inter.response.defer(ephemeral=True)
        _, text = await self.gate.verify(inter.user)
        await inter.followup.send(text, ephemeral=True)


class ConsentView(discord.ui.View):
    def __init__(self, gate):
        super().__init__(timeout=None)
        self.gate = gate

    async def answer(self, inter, yes):
        text = self.gate.choose(inter.user.id, yes)
        await inter.response.edit_message(content=text, view=None)

    @discord.ui.button(label="Yes, train on me", style=discord.ButtonStyle.success, custom_id="cinder:yes")
    async def yes(self, inter: discord.Interaction, button: discord.ui.Button):
        await self.answer(inter, True)

    @discord.ui.button(label="No thanks", style=discord.ButtonStyle.secondary, custom_id="cinder:no")
    async def no(self, inter: discord.Interaction, button: discord.ui.Button):
        await self.answer(inter, False)
