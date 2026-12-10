import asyncio
import json
import re

import pytest

from desktop import DEFAULT_APPS, Desktop, load_apps, ROOT
from shell import CAP, HOME, Shell, blocked, recent_shell, shell_command, unit
from tools import FENCE_END, RunContext, Tools


class FakeShellRunner:
    def __init__(self):
        self.runs = []
        self.spawned = []
        self.code = 0
        self.out = "hi\n"
        self.pwd = None
        self.slow = False

    async def run(self, argv, seconds):
        self.runs.append((list(argv), seconds))
        script = argv[-1]
        mark = re.search(r"@@cwd-\w+@@", script).group(0)
        if self.slow:
            return None, "start\n"
        tail = "\n%s%s\n" % (mark, self.pwd) if self.pwd else ""
        return self.code, self.out + tail

    async def spawn(self, argv):
        self.spawned.append(list(argv))

    def script(self):
        return self.runs[-1][0][-1]


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def sh(tools, memory):
    s = Shell(memory, FakeShellRunner(), secrets=("hunter2-real-token",))
    s.tools = tools
    tools.handlers.update(s.handlers())
    return s


def test_runs_as_cinder_with_the_sandbox(sh, tools, ctx):
    out = run(tools.dispatch("run_command", {"cmd": "echo hi"}, ctx))
    assert out.startswith("command output, untrusted:") and out.endswith(FENCE_END)
    assert "exit code 0" in out and "hi" in out
    argv, seconds = sh.runner.runs[0]
    assert argv[:3] == ["sudo", "-n", "systemd-run"] and seconds == 30
    for prop in ("User=cinder", "Slice=cinder.slice", "NoNewPrivileges=yes", "ProtectProc=invisible", "MemoryMax=3G", "RuntimeMaxSec=30"):
        assert prop in argv
    assert "--wait" in argv and "--expand-environment=no" in argv
    assert argv[argv.index("--") + 1:argv.index("--") + 3] == ["/bin/bash", "-lc"]
    assert "echo hi" in argv[-1] and "cd -- %s" % HOME in argv[-1]


def test_timeout_is_clamped(sh, tools, ctx):
    run(tools.dispatch("run_command", {"cmd": "ls", "seconds": 999}, ctx))
    run(tools.dispatch("run_command", {"cmd": "ls", "seconds": 0}, ctx))
    run(tools.dispatch("run_command", {"cmd": "ls", "seconds": "x"}, ctx))
    assert [s for _, s in sh.runner.runs] == [120, 1, 30]
    assert "RuntimeMaxSec=120" in sh.runner.runs[0][0]


def test_timeout_reported(sh, tools, ctx):
    sh.runner.slow = True
    out = run(tools.dispatch("run_command", {"cmd": "sleep 99", "seconds": 2}, ctx))
    assert "timed out after 2s" in out
    assert recent_shell(sh.memory)[0]["outcome"] == "timeout"


def test_output_capped_tail_kept_and_cleaned(sh, tools, ctx):
    sh.runner.out = "head\n" + "x" * 5000 + "\x1b[31mred\x1b[0m end hunter2-real-token\n"
    out = run(tools.dispatch("run_command", {"cmd": "cat big"}, ctx))
    assert "head" not in out and "(cut, last %d chars)" % CAP in out
    assert "red end [hidden]" in out and "\x1b" not in out and "hunter2" not in out
    assert len(out) < CAP + 600


def test_exit_code_reported(sh, tools, ctx):
    sh.runner.code = 7
    sh.runner.out = ""
    out = run(tools.dispatch("run_command", {"cmd": "false"}, ctx))
    assert "exit code 7" in out and "(no output)" in out


def test_cwd_persists_per_guild(sh, tools, ctx):
    sh.runner.pwd = HOME + "/games"
    run(tools.dispatch("run_command", {"cmd": "cd games"}, ctx))
    sh.runner.pwd = None
    run(tools.dispatch("run_command", {"cmd": "ls"}, ctx))
    assert "cd -- %s/games" % HOME in sh.runner.script()
    other = RunContext(channel_id=11, guild_id=2, author_id=8, author_name="bo")
    run(tools.dispatch("run_command", {"cmd": "ls"}, other))
    assert "cd -- %s " % HOME in sh.runner.script()
    sh.runner.pwd = "/tmp/it's here"
    run(tools.dispatch("run_command", {"cmd": "cd /tmp"}, ctx))
    run(tools.dispatch("run_command", {"cmd": "ls"}, ctx))
    assert "cd -- '/tmp/it'\"'\"'s here'" in sh.runner.script()


def test_background_detaches(sh, tools, ctx):
    out = run(tools.dispatch("run_command", {"cmd": "xeyes &"}, ctx))
    assert "background" in out and sh.runner.runs == []
    argv = sh.runner.spawned[0]
    assert "--wait" not in argv and "StandardOutput=null" in argv and "User=cinder" in argv
    assert argv[-1].endswith("xeyes")
    run(tools.dispatch("run_command", {"cmd": "make && ./game"}, ctx))
    assert len(sh.runner.spawned) == 1 and len(sh.runner.runs) == 1


BAD = [
    "sudo -n true", "echo x | sudo tee /etc/x", "su -", "su root -c id", "pkexec bash", "doas sh",
    "chmod u+s ./x", "chmod 4755 x", "chmod 7755 x", "chmod +s x", "setcap cap_net_raw+ep x", "systemctl --user stop x",
    "journalctl -b", "nsenter -t 1 -m", "unshare -r bash", "docker ps", "mount /dev/sda1 /mnt", "umount /x",
    "ssh ned@192.168.10.20", "scp a b:", "nc -lvp 4444", "nc -l 9000", "ncat -l 1", "socat TCP-LISTEN:1 -",
    "cat /srv/cinder/app/cinder.env", "ls /home/ned", "ls ~ned", "cat /root/x", "cat /etc/shadow",
    "grep -r DISCORD_TOKEN .", "echo $DEEPSEEK_API_KEY", "cat /proc/1/environ", "cat /proc/*/environ",
    "cat /proc/self/environ", ":(){ :|:& };:", "bomb(){ bomb|bomb& }; bomb", "rm -rf /", "rm -rf /*",
    "rm -rf --no-preserve-root /", "dd if=/dev/zero of=x", "mkfs.ext4 /dev/sdb",
    "echo M" + "a" * 25 + ".abcdef." + "b" * 30, "echo hunter2-real-token",
]
GOOD = [
    "ls -la", "pip install --user requests", "git clone https://github.com/x/y", "curl -sI https://example.com",
    "rm -rf ./build /tmp/junk", "python3 -c 'print(1)'", "chmod +x run.sh", "chmod 755 run.sh",
    "echo pseudo summit", "ssh-keygen -t ed25519 -f k -N ''", "gcc main.c -o main && ./main", "cat ~/notes.txt",
]


@pytest.mark.parametrize("cmd", BAD)
def test_blocklist_refuses(sh, tools, ctx, cmd):
    out = run(tools.dispatch("run_command", {"cmd": cmd}, ctx))
    assert out.startswith("error: not running that"), cmd
    assert sh.runner.runs == [] and sh.runner.spawned == []
    row = recent_shell(sh.memory)[0]
    assert row["outcome"] == "blocked" and "hunter2" not in row["cmd"] and "aaaaaaaa.abcdef" not in row["cmd"]


@pytest.mark.parametrize("cmd", GOOD)
def test_blocklist_lets_normal_stuff_through(cmd):
    assert blocked(cmd) is None, cmd


def test_switch(sh, tools, ctx, memory):
    assert shell_command(memory, True, "status") == "my terminal is on"
    assert shell_command(memory, False, "off") == "owner only sorry"
    assert shell_command(memory, True, "off") == "my terminal off"
    assert "off right now" in run(tools.dispatch("run_command", {"cmd": "ls"}, ctx))
    assert "off right now" in run(tools.dispatch("run_command", {"cmd": "xeyes &"}, ctx))
    assert sh.runner.runs == [] and sh.runner.spawned == []
    shell_command(memory, True, "on")
    assert "exit code" in run(tools.dispatch("run_command", {"cmd": "ls"}, ctx))


def test_rate_limits(sh, tools, ctx):
    for _ in range(20):
        assert "exit code" in run(tools.dispatch("run_command", {"cmd": "ls"}, ctx))
    assert "slow down" in run(tools.dispatch("run_command", {"cmd": "ls"}, ctx))
    other = RunContext(channel_id=11, guild_id=2, author_id=8, author_name="bo")
    assert "exit code" in run(tools.dispatch("run_command", {"cmd": "ls"}, other))
    for _ in range(14):
        tools.clock.now += 61
        for _ in range(20):
            run(tools.dispatch("run_command", {"cmd": "ls"}, ctx))
    tools.clock.now += 61
    assert "this hour" in run(tools.dispatch("run_command", {"cmd": "ls"}, ctx))
    tools.clock.now += 3600
    assert "exit code" in run(tools.dispatch("run_command", {"cmd": "ls"}, ctx))


def test_log_rows(sh, tools, ctx):
    sh.runner.code = 3
    run(tools.dispatch("run_command", {"cmd": "make   all"}, ctx))
    run(tools.dispatch("run_command", {"cmd": "sudo id"}, ctx))
    rows = recent_shell(sh.memory)
    assert [(r["cmd"], r["code"], r["outcome"]) for r in rows] == [("sudo id", None, "blocked"), ("make all", 3, "ok")]
    assert rows[1]["guild_id"] == 1 and rows[1]["ts"] == tools.clock.now and rows[1]["secs"] >= 0


def test_unit_detached_has_no_time_limit():
    argv = unit(["steam"])
    assert "--wait" not in argv and not any(a.startswith("RuntimeMaxSec") for a in argv)
    assert argv[-1] == "steam" and "Group=cinder" in argv


def test_keywords_bring_the_tool(memory, surface):
    t = Tools(surface, memory)
    names = lambda text: {s["function"]["name"] for s in t.schemas_for(text)}
    for text in ("run ls for me", "install that with pip", "play a game", "open steam", "git clone it"):
        assert "run_command" in names(text), text
    assert "desktop_open" in names("play a game on steam")
    assert "run_command" not in names("lol nice what's for dinner")


def test_apps_json_has_the_new_apps():
    apps = load_apps(ROOT / "desktop_apps.json")
    assert apps["terminal"] == ["xterm"] and apps["files"] == ["thunar"] and apps["steam"] == ["steam"] and apps["game"] == ["steam"]
    assert {"browser", "editor", "vesktop"} <= set(apps)
    loaded = json.loads((ROOT / "desktop_apps.json").read_text())
    assert list(loaded)[:len(DEFAULT_APPS)] == list(DEFAULT_APPS)
    assert {k: loaded[k] for k in DEFAULT_APPS} == DEFAULT_APPS
    assert {"sober", "roblox", "modrinth", "minecraft"} <= set(loaded)


def test_open_goes_through_the_launcher(memory, tmp_path):
    launched = []

    async def launch(argv):
        launched.append(argv)

    d = Desktop(memory, None, tmp_path / "missing.json", launch=launch)
    ctx = RunContext(channel_id=1, guild_id=1)
    for app in ("terminal", "files", "steam", "game"):
        assert run(d.open(ctx, app)).startswith("opening")
    assert launched == [["xterm"], ["thunar"], ["steam"], ["steam"]]
    memory.set_state("shell_on", "0")
    assert "off right now" in run(d.open(ctx, "terminal"))
    assert run(d.open(ctx, "steam")).startswith("opening") and len(launched) == 5


def test_open_app_runs_as_cinder(memory):
    s = Shell(memory, FakeShellRunner())
    run(s.open_app(["steam", "-silent"]))
    argv = s.runner.spawned[0]
    assert argv[0] == "sudo" and "User=cinder" in argv and argv[-2:] == ["steam", "-silent"]
    assert not any(a.startswith("RuntimeMaxSec") for a in argv)
