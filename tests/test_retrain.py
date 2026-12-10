import asyncio
import json
import sys

import pytest

from test_dash_tabs import GENERAL, KEY, build, post, run
from web_train import Job

SCRIPT = (
    "import sys, time, signal\n"
    "signal.signal(signal.SIGTERM, lambda *a: (print('got term', flush=True), sys.exit(130)))\n"
    "print('loading base', flush=True)\n"
    "sys.stdout.write('step 1/3\\rstep 2/3\\rstep 3/3\\n'); sys.stdout.flush()\n"
    "print('token=abcdefghijklmnop', flush=True)\n"
    "time.sleep(%s)\n"
    "print('promoted: cinder-x', flush=True)\n"
)


class LLM:
    def __init__(self):
        self.unloaded = 0

    async def chat(self, messages, tools=None, think=None, max_tokens=None):
        return {"role": "assistant", "content": "hi"}

    async def health(self):
        return True

    async def unload(self):
        self.unloaded += 1

    async def load(self):
        pass


class Gpu:
    def __init__(self):
        self.clients = {"llm": LLM()}
        self.ensured = []
        self.released = 0

    def status(self):
        return {"resident": [], "used_mb": 0, "budget_mb": 16000}

    async def ensure(self, name):
        self.ensured.append(name)

    async def release_all(self):
        self.released += 1


@pytest.fixture
def ready(tmp_path, monkeypatch):
    base = tmp_path / "base"
    base.mkdir()
    (base / "config.json").write_text("{}")
    monkeypatch.setenv("TRAIN_BASE_PATH", str(base))
    monkeypatch.setenv("TRAIN_DISK_PATH", str(tmp_path))
    monkeypatch.setenv("TRAIN_MIN_DISK_GB", "0")
    monkeypatch.setenv("TRAIN_MIN_VRAM_MB", "9000")
    monkeypatch.delenv("TRAIN_PYTHON", raising=False)
    return base


def setup(memory, tmp_path, sleep=30):
    d = build(memory, tmp_path)
    d.client.gpu = Gpu()
    memory.set_optin(1, True)
    memory.log_message(GENERAL, 1, "mia", "what should we play tonight", ts=10)
    memory.log_message(GENERAL, 99, "Cinder", "something with cats obviously", ts=11, is_bot=True)
    d.train_argv = lambda cmd, force=False: [sys.executable, "-I", "-u", "-c", SCRIPT % sleep, cmd] + (["--force"] if force else [])
    d.stop_grace = 5
    d.vram_wait = 0
    return d


async def get(c, path):
    r = await c.get("/cinder" + path, headers={"X-Cinder-Key": KEY})
    return r.status, await r.json()


async def until(c, test, tries=100):
    for _ in range(tries):
        status, data = await get(c, "/api/training")
        if test(data):
            return data
        await asyncio.sleep(0.05)
    raise AssertionError("never happened: %s" % data)


def test_confirm_word(memory, tmp_path, ready):
    d = setup(memory, tmp_path)

    async def fn(c):
        return [await post(c, d, "/api/training/start", body) for body in ({}, {"confirm": "retrain"}, {"confirm": "RETRAIN "})]

    out = run(d, fn)
    assert [s for s, _ in out] == [400, 400, 400]
    assert "RETRAIN" in out[0][1]["error"]
    assert d.job is None and d.client.gpu.released == 0
    assert [r["ok"] for r in memory.audit_rows()] == [0, 0, 0]


def test_preflight_refusals(memory, tmp_path, ready, monkeypatch):
    d = setup(memory, tmp_path)

    async def broken(python):
        return {"peft": "ModuleNotFoundError: No module named 'peft'"}

    async def fn(c):
        out = {}
        monkeypatch.delenv("TRAIN_BASE_PATH")
        out["unset"] = await post(c, d, "/api/training/start", {"confirm": "RETRAIN"})
        monkeypatch.setenv("TRAIN_BASE_PATH", str(tmp_path / "nope"))
        out["missing"] = await post(c, d, "/api/training/start", {"confirm": "RETRAIN"})
        monkeypatch.setenv("TRAIN_BASE_PATH", str(tmp_path))
        out["not_hf"] = await post(c, d, "/api/training/start", {"confirm": "RETRAIN"})
        monkeypatch.setenv("TRAIN_BASE_PATH", str(ready))
        monkeypatch.setenv("TRAIN_DISK_PATH", str(tmp_path / "gone"))
        out["disk"] = await post(c, d, "/api/training/start", {"confirm": "RETRAIN"})
        monkeypatch.setenv("TRAIN_DISK_PATH", str(tmp_path))
        monkeypatch.setenv("TRAIN_MIN_DISK_GB", "999999")
        out["full"] = await post(c, d, "/api/training/start", {"confirm": "RETRAIN"})
        monkeypatch.setenv("TRAIN_MIN_DISK_GB", "0")
        d.import_check = broken
        out["imports"] = await post(c, d, "/api/training/start", {"confirm": "RETRAIN"})
        out["check"] = await get(c, "/api/training/check")
        return out

    out = run(d, fn)
    assert all(s == 409 for k, (s, _) in out.items() if k != "check")
    assert "TRAIN_BASE_PATH isn't set" in out["unset"][1]["error"]
    assert "doesn't exist" in out["missing"][1]["error"]
    assert "config.json" in out["not_hf"][1]["error"]
    assert "can't check free disk" in out["disk"][1]["error"]
    assert "GB free" in out["full"][1]["error"]
    assert "can't import peft" in out["imports"][1]["error"]
    check = out["check"][1]
    assert out["check"][0] == 200 and not check["ok"] and check["info"]["imports"]["peft"] != "ok" and check["info"]["imports"]["torch"] == "ok"
    assert d.job is None and d.client.gpu.released == 0 and d.blocked is None


def test_no_opted_in_examples_refuses(memory, tmp_path, ready):
    d = build(memory, tmp_path)
    d.client.gpu = Gpu()
    memory.log_message(GENERAL, 2, "bo", "what should we play tonight", ts=10)
    memory.log_message(GENERAL, 99, "Cinder", "something with cats obviously", ts=11, is_bot=True)

    async def fn(c):
        return await post(c, d, "/api/training/start", {"confirm": "RETRAIN"})

    status, data = run(d, fn)
    assert status == 409 and "no training examples" in data["error"]


def test_low_vram_after_unload_refuses_and_lets_go(memory, tmp_path, ready):
    d = setup(memory, tmp_path)

    async def smi():
        return "RTX, 12000, 16000, 3\n"

    d.smi = smi

    async def fn(c):
        return await post(c, d, "/api/training/start", {"confirm": "RETRAIN"})

    status, data = run(d, fn)
    assert status == 409 and "4000 MB VRAM free" in data["error"]
    gpu = d.client.gpu
    assert gpu.released == 1 and gpu.clients["llm"].unloaded == 1
    assert "ensure" not in vars(gpu) and "chat" not in vars(gpu.clients["llm"]) and d.job is None


def test_force_run_lock_progress_cancel(memory, tmp_path, ready):
    d = setup(memory, tmp_path)
    gpu = d.client.gpu
    llm = gpu.clients["llm"]

    async def fn(c):
        out = {}
        out["start"] = await post(c, d, "/api/training/start", {"confirm": "RETRAIN"})
        out["again"] = await post(c, d, "/api/training/start", {"confirm": "RETRAIN"})
        out["check"] = await get(c, "/api/training/check")
        out["rollback"] = await post(c, d, "/api/training/rollback", {"confirm": "rollback"})
        with pytest.raises(RuntimeError):
            await gpu.ensure("llm")
        with pytest.raises(RuntimeError):
            await llm.chat([])
        out["image"] = await post(c, d, "/api/images/make", {"prompt": "a cat"})
        out["live"] = await until(c, lambda s: any("step 3/3" in line for line in s["tail"]))
        out["cancel"] = await post(c, d, "/api/training/cancel")
        out["after"] = (await get(c, "/api/training"))[1]
        out["cancel2"] = await post(c, d, "/api/training/cancel")
        return out

    out = run(d, fn)
    assert out["start"][0] == 200 and out["start"][1]["pid"]
    assert out["again"][0] == 409 and "already" in out["again"][1]["error"]
    assert out["check"][0] == 409 and out["rollback"][0] == 409
    assert out["image"][0] >= 500 and "training" in out["image"][1]["error"]
    live = out["live"]
    assert live["run"]["state"] == "running" and live["run"]["forced"] and live["gpu_held"]
    assert {"loading base", "step 1/3", "step 2/3", "step 3/3"} <= set(live["tail"])
    assert not any("abcdefghijklmnop" in line for line in live["tail"])
    assert out["cancel"][0] == 200
    after = out["after"]
    assert after["run"]["state"] == "cancelled" and not after["gpu_held"]
    assert "got term" in after["tail"]
    assert out["cancel2"][0] == 409
    assert gpu.released == 1 and llm.unloaded == 1
    assert "ensure" not in vars(gpu) and "chat" not in vars(llm)
    assert gpu.ensured == ["llm"]
    rows = [(r["action"], r["ok"]) for r in memory.audit_rows()]
    assert ("/api/training/start", 1) in rows and ("/api/training/start", 0) in rows
    assert ("/training/cancelled", 0) in rows and ("/api/training/cancel", 1) in rows
    assert (tmp_path / "data" / "adapters" / "last-run.log").read_text().startswith("loading base")


def test_run_finishes_and_lets_models_back(memory, tmp_path, ready):
    d = setup(memory, tmp_path, sleep=0)

    async def fn(c):
        await post(c, d, "/api/training/start", {"confirm": "RETRAIN"})
        await d.job_watch
        return (await get(c, "/api/training"))[1]

    tab = run(d, fn)
    assert tab["run"]["state"] == "finished" and tab["run"]["code"] == 0
    assert "promoted: cinder-x" in tab["tail"]
    assert d.client.gpu.ensured == ["llm"] and d.blocked is None
    assert ("/training/finished", 1) in [(r["action"], r["ok"]) for r in memory.audit_rows()]


def test_rollback(memory, tmp_path):
    d = setup(memory, tmp_path)
    d.train_argv = lambda cmd, force=False: [sys.executable, "-I", "-c", "import sys; print(sys.argv[1]); print('qwen3:8b')", cmd]
    adapters = tmp_path / "data" / "adapters"

    async def fn(c):
        out = {"word": await post(c, d, "/api/training/rollback", {"confirm": "yes"}),
               "none": await post(c, d, "/api/training/rollback", {"confirm": "rollback"})}
        adapters.mkdir(parents=True)
        (adapters / "state.json").write_text(json.dumps({"active": ["cinder-2026-12-01-010101"], "last_ts": 5,
                                                         "last_eval": {"model": "cinder-2026-12-01-010101", "passed": True, "ts": 5}}))
        (adapters / "active_model.txt").write_text("cinder-2026-12-01-010101")
        (adapters / "2026-12-01-010101").mkdir()
        (adapters / "2026-12-01-010101" / "examples.json").write_text('{"count": 40}')
        out["tab"] = (await get(c, "/api/training"))[1]
        out["ok"] = await post(c, d, "/api/training/rollback", {"confirm": "rollback"})
        return out

    out = run(d, fn)
    assert out["word"][0] == 400 and out["none"][0] == 409
    tab = out["tab"]
    assert tab["active_model"] == "cinder-2026-12-01-010101" and tab["can_rollback"] and tab["eval"]["passed"]
    assert tab["adapters"][0] == dict(tab["adapters"][0], name="cinder-2026-12-01-010101", examples=40, active=True)
    assert out["ok"] == (200, {"ok": True, "now": "qwen3:8b"})


def test_job_splits_and_caps_lines(tmp_path):
    async def main():
        job = Job([sys.executable, "-I", "-c", "import sys; sys.stdout.write('a\\rb\\n' + 'x' * 900 + '\\nlast')"], str(tmp_path),
                  redact=lambda s: s.replace("b", "[b]"), keep=3)
        await job.start()
        code = await job.wait()
        return code, list(job.lines), job.info()

    code, lines, info = asyncio.run(main())
    assert code == 0 and info["state"] == "finished"
    assert lines == ["[b]", "x" * 500, "last"]


def test_real_launch_command_and_import_check(memory, tmp_path, monkeypatch):
    monkeypatch.delenv("TRAIN_PYTHON", raising=False)
    d = build(memory, tmp_path)

    async def main():
        job = Job(d.default_argv("--help"), str(tmp_path), clock=lambda: 0)
        await job.start()
        code = await job.wait()
        broken = await d.check_imports(sys.executable)
        return code, list(job.lines), broken

    code, lines, broken = asyncio.run(main())
    assert code == 0 and any("rollback" in line for line in lines)
    assert d.default_argv("run", force=True)[-2:] == ["run", "--force"]
    assert set(broken) <= {"torch", "transformers", "peft", "trl", "datasets", "bitsandbytes", "accelerate"}
    assert "python" not in broken and all(broken.values())
