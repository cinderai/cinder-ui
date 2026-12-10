import asyncio
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, REPO]

import det

KEEP_HEADERS = ("Content-Type", "Set-Cookie", "Location", "Allow", "Cache-Control", "Content-Security-Policy", "X-Frame-Options")


def read(path):
    lines = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    if not lines or lines[0].get("kind") != "meta":
        raise SystemExit("first line must be meta")
    return lines[0], lines[1:]


def build_config(meta):
    from config import Config
    fields = dict(meta.get("config") or {})
    fields.setdefault("db_path", ":memory:")
    return Config(**fields)


def result_of(x):
    return det.plain(x)


def dump_db(memory):
    out = {}
    tables = [r[0] for r in memory.db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    for name in tables:
        if name.startswith("sqlite_") or "_fts" in name:
            continue
        rows = memory.db.execute('SELECT * FROM "%s" ORDER BY rowid' % name).fetchall()
        out[name] = [det.plain(list(r)) for r in rows]
    return out


class Rig:
    def __init__(self, meta, setup):
        self.meta = meta
        self.log = det.Log()
        self.stdout = det.Lines()
        self.sql_random = None
        self.setup = setup

    async def build(self):
        import agent as agent_mod
        import core as core_mod
        import decide
        import gate as gate_mod
        import llm as llm_mod
        import services
        import tools as tools_mod
        from db import Memory

        errors = {"LLMError": llm_mod.LLMError, "ServiceError": services.ServiceError, "ValueError": ValueError,
                  "RuntimeError": RuntimeError, "TimeoutError": TimeoutError}
        meta = self.meta
        self.config = build_config(meta)
        self.self_id = meta.get("self_id", 99)
        self.memory = Memory(":memory:")
        self.memory.db.create_function("random", 0, self.sql_random)
        self.surface = det.Surface(self.log)
        self.llm = det.LLM(self.log, errors)
        self.deepseek = det.DeepSeek(self.log)
        self.image = det.Image(self.log, errors)
        self.voice = det.Voice(self.log)
        self.screen = det.Screen(self.log)
        self.tools = tools_mod.Tools(self.surface, self.memory, image=self.image, deepseek=self.deepseek, voice=self.voice,
                                     self_id=self.self_id, screen=self.screen)
        inner = self.tools.dispatch
        log = self.log

        async def dispatch(name, args, ctx):
            entry = log.add({"tool": name, "args": det.plain(args), "out": None})
            out = await inner(name, args, ctx)
            entry["out"] = out
            return out

        self.tools.dispatch = dispatch
        self.agent = agent_mod.Agent(self.llm, self.tools, meta.get("persona", "persona"), max_rounds=self.config.max_rounds)
        self.decider = decide.Decider(self.llm, cooldown=self.config.cooldown_seconds)
        self.core = core_mod.Cinder(self.config, self.memory, self.agent, self.decider, self.surface)
        self.gate = gate_mod.Gate(self.memory, self.config)
        self.guild = det.Guild(self.config.allowed_guild_id, [det.Role(1, "@everyone"), det.Role(77, gate_mod.ROLE_NAME)])
        self.http = None
        self.csrf = None
        self.cookies = {}
        for line in self.setup:
            self.apply(line)

    def apply(self, line):
        kind = line["kind"]
        if kind == "memory":
            getattr(self.memory, line["call"])(*line.get("args", []), **line.get("kwargs", {}))
        elif kind == "sql":
            self.memory.db.execute(line["sql"], line.get("args", []))
            self.memory.db.commit()
        elif kind == "surface":
            self.surface.restricted = set(line.get("restricted", []))
            self.surface.ranks = {int(k): v for k, v in (line.get("ranks") or {}).items()}
            if "voice_channel" in line:
                self.surface.voice_channel = line["voice_channel"]
        elif kind == "llm":
            self.llm.push(line)
        elif kind == "deepseek":
            self.deepseek.answers.append(line["answer"])
        elif kind == "image":
            self.image.results.append(line)
        else:
            raise SystemExit("unknown setup line %r" % kind)

    def member(self, ev):
        return det.Member(self.log, self.guild, ev["user_id"], ev.get("name", "x"), bot=ev.get("bot", False),
                          has_role=ev.get("has_role", False), dm=ev.get("dm", "open"))

    async def web(self):
        if self.http is None:
            import web
            from types import SimpleNamespace
            from aiohttp.test_utils import TestClient, TestServer
            root = tempfile.mkdtemp(prefix="cinder-parity-")
            for name, text in (("persona.md", self.meta.get("persona", "persona") + "\n"), ("appearance.md", "gray hair\n"), ("look.txt", "1girl, cat ears\n")):
                with open(os.path.join(root, name), "w") as f:
                    f.write(text)
            os.makedirs(os.path.join(root, "data"))
            client = SimpleNamespace(memory=self.memory, tools=self.tools, core=self.core, gpu=None, voice=None, reflector=None,
                                     gate=self.gate, surface=self.surface, user=SimpleNamespace(id=self.self_id), latency=0.05,
                                     owner_cache=self.config.owner_id, is_ready=lambda: True)

            async def smi():
                return "RTX, 6000, 16000, 12\n"

            async def apps():
                return "1234, /usr/bin/ollama, 5000\n"

            self.dash = web.Dash(client, self.config, self.config.web_key, self.config.base_path, smi=smi, apps=apps,
                                 live=det.Live(), root=root, data=os.path.join(root, "data"))
            import socket
            from aiohttp import TCPConnector
            from aiohttp.abc import AbstractResolver

            class Local(AbstractResolver):
                async def resolve(self, host, port=0, family=socket.AF_INET):
                    return [{"hostname": host, "host": "127.0.0.1", "port": port, "family": socket.AF_INET, "proto": 0, "flags": 0}]

                async def close(self):
                    pass

            self.http = TestClient(TestServer(web.build_app(self.dash), host="127.0.0.1"), connector=TCPConnector(resolver=Local()))
            await self.http.start_server()
        return self.http

    async def request(self, ev):
        c = await self.web()
        headers = {}
        for k, v in (ev.get("headers") or {}).items():
            if v == "$key":
                v = self.config.web_key
            elif v == "$csrf":
                v = self.csrf or ""
            headers[k] = v
        if self.cookies:
            headers["Cookie"] = "; ".join("%s=%s" % kv for kv in sorted(self.cookies.items()))
        kw = {"headers": headers, "allow_redirects": False}
        if "json" in ev:
            kw["data"] = json.dumps(ev["json"]).encode()
            headers.setdefault("Content-Type", "application/json")
        c.session.cookie_jar.clear()
        r = await c.request(ev.get("method", "GET"), ev["path"], **kw)
        body = await r.read()
        out = {"status": r.status, "headers": {}}
        for h in KEEP_HEADERS:
            vals = r.headers.getall(h, [])
            if vals:
                out["headers"][h] = vals[0] if len(vals) == 1 else vals
        for morsel in r.cookies.values():
            self.cookies[morsel.key] = morsel.value
        if r.content_type == "application/json" and body:
            out["json"] = json.loads(body)
            if isinstance(out["json"], dict) and isinstance(out["json"].get("csrf"), str):
                self.csrf = out["json"]["csrf"]
        else:
            out["text"] = body.decode("utf-8", "replace")
        return out

    async def event(self, ev):
        import feedback
        from core import Incoming
        t = ev["type"]
        if t == "message":
            return await self.core.on_message(Incoming(**ev["msg"]))
        if t == "steer":
            return self.core.steer(ev["channel_id"], ev["hint"])
        if t == "nudge":
            return await self.core.nudge(ev["channel_id"], ev["hint"])
        if t == "reaction":
            return feedback.react(self.memory, ev["message_id"], ev["channel_id"], ev["user_id"], ev["emoji"], ev["added"],
                                  owner_id=self.config.owner_id, self_id=self.self_id, author_id=self.self_id)
        if t == "verify":
            return await self.gate.verify(self.member(ev))
        if t == "join":
            return await self.gate.on_join(self.member(ev))
        if t == "consent":
            return self.gate.choose(ev["user_id"], ev["yes"])
        if t == "http":
            return await self.request(ev)
        if t == "tick":
            await asyncio.sleep(ev["seconds"])
            return None
        raise SystemExit("unknown event %r" % t)

    async def run(self, events):
        steps = []
        real = sys.stdout
        sys.stdout = self.stdout
        try:
            await self.build()
            self.log.take()
            self.stdout.take()
            for ev in events:
                if ev.get("kind") != "event":
                    self.apply(ev)
                    continue
                try:
                    result = result_of(await self.event(ev))
                except Exception as err:
                    result = {"raised": repr(err)}
                steps.append({"event": ev, "result": result, "log": self.log.take(), "stdout": self.stdout.take()})
            if self.http is not None:
                await self.http.close()
        finally:
            sys.stdout = real
        return steps


def main(argv):
    scenario, out = argv
    meta, rest = read(scenario)
    sql_random = det.install(meta.get("seed", 1), meta.get("start", det.START), meta.get("mono", det.MONO), meta.get("env"))
    setup = []
    events = []
    for line in rest:
        (events if events or line["kind"] == "event" else setup).append(line)
    rig = Rig(meta, setup)
    rig.sql_random = sql_random
    loop = det.new_loop()
    asyncio.set_event_loop(loop)
    try:
        steps = loop.run_until_complete(rig.run(events))
    finally:
        loop.close()
    golden = {"scenario": meta["name"], "schemas": rig.log.schemas, "steps": steps, "db": dump_db(rig.memory)}
    with open(out, "w", encoding="utf-8") as f:
        f.write(json.dumps(golden, sort_keys=True, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    main(sys.argv[1:])
