from initiative import PRESETS, Initiative


def fail(status, message):
    from web_api import Fail
    return Fail(status, message)


class TalkRoutes:
    def talk(self):
        found = getattr(self.core, "initiative", None)
        if found is None:
            found = getattr(self, "talk_spare", None)
            if found is None or found.memory is not self.memory:
                found = self.talk_spare = Initiative(self.memory)
        return found

    async def talk_tab(self, request):
        init = self.talk()
        data = init.board()
        for row in data["log"]:
            row["channel"] = self.channel_name(row["channel_id"]) if row["channel_id"] else ""
            row["channel_id"] = str(row["channel_id"])
        return self.reply(data)

    async def talk_set(self, request):
        data = await self.body(request)
        init = self.talk()
        if "on" in data:
            init.set_on(self.flag(data, "on"))
        if "preset" in data:
            if data["preset"] not in PRESETS:
                raise fail(400, "preset is quiet, normal or chatty")
            init.set_preset(data["preset"])
        caps = data.get("caps")
        if caps is not None:
            if not isinstance(caps, dict):
                raise fail(400, "caps must be an object")
            try:
                init.set_caps(caps)
            except ValueError as err:
                raise fail(400, str(err))
        print("web: talk settings changed", flush=True)
        return self.reply({"ok": True, "talk": init.board()})

    async def talk_unquiet(self, request):
        await self.body(request)
        init = self.talk()
        init.unquiet(why="dashboard")
        return self.reply({"ok": True, "quiet": init.quiet()})
