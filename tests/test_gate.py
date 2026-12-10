import asyncio
from types import SimpleNamespace

import discord

from gate import CONSENT_TEXT, DM_CLOSED, ROLE_NAME, Gate


def run(coro):
    return asyncio.run(coro)


class Role:
    def __init__(self, id, name):
        self.id = id
        self.name = name


class Channel:
    def __init__(self, id, name, can_manage=True):
        self.id = id
        self.name = name
        self.can_manage = can_manage
        self.overwrites = {}
        self.sent = []
        self.messages = {}
        self.position = 3
        self.deleted = False
        self.pinned = []
        self.lifetimes = []
        self.fail_send = None

    def overwrites_for(self, target):
        found = self.overwrites.get(target.id)
        if found is None:
            return discord.PermissionOverwrite()
        return discord.PermissionOverwrite.from_pair(*found.pair())

    async def set_permissions(self, target, overwrite=None, reason=None):
        if overwrite is None:
            self.overwrites.pop(target.id, None)
        else:
            self.overwrites[target.id] = overwrite

    def permissions_for(self, member):
        return SimpleNamespace(manage_roles=self.can_manage)

    async def send(self, text, view=None, delete_after=None, allowed_mentions=None):
        if self.fail_send:
            raise self.fail_send
        self.sent.append(text)
        self.lifetimes.append(delete_after)
        message = SimpleNamespace(id=900 + len(self.sent), delete=self.noop, pin=self.pin_message)
        self.messages[message.id] = message
        return message

    async def pin_message(self):
        self.pinned.append(len(self.sent))

    async def edit(self, position=None, reason=None):
        self.position = position

    async def delete(self, reason=None):
        self.deleted = True

    async def noop(self):
        pass

    async def fetch_message(self, id):
        return self.messages[id]


class Member:
    def __init__(self, id, name="x", dm_error=None, bot=False):
        self.id = id
        self.display_name = name
        self.bot = bot
        self.roles = []
        self.dms = []
        self.dm_error = dm_error
        self.guild = None

    async def send(self, text, view=None):
        if self.dm_error:
            raise self.dm_error
        self.dms.append((text, view))

    async def add_roles(self, role, reason=None):
        self.roles.append(role)

    async def remove_roles(self, role, reason=None):
        self.roles.remove(role)


class Guild:
    def __init__(self, text, voice):
        self.id = 1
        self.text_channels = text
        self.voice_channels = voice
        self.default_role = Role(1, "@everyone")
        self.roles = [self.default_role]
        self.me = Member(99, "cinder")
        self.owner = Member(5, "ned")
        self.by_id = {99: self.me, 5: self.owner}
        for m in self.by_id.values():
            m.guild = self

    async def create_text_channel(self, name, overwrites=None, position=None, reason=None):
        channel = Channel(300 + len(self.text_channels), name)
        channel.position = position
        channel.overwrites = {t.id: o for t, o in (overwrites or {}).items()}
        self.text_channels.append(channel)
        return channel

    @property
    def members(self):
        return list(self.by_id.values())

    async def create_role(self, name, reason=None):
        role = Role(500 + len(self.roles), name)
        self.roles.append(role)
        return role

    def get_member(self, id):
        return self.by_id.get(id)

    def get_channel(self, id):
        for c in self.text_channels + self.voice_channels:
            if c.id == id:
                return c

    def join(self, member):
        member.guild = self
        self.by_id[member.id] = member
        return member


def start_of(guild):
    return next(c for c in guild.text_channels if c.name == "start-here")


def forbidden():
    return discord.Forbidden(SimpleNamespace(status=403, reason="no"), "cannot dm")


def build(memory):
    guild = Guild([Channel(10, "general"), Channel(11, "rules"), Channel(12, "locked", can_manage=False)], [Channel(20, "vc")])
    gate = Gate(memory, SimpleNamespace(owner_id=5, allowed_guild_id=1))
    return gate, guild


def test_setup_locks(memory):
    gate, guild = build(memory)
    report = run(gate.setup(guild))
    role = gate.crew_role(guild)
    general = guild.text_channels[0]
    assert general.overwrites[1].send_messages is False
    assert general.overwrites[role.id].send_messages is True
    assert guild.voice_channels[0].overwrites[1].speak is False
    assert guild.text_channels[2].overwrites == {}
    assert "skipped" in report and "locked" in report
    assert role in guild.me.roles and role in guild.owner.roles


def test_setup_twice(memory):
    gate, guild = build(memory)
    run(gate.setup(guild))
    rows = memory.gate_changes()
    start = start_of(guild)
    sent = len(start.sent)
    report = run(gate.setup(guild))
    assert "nothing changed" in report
    assert memory.gate_changes() == rows
    assert len(start.sent) == sent
    assert [c.name for c in guild.text_channels].count("start-here") == 1
    assert sum(r.name == ROLE_NAME for r in guild.roles) == 1


def test_undo(memory):
    gate, guild = build(memory)
    general = guild.text_channels[0]
    general.overwrites[1] = discord.PermissionOverwrite(add_reactions=True, view_channel=True)
    run(gate.setup(guild))
    assert general.overwrites[1].add_reactions is False
    run(gate.undo(guild))
    assert general.overwrites[1].add_reactions is True
    assert general.overwrites[1].view_channel is True
    assert general.overwrites[1].send_messages is None
    assert guild.text_channels[1].overwrites == {}
    assert guild.voice_channels[0].overwrites == {}
    assert memory.gate_changes() == []
    assert not gate.enabled()
    assert gate.crew_role(guild) not in guild.me.roles


def test_dm_ok(memory):
    gate, guild = build(memory)
    run(gate.setup(guild))
    member = guild.join(Member(7))
    ok, _ = run(gate.verify(member))
    assert ok
    assert gate.crew_role(guild) in member.roles
    assert member.dms[0][0] == CONSENT_TEXT
    assert "never logged" not in CONSENT_TEXT


def test_dm_forbidden(memory):
    gate, guild = build(memory)
    run(gate.setup(guild))
    member = guild.join(Member(7, dm_error=forbidden()))
    ok, text = run(gate.verify(member))
    assert not ok and text == DM_CLOSED
    assert member.roles == []


def test_join(memory):
    gate, guild = build(memory)
    assert run(gate.on_join(guild.join(Member(8)))) is None
    run(gate.setup(guild))
    good = guild.join(Member(7))
    bad = guild.join(Member(9, dm_error=forbidden()))
    run(gate.on_join(good))
    run(gate.on_join(bad))
    assert gate.crew_role(guild) in good.roles
    assert bad.roles == []
    run(gate.on_join(guild.join(Member(10, bot=True))))


def test_choose(memory):
    gate, guild = build(memory)
    assert not memory.has_answered(7)
    gate.choose(7, True)
    gate.choose(8, False)
    assert memory.is_opted_in(7) and not memory.is_opted_in(8)
    assert memory.has_answered(7) and memory.has_answered(8)


def test_no_not_asked_again(memory):
    gate, guild = build(memory)
    run(gate.setup(guild))
    member = guild.join(Member(8))
    run(gate.verify(member))
    gate.choose(8, False)
    again = guild.join(Member(8, dm_error=forbidden()))
    again.guild = guild
    again.roles = []
    ok, _ = run(gate.verify(again))
    assert ok and again.dms == []
    assert gate.crew_role(guild) in again.roles


def test_optout_logs(memory):
    memory.log_message(10, 7, "mia", "hello there")
    memory.log_message(10, 8, "joe", "hi")
    memory.log_message(10, 99, "Cinder", "yo", is_bot=True)
    memory.set_optin(7, True)
    assert memory.forget_user(7) == 1
    assert memory.count("messages") == 2
    assert not memory.is_opted_in(7)
    assert memory.search("hello") == []


def test_start_channel(memory):
    gate, guild = build(memory)
    run(gate.setup(guild))
    start = start_of(guild)
    assert start.position == 0
    assert start.overwrites[1].send_messages is False
    assert start.overwrites[1].view_channel is True
    assert start.overwrites[99].send_messages is True
    assert start.overwrites[5].send_messages is True
    assert len(start.sent) == 1 and start.pinned == [1]
    assert "Privacy Settings" in start.sent[0] and "Verify" in start.sent[0]
    assert gate.crew_role(guild).id not in start.overwrites


def test_undo_start_channel(memory):
    gate, guild = build(memory)
    run(gate.setup(guild))
    start = start_of(guild)
    run(gate.undo(guild))
    assert start.deleted
    assert memory.get_state("start_created") is None
    assert not gate.enabled()


def test_undo_keeps_old_start(memory):
    gate, guild = build(memory)
    mine = Channel(77, "start-here")
    mine.position = 0
    guild.text_channels.append(mine)
    run(gate.setup(guild))
    assert mine.sent
    run(gate.undo(guild))
    assert not mine.deleted


def ready(memory, count):
    gate, guild = build(memory)
    run(gate.setup(guild))
    members = [guild.join(Member(1000 + i)) for i in range(count)]
    return gate, guild, members


def test_ping_unverified(memory):
    gate, guild, members = ready(memory, 3)
    members[0].roles.append(gate.crew_role(guild))
    guild.join(Member(2000, bot=True))
    start = start_of(guild)
    before = len(start.sent)
    assert run(gate.ping_unverified(guild)) == 2
    text = start.sent[before]
    assert "<@1001>" in text and "<@1002>" in text
    assert "<@1000>" not in text and "<@5>" not in text and "<@99>" not in text and "<@2000>" not in text


def test_ping_deleted(memory):
    gate, guild, _ = ready(memory, 1)
    start = start_of(guild)
    run(gate.ping_unverified(guild))
    assert start.lifetimes[-1] is not None and 0 < start.lifetimes[-1] <= 10


def test_ping_split(memory):
    gate, guild, _ = ready(memory, 200)
    start = start_of(guild)
    before = len(start.sent)
    assert run(gate.ping_unverified(guild)) == 200
    parts = start.sent[before:]
    assert len(parts) == 3
    assert all(p.count("<@") <= 90 and len(p) <= 2000 for p in parts)


def test_pings_off(memory):
    gate, guild, _ = ready(memory, 3)
    start = start_of(guild)
    before = len(start.sent)
    assert gate.pings_on()
    gate.set_pings(False)
    assert run(gate.ping_unverified(guild)) == 0
    assert len(start.sent) == before
    gate.set_pings(True)
    assert run(gate.ping_unverified(guild)) == 3


def test_ping_failures(memory):
    gate, guild, _ = ready(memory, 2)
    start = start_of(guild)
    start.fail_send = forbidden()
    assert run(gate.ping_unverified(guild)) == 0
    guild.text_channels.remove(start)
    assert run(gate.ping_unverified(guild)) == 0
