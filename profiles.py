import re
import time
import unicodedata

import discord

from tools import INVITE, MASS, echoes, has_slur, squash
from webtools import Fetcher, get_image, is_url, sniff, switch_command, switch_on

BIO_MAX = 400
STATUS_MAX = 128
PRONOUNS_MAX = 40
AVATAR_MIN = 2 * 1024
AVATAR_MAX = 8 * 1024 * 1024
AVATAR_TYPES = {"image/png": "png", "image/jpeg": "jpeg", "image/gif": "gif"}
KIND_GAP = 600
NAMES_PER_HOUR = 2
STATUS_KINDS = ("playing", "listening", "watching", "custom")

HIDDEN = re.compile(r"[​-‏ - ⁠-⁯﻿]")
RESERVED = re.compile(r"discord|everyone|\bhere\b|clyde|wumpus|system|official|admin|moderator|\bmods?\b|staff|support|owner", re.I)

TABLE = """
CREATE TABLE IF NOT EXISTS profile_log (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    value TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    user_name TEXT NOT NULL,
    guild_id INTEGER NOT NULL,
    ts REAL NOT NULL
);
"""


def plain(text):
    return HIDDEN.sub("", unicodedata.normalize("NFKC", str(text))).strip()


LEWD = re.compile(r"\b(penis|dick|cock|pussy|vagina|cum|cumming|porn|porno|nsfw|nude|nudes|naked|boob|boobs|tits|titties|anal|blowjob|handjob|dildo|horny|sex|sexy|erotic|hentai|onlyfans|rape)\b", re.I)


def check_text(text):
    text = plain(text)
    if has_slur(text):
        raise ValueError("can't use that word")
    if LEWD.search(text):
        raise ValueError("keep your profile clean, nothing sexual")
    if MASS.search(text):
        raise ValueError("no @everyone or @here")
    if INVITE.search(text):
        raise ValueError("no invite links")
    return text


def add_pronouns(agent, memory):
    plain_prompt = agent.system_prompt

    def prompt(notes=""):
        said = memory.get_state("pronouns")
        if said:
            notes = (notes + "\n\n" if notes else "") + "Your pronouns are %s." % said
        return plain_prompt(notes)

    agent.system_prompt = prompt
    return agent


def short(text, size=80):
    return text if len(text) <= size else text[:size - 3].rstrip() + "..."


def profile_command(memory, is_owner, mode):
    return switch_command(memory, "profile_on", "profile changes", is_owner, mode)


class Account:
    def __init__(self, client):
        self.client = client

    async def presence(self, kind, text):
        if kind == "custom":
            activity = discord.CustomActivity(name=text)
        elif kind == "playing":
            activity = discord.Game(name=text)
        else:
            activity = discord.Activity(type=getattr(discord.ActivityType, kind), name=text)
        await self.client.change_presence(activity=activity)

    async def edit(self, **fields):
        await self.client.user.edit(**fields)

    async def bio(self, text):
        await self.client.http.edit_application_info(reason=None, payload={"description": text})

    def names(self):
        guild = self.client.get_guild(self.client.config.allowed_guild_id)
        found = set()
        for member in guild.members if guild else ():
            if member.id == self.client.user.id:
                continue
            found.update(n for n in (member.name, member.global_name, member.nick) if n)
        return found


class Profile:
    def __init__(self, memory, fetcher=None, account=None):
        self.memory = memory
        self.fetcher = fetcher or Fetcher()
        self.account = account
        self.tools = None
        self.memory.db.executescript(TABLE)
        self.memory.db.commit()

    def handlers(self):
        return {
            "set_status": self.set_status,
            "set_bio": self.set_bio,
            "set_avatar_from_url": self.set_avatar_from_url,
            "set_banner_from_url": self.set_banner_from_url,
            "set_username": self.set_username,
            "set_pronouns": self.set_pronouns,
        }

    def now(self):
        return self.tools.clock() if self.tools else time.time()

    def changes(self, kind, since):
        row = self.memory.db.execute("SELECT COUNT(*) FROM profile_log WHERE kind=? AND ts>?", (kind, since)).fetchone()
        return row[0]

    def last_change(self, kind):
        row = self.memory.db.execute("SELECT MAX(ts) FROM profile_log WHERE kind=?", (kind,)).fetchone()
        return row[0]

    def history(self, limit=20):
        rows = self.memory.db.execute("SELECT * FROM profile_log ORDER BY ts DESC, id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def wait_left(self, kind):
        last = self.last_change(kind)
        return 0 if last is None else max(0, KIND_GAP - (self.now() - last))

    def names_left(self):
        return max(0, NAMES_PER_HOUR - self.changes("username", self.now() - 3600))

    def gate(self, kind, ctx=None, web=False):
        owner = bool(getattr(ctx, "owner", False))
        if not owner and not switch_on(self.memory, "profile_on"):
            return "profile changes are off right now, ned has to turn them on"
        if web and not switch_on(self.memory, "web_on"):
            return "web access is off right now, so I can't grab pictures from links"
        if self.account is None:
            return "can't reach my discord profile right now"
        left = self.wait_left(kind)
        if left and not (owner and getattr(ctx, "force", False)):
            return "changed my %s too recently, try again in %d minutes" % (kind, left // 60 + 1)
        if kind == "username" and not self.names_left():
            return "discord only lets me rename twice an hour"
        return None

    async def done(self, ctx, kind, value, line):
        self.memory.db.execute(
            "INSERT INTO profile_log(kind, value, user_id, user_name, guild_id, ts) VALUES (?,?,?,?,?,?)",
            (kind, value, ctx.author_id, ctx.author_name or "", ctx.guild_id, self.now()),
        )
        self.memory.db.commit()
        if not ctx.channel_id:
            return "done: %s" % line
        if self.tools is not None and self.tools.surface is not None:
            message_id = await self.tools.surface.send(ctx.channel_id, line)
            self.tools.log_own(ctx, line, message_id)
        return "done, and I said so in chat: %s" % line

    def pronouns(self):
        return self.memory.get_state("pronouns") or ""

    def bio_with_pronouns(self, bio, pronouns):
        full = bio.strip()
        if pronouns:
            full = (full + "\n" if full else "") + "pronouns: " + pronouns
        if len(full) > BIO_MAX:
            raise ValueError("bio is too long, keep it under %d characters with the pronouns line" % (BIO_MAX - len(pronouns) - 12))
        return full

    async def restore(self):
        kind = self.memory.get_state("status_kind")
        text = self.memory.get_state("status_text")
        if self.account is not None and kind and text:
            await self.account.presence(kind, text)

    async def set_status(self, ctx, text, kind="custom"):
        kind = str(kind).lower().strip()
        if kind not in STATUS_KINDS:
            raise ValueError("kind must be one of " + ", ".join(STATUS_KINDS))
        text = check_text(text)
        if not text or len(text) > STATUS_MAX:
            raise ValueError("status has to be 1 to %d characters" % STATUS_MAX)
        refused = self.gate("status", ctx)
        if refused:
            return refused
        await self.account.presence(kind, text)
        self.memory.set_state("status_kind", kind)
        self.memory.set_state("status_text", text)
        shown = text if kind == "custom" else "%s %s" % (kind, text)
        return await self.done(ctx, "status", "%s: %s" % (kind, text), "changed my status to %s" % short(shown))

    async def set_bio(self, ctx, text):
        text = check_text(text)
        if not text:
            raise ValueError("empty bio")
        full = self.bio_with_pronouns(text, self.pronouns())
        refused = self.gate("bio", ctx)
        if refused:
            return refused
        await self.account.bio(full)
        self.memory.set_state("bio", text)
        return await self.done(ctx, "bio", full, "changed my bio to: %s" % short(text))

    async def picture(self, ctx, url, kind):
        if not is_url(url):
            raise ValueError("give me a direct http or https link to a png, jpeg or gif")
        refused = self.gate(kind, ctx, web=True)
        if refused:
            return refused
        page, _ = await get_image(self.fetcher, str(url).strip(), AVATAR_TYPES, AVATAR_MIN, AVATAR_MAX)
        await self.account.edit(**{kind: page.data})
        return await self.done(ctx, kind, page.url, "changed my %s" % ("pfp" if kind == "avatar" else kind))

    async def set_picture(self, ctx, kind, data):
        if kind not in ("avatar", "banner"):
            raise ValueError("avatar or banner only")
        if sniff(data) not in AVATAR_TYPES.values():
            raise ValueError("png, jpeg or gif only")
        if not AVATAR_MIN <= len(data) <= AVATAR_MAX:
            raise ValueError("pictures have to be %d KB to %d MB" % (AVATAR_MIN // 1024, AVATAR_MAX // 1024 // 1024))
        refused = self.gate(kind, ctx)
        if refused:
            return refused
        await self.account.edit(**{kind: data})
        return await self.done(ctx, kind, "upload (%d KB)" % (len(data) // 1024), "changed my %s" % ("pfp" if kind == "avatar" else kind))

    async def set_avatar_from_url(self, ctx, url):
        return await self.picture(ctx, url, "avatar")

    async def set_banner_from_url(self, ctx, url):
        return await self.picture(ctx, url, "banner")

    def check_name(self, name):
        name = check_text(name)
        if has_slur(squash(name)):
            raise ValueError("can't use that word")
        if not 2 <= len(name) <= 32:
            raise ValueError("usernames are 2 to 32 characters")
        if RESERVED.search(name) or re.search(r"[@#:]|```", name):
            raise ValueError("can't use that name")
        mine = squash(name)
        for other in self.account.names() if self.account else ():
            theirs = squash(other)
            if theirs and (mine == theirs or echoes(name, other) or (len(theirs) >= 3 and theirs in mine)):
                raise ValueError("that's too close to %s's name" % other)
        return name

    async def set_username(self, ctx, name):
        refused = self.gate("username", ctx)
        if refused:
            return refused
        name = self.check_name(name)
        await self.account.edit(username=name)
        return await self.done(ctx, "username", name, "changed my name to %s" % name)

    async def set_pronouns(self, ctx, text):
        text = check_text(text)
        if not text or len(text) > PRONOUNS_MAX or not re.fullmatch(r"[\w/ ,.'-]+", text):
            raise ValueError("pronouns should be short, like she/her")
        refused = self.gate("pronouns", ctx)
        if refused:
            return refused
        self.memory.set_state("pronouns", text)
        self.memory.db.execute("DELETE FROM facts WHERE text LIKE 'my pronouns are %'")
        self.memory.db.commit()
        self.memory.add_fact("my pronouns are %s" % text)
        note = ""
        bio = self.memory.get_state("bio")
        if bio and self.gate("bio", ctx) is None:
            try:
                full = self.bio_with_pronouns(bio, text)
                await self.account.bio(full)
                self.memory.db.execute(
                    "INSERT INTO profile_log(kind, value, user_id, user_name, guild_id, ts) VALUES (?,?,?,?,?,?)",
                    ("bio", full, ctx.author_id, ctx.author_name or "", ctx.guild_id, self.now()),
                )
                self.memory.db.commit()
            except ValueError:
                note = " (bio too long to add them there)"
            except Exception:
                note = " (couldn't update my bio with them)"
        return await self.done(ctx, "pronouns", text, "my pronouns are %s now%s" % (text, note))
