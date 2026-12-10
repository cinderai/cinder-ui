import asyncio
import time

def asset_url(asset, size=256):
    if asset is None:
        return None
    try:
        return str(asset.with_size(size).url)
    except Exception:
        return str(getattr(asset, "url", "") or "") or None


class DiscordLive:
    def __init__(self, client, config, clock=time.monotonic):
        self.client = client
        self.config = config
        self.clock = clock
        self.held = {}

    def guild(self):
        gid = self.config.allowed_guild_id
        return self.client.get_guild(gid) if gid else None

    def text_channels(self):
        guild = self.guild()
        return [{"id": str(c.id), "name": c.name, "kind": "text"} for c in getattr(guild, "text_channels", []) or []]

    def voice_channels(self):
        guild = self.guild()
        out = []
        for c in getattr(guild, "voice_channels", []) or []:
            out.append({"id": str(c.id), "name": c.name, "kind": "voice", "people": [m.display_name for m in c.members if not m.bot]})
        return out

    def voice_people(self, channel_id):
        channel = self.client.get_channel(int(channel_id)) if channel_id else None
        out = []
        for m in getattr(channel, "members", []) or []:
            if m.bot:
                continue
            state = getattr(m, "voice", None)
            out.append({
                "name": m.display_name,
                "muted": bool(state and (state.self_mute or state.mute)),
                "deaf": bool(state and (state.self_deaf or state.deaf)),
            })
        return out

    def members(self, query="", limit=10):
        guild = self.guild()
        query = query.lower().strip()
        out = []
        for m in getattr(guild, "members", []) or []:
            if m.bot:
                continue
            names = [n for n in (m.display_name, m.name, getattr(m, "global_name", None)) if n]
            if query and not any(n.lower().startswith(query) for n in names):
                continue
            out.append({"id": str(m.id), "name": m.display_name})
            if len(out) >= limit:
                break
        return out

    def member_name(self, user_id):
        guild = self.guild()
        member = guild.get_member(int(user_id)) if guild else None
        return member.display_name if member else None

    async def typing(self, channel_id, seconds=8):
        channel = self.client.get_channel(int(channel_id)) or await self.client.fetch_channel(int(channel_id))

        async def hold():
            try:
                async with channel.typing():
                    await asyncio.sleep(seconds)
            except Exception as err:
                print("web: typing failed: %r" % err, flush=True)

        asyncio.ensure_future(hold())

    async def cached(self, key, fetch, ttl=60):
        hit = self.held.get(key)
        if hit and self.clock() - hit[0] < ttl:
            return hit[1]
        value = await fetch()
        self.held[key] = (self.clock(), value)
        return value

    def forget(self):
        self.held.clear()

    async def profile(self):
        user = self.client.user
        if user is None:
            return {}

        async def fetch_user():
            try:
                return await self.client.fetch_user(user.id)
            except Exception:
                return None

        async def fetch_app():
            try:
                return await self.client.application_info()
            except Exception:
                return None

        full = await self.cached("user", fetch_user)
        app = await self.cached("app", fetch_app)
        return {
            "id": str(user.id),
            "username": user.name,
            "global_name": getattr(user, "global_name", None),
            "avatar": asset_url(user.display_avatar),
            "banner": asset_url(getattr(full, "banner", None), 600),
            "bio": getattr(app, "description", None),
        }

    def guild_info(self):
        guild = self.guild()
        if guild is None:
            return None
        made = getattr(guild, "created_at", None)
        return {
            "name": guild.name,
            "id": str(guild.id),
            "members": guild.member_count,
            "humans": sum(1 for m in guild.members if not m.bot),
            "bots": sum(1 for m in guild.members if m.bot),
            "text_channels": len(guild.text_channels),
            "voice_channels": len(guild.voice_channels),
            "roles": len(guild.roles),
            "boost_tier": getattr(guild, "premium_tier", 0),
            "created": made.timestamp() if made else None,
            "owner": getattr(guild.owner, "display_name", None),
            "icon": asset_url(getattr(guild, "icon", None), 128),
        }

    async def ping_now(self):
        guild = self.guild()
        if guild is None:
            raise ValueError("not in the server")
        sent = await self.client.gate.ping_unverified(guild)
        self.client.gate.mark_pinged()
        return sent

    async def run_setup(self, undo=False):
        guild = self.guild()
        if guild is None:
            raise ValueError("not in the server")
        gate = self.client.gate
        if not gate.owner_id:
            gate.owner_id = getattr(self.client, "owner_cache", 0) or self.config.owner_id
        return await (gate.undo(guild) if undo else gate.setup(guild))
