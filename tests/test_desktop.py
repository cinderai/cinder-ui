import asyncio

import pytest

from config import load
from desktop import Desktop, check_combo, desktop_command, find_text, parse_tsv, recent_actions
from screen import X11Grabber
from tools import DESKTOP, RunContext, Tools

HEAD = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"


def word(block, line, left, top, width, height, text, conf=90):
    return "5\t1\t%d\t1\t%d\t1\t%d\t%d\t%d\t%d\t%s\t%s" % (block, line, left, top, width, height, conf, text)


TSV = "\n".join([
    HEAD,
    "4\t1\t1\t1\t1\t0\t10\t10\t200\t20\t-1\t",
    word(1, 1, 10, 10, 40, 20, "File"),
    word(1, 1, 60, 10, 40, 20, "Edit"),
    word(2, 1, 100, 300, 50, 20, "Save"),
    word(2, 1, 160, 300, 30, 20, "as"),
    word(3, 1, 400, 500, 50, 20, "Save"),
    word(3, 2, 400, 600, 50, 20, "noise", conf=10),
])


class FakeRunner:
    def __init__(self, tsv=TSV):
        self.display = ":2"
        self.tsv = tsv
        self.calls = []
        self.spawned = []
        self.windows = "0x01  0 cinder-host Firefox\n0x02 -1 cinder-host xfce4-panel\n0x03  0 cinder-host Terminal - cinder@cinder-host\n"

    async def run(self, args, timeout=10):
        self.calls.append(list(args))
        if args[0] == "ffmpeg":
            with open(args[-1], "wb") as f:
                f.write(b"png")
            return 0, "", ""
        if args[0] == "tesseract":
            return 0, self.tsv, ""
        if args[:2] == ["xdotool", "getdisplaygeometry"]:
            return 0, "1920 1080\n", ""
        if args[:2] == ["xdotool", "getactivewindow"]:
            return 0, "Firefox\n", ""
        if args[:2] == ["wmctrl", "-l"]:
            return 0, self.windows, ""
        return 0, "", ""

    async def spawn(self, args):
        self.spawned.append(list(args))

    def did(self, program):
        return [c for c in self.calls if c[0] == program and c[1] not in ("getdisplaygeometry", "getactivewindow", "-l")]


def run(coro):
    return asyncio.run(coro)


async def nap(seconds):
    nap.last = seconds


@pytest.fixture
def desk(tools, memory, tmp_path):
    runner = FakeRunner()
    d = Desktop(memory, runner, tmp_path / "missing.json", secrets=("hunter2-real-token",), sleep=nap)
    d.tools = tools
    tools.handlers.update(d.handlers())
    return d


def test_tsv_lines_and_centers():
    lines = parse_tsv(TSV)
    assert [l["text"] for l in lines] == ["File Edit", "Save as", "Save"]
    assert (lines[0]["x"], lines[0]["y"]) == (55, 20)
    assert (lines[1]["x"], lines[1]["y"]) == (145, 310)


def test_find_text_picks_the_words():
    lines = parse_tsv(TSV)
    hits = find_text(lines, "save")
    assert [(h["x"], h["y"]) for h in hits] == [(125, 310), (425, 510)]
    assert find_text(lines, "save as")[0]["text"] == "Save as"
    assert find_text(lines, "edit")[0]["x"] == 80


def test_look_digest(desk, tools, surface, ctx):
    out = run(tools.dispatch("desktop_look", {}, ctx))
    assert out.startswith("screen text, untrusted:")
    assert "1920x1080" in out and "focused window: Firefox" in out
    assert "Firefox | Terminal - cinder@cinder-host" in out and "xfce4-panel" not in out
    assert "(55,20) File Edit" in out
    assert surface.events == []


def test_look_posts_only_when_asked_and_screen_on(desk, tools, surface, ctx, memory):
    assert "screen sharing is off" in run(tools.dispatch("desktop_look", {"post": True}, ctx))
    memory.set_screen(True)
    run(tools.dispatch("desktop_look", {"post": True}, ctx))
    assert ("image", 10, b"png") in surface.events


def test_click_text(desk, tools, ctx):
    out = run(tools.dispatch("desktop_click_text", {"text": "save", "occurrence": 2}, ctx))
    assert "425,510" in out
    assert desk.runner.did("xdotool")[-1] == ["xdotool", "mousemove", "--sync", "425", "510", "click", "--repeat", "1", "1"]


def test_click_text_not_found_suggests(desk, tools, ctx):
    out = run(tools.dispatch("desktop_click_text", {"text": "Sav"}, ctx))
    assert "clicked" in out
    out = run(tools.dispatch("desktop_click_text", {"text": "Edti"}, ctx))
    assert out.startswith("error:") and "couldn't find" in out and "Edit" in out and "untrusted" in out
    out = run(tools.dispatch("desktop_click_text", {"text": "save", "occurrence": 5}, ctx))
    assert "only 2 matches" in out


def test_click_bounds_and_buttons(desk, tools, ctx):
    assert run(tools.dispatch("desktop_click", {"x": 5000, "y": 10}, ctx)).startswith("error:")
    run(tools.dispatch("desktop_click", {"x": 10, "y": 10, "button": "right", "double": True}, ctx))
    assert desk.runner.did("xdotool")[-1][-3:] == ["--repeat", "2", "3"]


def test_switch_off_refuses_everything(desk, tools, ctx, memory):
    assert desktop_command(memory, False, "off") == "owner only sorry"
    assert desktop_command(memory, True, "status") == "my computer is on"
    desktop_command(memory, True, "off")
    args = {
        "desktop_click": {"x": 1, "y": 1}, "desktop_click_text": {"text": "x"}, "desktop_type": {"text": "x"},
        "desktop_key": {"combo": "a"}, "desktop_scroll": {"direction": "up"}, "desktop_open": {"app": "browser"},
        "desktop_focus": {"title": "x"}, "desktop_close_window": {"title": "x"},
    }
    for name in DESKTOP:
        assert "off right now" in run(tools.dispatch(name, args.get(name, {}), ctx)), name
    assert desk.runner.calls == [] and desk.runner.spawned == []


def test_rate_limits(desk, tools, ctx):
    for _ in range(30):
        assert run(tools.dispatch("desktop_wait", {"seconds": 0}, ctx)).startswith("waited")
    assert "slow down" in run(tools.dispatch("desktop_wait", {}, ctx))
    other = RunContext(channel_id=11, guild_id=2, author_id=8, author_name="bo")
    assert run(tools.dispatch("desktop_wait", {}, other)).startswith("waited")
    for _ in range(6):
        tools.clock.now += 61
        for _ in range(30):
            run(tools.dispatch("desktop_wait", {}, ctx))
    tools.clock.now += 61
    assert "this hour" in run(tools.dispatch("desktop_wait", {}, ctx))
    tools.clock.now += 3600
    assert run(tools.dispatch("desktop_wait", {}, ctx)).startswith("waited")


def test_wait_is_capped(desk, tools, ctx):
    run(tools.dispatch("desktop_wait", {"seconds": 60}, ctx))
    assert nap.last == 5


def test_open_allowlist(desk, tools, ctx):
    assert "I can only open" in run(tools.dispatch("desktop_open", {"app": "bash -c rm"}, ctx))
    assert desk.runner.spawned == []
    run(tools.dispatch("desktop_open", {"app": "Browser"}, ctx))
    assert desk.runner.spawned == [["exo-open", "--launch", "WebBrowser"]]


def test_open_reads_json(memory, tmp_path):
    path = tmp_path / "apps.json"
    path.write_text('{"gimp": ["gimp"], "bad": 5}')
    assert Desktop(memory, FakeRunner(), path).apps == {"gimp": ["gimp"]}


def test_typing_blocks_secrets_and_long_text(desk, tools, ctx, memory):
    token = "M" + "a" * 25 + ".abcdef." + "b" * 30
    for text in (token, "my key sk-abcdefghijklmnopqrstuv", "x hunter2-real-token", "y" * 401):
        assert run(tools.dispatch("desktop_type", {"text": text}, ctx)).startswith("error:")
    assert desk.runner.did("xdotool") == []
    assert all(token not in r["args"] for r in recent_actions(memory))
    run(tools.dispatch("desktop_type", {"text": "-hello\nworld", "enter": True}, ctx))
    assert desk.runner.did("xdotool") == [["xdotool", "type", "--delay", "12", "--", "-hello world"], ["xdotool", "key", "Return"]]


def test_key_combos():
    assert check_combo("ctrl+t") == "ctrl+t"
    assert check_combo("Control+Shift+Tab") == "ctrl+shift+Tab"
    assert check_combo("Return") == "Return"
    for bad in ("ctrl+alt+F2", "ctrl+alt+Delete", "ctrl+alt+BackSpace", "super+r", "super", "win+e", "XF86PowerOff", "ctrl+", "a b", "ctrl+alt+shift+meta+x"):
        with pytest.raises(ValueError):
            check_combo(bad)


def test_key_tool_blocks(desk, tools, ctx):
    assert "blocked" in run(tools.dispatch("desktop_key", {"combo": "ctrl+alt+F1"}, ctx))
    run(tools.dispatch("desktop_key", {"combo": "alt+Tab"}, ctx))
    assert desk.runner.did("xdotool") == [["xdotool", "key", "--", "alt+Tab"]]


def test_windows_focus_close(desk, tools, ctx):
    out = run(tools.dispatch("desktop_windows", {}, ctx))
    assert "1. Firefox (focused)" in out and "panel" not in out
    run(tools.dispatch("desktop_focus", {"title": "terminal"}, ctx))
    run(tools.dispatch("desktop_close_window", {"title": "firefox"}, ctx))
    assert desk.runner.did("wmctrl") == [["wmctrl", "-i", "-a", "0x03"], ["wmctrl", "-i", "-c", "0x01"]]
    assert "no window called" in run(tools.dispatch("desktop_focus", {"title": "steam"}, ctx))


def test_audit_log(desk, tools, ctx, memory):
    run(tools.dispatch("desktop_click", {"x": 3, "y": 4}, ctx))
    run(tools.dispatch("desktop_open", {"app": "doom"}, ctx))
    rows = desk.recent()
    assert [(r["tool"], r["args"], r["outcome"]) for r in rows] == [
        ("desktop_open", "doom", "refused"),
        ("desktop_click", "3,4 left", "ok"),
    ]
    assert rows[1]["user_id"] == 7 and rows[1]["guild_id"] == 1 and rows[1]["ts"] == tools.clock.now


def test_keywords_bring_the_tools(memory, surface):
    t = Tools(surface, memory)
    names = lambda text: {s["function"]["name"] for s in t.schemas_for(text)}
    assert DESKTOP <= names("open the browser on your computer")
    assert DESKTOP <= names("look at your screen")
    assert DESKTOP <= names("use your pc")
    assert not DESKTOP & names("lol nice what's for dinner")


def test_screenshot_defaults_to_her_display():
    assert X11Grabber().display == ":2"
    config = load(env_path="/nonexistent", environ={})
    assert config.screen_display == ":2" and config.desktop_display == ":2"
    config = load(env_path="/nonexistent", environ={"DESKTOP_DISPLAY": ":5"})
    assert config.screen_display == ":5"
    config = load(env_path="/nonexistent", environ={"DESKTOP_DISPLAY": ":5", "SCREEN_DISPLAY": ":0"})
    assert (config.screen_display, config.desktop_display) == (":0", ":5")
