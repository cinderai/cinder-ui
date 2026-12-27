import re
import subprocess
import sys
from pathlib import Path

import pytest

import config

ROOT = Path(config.__file__).resolve().parent
sys.path.insert(0, str(ROOT / "services"))

import settings

TOKEN = "fakefakefake.abcdef.fakefakefakefake"
FILLED = "DISCORD_TOKEN=%s\nALLOWED_GUILD_ID=100000000000000001\nOWNER_ID=100000000000000002\n" % TOKEN


def look(tmp_path, text, **kw):
    path = tmp_path / "cinder.env"
    path.write_text(text)
    return config.check(path, environ={}, gpu=False, **kw)


def test_every_missing_key_at_once(tmp_path):
    ok, text = look(tmp_path, "")
    assert not ok
    for name in ("DISCORD_TOKEN", "ALLOWED_GUILD_ID", "OWNER_ID"):
        assert name + " is empty" in text


def test_three_values_are_enough(tmp_path):
    ok, text = look(tmp_path, FILLED)
    assert ok
    assert "no problems found" in text


def test_example_works_once_filled_in(tmp_path):
    text = (ROOT / "cinder.env.example").read_text()
    for line in FILLED.splitlines():
        name = line.partition("=")[0]
        text = text.replace("\n%s=\n" % name, "\n%s\n" % line)
    ok, report = look(tmp_path, text)
    assert ok
    assert "no problems found" in report


def test_wrong_values_and_typos(tmp_path):
    ok, text = look(tmp_path, "DISCORD_TOKEN=x\nALLOWED_GUILD_ID=My Server\nOWNER_ID=0\nIMAGE_URL=gpu-box:7870\nWHISPER_DEVICE=tpu\nCONVO_SECS=9 # short\nWEB_PRT=1\nexport WEB_BIND=x\n")
    assert not ok
    for part in ("three parts", "ALLOWED_GUILD_ID has to be a number", "OWNER_ID has to be a number", "IMAGE_URL has to be a full address", "WHISPER_DEVICE should be one of", "CONVO_SECS should be a number", "did you mean WEB_PORT", "export off the WEB_BIND"):
        assert part in text


def test_secrets_stay_out(tmp_path):
    _, text = look(tmp_path, "DISCORD_TOKEN=%s\nOLLAMA_URL=http://me:pass-hidden@gpu-box:11434\nWEB_KEY=key-hidden\nLOCAL_MODEL=key-hidden\nWEB_KEYS=typo-hidden\n" % TOKEN)
    assert TOKEN not in text
    assert "-hidden" not in text
    assert "http://gpu-box:11434" in text


def test_services_only_skips_the_bot(tmp_path):
    ok, text = look(tmp_path, "", bot=False)
    assert ok
    assert "model small on cpu" in text


def test_features_look_at_the_files(tmp_path):
    (tmp_path / "v.onnx").write_text("")
    (tmp_path / "m.safetensors").write_text("")
    path = tmp_path / "cinder.env"
    path.write_text("PIPER_DIR=%s\nTTS_VOICE=v\nIMAGE_CHECKPOINT=%s/m.safetensors\nCINDER_DESKTOP=off\n" % (tmp_path, tmp_path))
    env, _ = config.tidy(config.read_env_file(path))
    on = {name: state for name, state, _ in config.features(env, True)}
    assert on["speaking"] and on["pictures"] and not on["desktop"] and not on["training"]
    assert not {name: state for name, state, _ in config.features(env, False)}["pictures"]


def test_empty_means_default(tmp_path):
    path = tmp_path / "cinder.env"
    path.write_text("".join(name + "=\n" for name in config.defaults() if name not in ("VISION_MODEL", "BASE_PATH")))
    assert config.load(path, {}) == config.load("/nonexistent", {})


def test_apply_fills_the_environment(tmp_path):
    path = tmp_path / "cinder.env"
    path.write_text(FILLED + "LLM_TIMEOUT=300\nINITIATIVE_GAP=55\nMEMORY_REFLECT=off\nCONVO_SECS=x\n")
    environ = {"LLM_TIMEOUT": "20", "VOICE_SILENCE_MS": ""}
    config.apply(path, environ)
    assert environ == {"LLM_TIMEOUT": "20", "ALLOWED_GUILD_ID": "100000000000000001", "OWNER_ID": "100000000000000002", "INITIATIVE_GAP": "55", "MEMORY_REFLECT": "0"}


def test_everything_read_is_in_the_example():
    known = config.defaults()
    pattern = re.compile(r"""(?:environ\.get|environ|env_float|env_int|env_number|setting|number|env|env\.get|getenv)[(\[]\s*["']([A-Z][A-Z0-9_]+)["']""")
    read = set()
    for path in ROOT.rglob("*.py"):
        parts = path.relative_to(ROOT).parts
        if not parts[0].startswith((".", "venv")) and parts[0] != "tests":
            read |= set(pattern.findall(path.read_text()))
    assert len(read) > 80
    assert read - set(known) - {"LORA", "DISPLAY", "XAUTHORITY"} == set()


@pytest.mark.parametrize("name, gpu, want", [
    ("", True, ("cuda", "int8_float16")), ("auto", False, ("cpu", "int8")), ("cpu", True, ("cpu", "int8")),
    ("CUDA", False, ("cuda", "int8_float16")), ("tpu", False, ("cpu", "int8")),
])
def test_whisper_device(monkeypatch, name, gpu, want):
    monkeypatch.delenv("WHISPER_COMPUTE", raising=False)
    monkeypatch.setenv("WHISPER_DEVICE", name)
    assert settings.whisper_device(lambda: gpu) == want
    monkeypatch.setenv("WHISPER_COMPUTE", "float32")
    assert settings.whisper_device(lambda: gpu) == (want[0], "float32")


def test_empty_service_numbers(monkeypatch):
    monkeypatch.setenv("TTS_PITCH", "")
    assert settings.number("TTS_PITCH", 1.1) == 1.1
    monkeypatch.setenv("TTS_PITCH", "high")
    assert settings.number("TTS_PITCH", 1.1) == 1.1


def test_command_exit_codes(tmp_path):
    path = tmp_path / "cinder.env"
    path.write_text("")
    run = lambda *args: subprocess.run([sys.executable, str(ROOT / "config.py"), *args], capture_output=True, text=True)
    assert run("--check", "--env", str(path)).returncode == 78
    path.write_text(FILLED)
    assert run("--check", "--env", str(path)).returncode == 0
    assert run().returncode == 2


def test_toml_sits_under_the_env_file(tmp_path):
    path = tmp_path / "cinder.env"
    path.write_text(FILLED + "TOOL_ROUNDS=4\nLLM_TIMEOUT=\n")
    (tmp_path / "cinder.toml").write_text('[model]\ntool_rounds = 3\nchat_temperature = 0.5\nllm_timeout = 200\n[tools]\ntools_off = ["web", "shell"]\ncinder_memory = false\n')
    environ = {"CHAT_TEMPERATURE": "0.7"}
    config.apply(path, environ)
    assert environ["TOOL_ROUNDS"] == "4"
    assert environ["CHAT_TEMPERATURE"] == "0.7"
    assert environ["LLM_TIMEOUT"] == "200"
    assert environ["TOOLS_OFF"] == "web,shell"
    assert environ["CINDER_MEMORY"] == "0"
    ok, text = config.check(path, environ={}, gpu=False)
    assert ok
    assert "TOOL_ROUNDS is set in" in text


@pytest.mark.parametrize("line, want", [
    ('discord_token = "x"', "belongs in cinder.env"), ('tool_offs = ["web"]', "did you mean tools_off?"), ("chat_temperature = 9", "between 0 and 2"),
    ("tool_rounds = 2.5", "whole number"), ('cinder_shell = "nope"', "on or off"), ("bot name = Luna", "isn't written right"), ("[a]\ntool_rounds = 1\n[b]\ntool_rounds = 2", "twice"),
    ('chat_keep_alive = "soon"', "a time like 30m"),
])
def test_toml_mistakes_are_fixes(tmp_path, line, want):
    (tmp_path / "cinder.toml").write_text(line)
    ok, text = look(tmp_path, FILLED)
    assert not ok
    assert want in text


def test_python_bot_takes_the_shared_keys(tmp_path):
    (tmp_path / "cinder.toml").write_text('reply_cooldown = 90\ntool_rounds = 3\ncontext_messages = 40\nvram_budget_mb = 8000\npersona_file = "luna.md"\n')
    c = config.load(tmp_path / "cinder.env", {})
    assert (c.cooldown_seconds, c.max_rounds, c.context_messages, c.vram_budget_mb) == (90, 3, 40, 8000)
    assert c.persona_path.endswith("/luna.md")
    assert config.load("/nonexistent/cinder.env", {}) == config.Config()


def test_named_toml_has_to_be_there(tmp_path):
    ok, text = look(tmp_path, FILLED + "CINDER_CONFIG=mine.toml\n")
    assert not ok
    assert "mine.toml" in text
    (tmp_path / "mine.toml").write_text("")
    assert look(tmp_path, FILLED + "CINDER_CONFIG=mine.toml\n")[0]


def test_services_read_the_toml(tmp_path, monkeypatch):
    (tmp_path / "mine.toml").write_text('whisper_model = "base"\ntts_pitch = 1.3\n')
    environ = {"CINDER_CONFIG": str(tmp_path / "mine.toml"), "TTS_PITCH": "1.2", "IMAGE_TIMEOUT": ""}
    settings.add_toml(environ)
    assert environ == {"CINDER_CONFIG": str(tmp_path / "mine.toml"), "TTS_PITCH": "1.2", "IMAGE_TIMEOUT": "", "WHISPER_MODEL": "base"}


def test_starter_is_all_defaults(tmp_path):
    lines = (ROOT / "cinder.toml.example").read_text().splitlines()
    text = "\n".join(line[1:] if line.startswith("#") and not line.startswith("# ") else line for line in lines)
    (tmp_path / "cinder.toml").write_text(text)
    ok, report = look(tmp_path, FILLED)
    assert ok, report
    assert set(config.rules()) <= set(config.defaults())
