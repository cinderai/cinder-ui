import asyncio
import json
import os
import re
import shutil
import signal
import sys
import time
from collections import deque
from pathlib import Path

import feedback
from web import parse_smi

LIBS = ("torch", "transformers", "peft", "trl", "datasets", "bitsandbytes", "accelerate")
IMPORTS = (
    "import importlib, json\n"
    "bad = {}\n"
    "for n in %r:\n"
    "    try:\n"
    "        importlib.import_module(n)\n"
    "    except BaseException as e:\n"
    "        bad[n] = (type(e).__name__ + ': ' + str(e))[:200]\n"
    "print('\\n' + json.dumps(bad))\n" % (LIBS,)
)
SPLIT = re.compile(r"[\r\n]")
OUTCOMES = {0: "finished", 2: "nothing to train on", 3: "rejected by the eval gate", 4: "another run holds the lock", 130: "cancelled"}


class Job:
    def __init__(self, argv, cwd, log=None, redact=str, keep=300, clock=time.time, env=None):
        self.argv = argv
        self.cwd = cwd
        self.log = Path(log) if log else None
        self.redact = redact
        self.lines = deque(maxlen=keep)
        self.clock = clock
        self.env = env
        self.proc = None
        self.reader = None
        self.started = None
        self.ended = None
        self.code = None
        self.cancelled = False
        self.part = ""

    @property
    def running(self):
        return self.proc is not None and self.code is None

    async def start(self):
        if self.log:
            self.log.parent.mkdir(parents=True, exist_ok=True)
            self.log.write_text("")
        self.proc = await asyncio.create_subprocess_exec(
            *self.argv, cwd=self.cwd, env=self.env, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, start_new_session=True,
        )
        self.started = self.clock()
        self.reader = asyncio.ensure_future(self.read())

    def add(self, line):
        line = self.redact(line)[:500]
        if not line.strip():
            return
        self.lines.append(line)
        if self.log:
            try:
                with self.log.open("a") as fh:
                    fh.write(line + "\n")
            except OSError:
                pass

    async def read(self):
        while True:
            chunk = await self.proc.stdout.read(4096)
            if not chunk:
                break
            self.part += chunk.decode(errors="replace")
            *done, self.part = SPLIT.split(self.part)
            for line in done:
                self.add(line)
            if len(self.part) > 4000:
                self.add(self.part)
                self.part = ""
        if self.part:
            self.add(self.part)
            self.part = ""

    async def wait(self):
        code = await self.proc.wait()
        await self.reader
        if self.code is None:
            self.code = code
            self.ended = self.clock()
        return self.code

    def signal(self, sig):
        try:
            os.killpg(self.proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass

    async def stop(self, grace=20):
        if not self.running:
            return self.code
        self.cancelled = True
        self.signal(signal.SIGTERM)
        try:
            await asyncio.wait_for(asyncio.shield(self.proc.wait()), grace)
        except asyncio.TimeoutError:
            self.add("didn't stop in %ds, killing it" % grace)
            self.signal(signal.SIGKILL)
        return await self.wait()

    def info(self):
        outcome = None
        if self.code is not None:
            outcome = "cancelled" if self.cancelled else OUTCOMES.get(self.code, "failed (exit %s)" % self.code)
        return {"state": "running" if self.running else outcome or "starting", "started": self.started, "ended": self.ended,
                "code": self.code, "pid": self.proc.pid if self.proc else None, "cancelled": self.cancelled}


def setting(name, default):
    value = os.environ.get(name, "")
    return value.strip() if value.strip() else default


def number(name, default):
    try:
        return float(setting(name, default))
    except ValueError:
        return float(default)


class TrainingRoutes:
    def training_setup(self):
        from config import ROOT
        self.code_root = ROOT
        self.job = None
        self.job_forced = False
        self.job_watch = None
        self.checking = False
        self.checks = None
        self.blocked = None
        self.stop_grace = 20
        self.vram_wait = 15
        self.import_check = self.check_imports
        self.train_argv = self.default_argv

    @property
    def adapters(self):
        return self.data / "adapters"

    def train_settings(self):
        return {
            "base_path": setting("TRAIN_BASE_PATH", ""),
            "python": setting("TRAIN_PYTHON", sys.executable),
            "disk_path": setting("TRAIN_DISK_PATH", "/srv/cinder"),
            "min_vram_mb": number("TRAIN_MIN_VRAM_MB", 9000),
            "min_disk_gb": number("TRAIN_MIN_DISK_GB", 10),
        }

    def default_argv(self, cmd, force=False):
        boot = "import sys;sys.path.insert(0,%r);import train_gate;sys.exit(train_gate.main(sys.argv[1:]))" % str(self.code_root)
        return [self.train_settings()["python"], "-I", "-u", "-c", boot, cmd] + (["--force"] if force else [])

    async def check_imports(self, python):
        try:
            proc = await asyncio.create_subprocess_exec(python, "-I", "-c", IMPORTS, stdin=asyncio.subprocess.DEVNULL,
                                                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        except OSError as err:
            return {"python": "can't run %s: %s" % (python, err)}
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), 180)
        except asyncio.TimeoutError:
            proc.kill()
            return {"python": "importing the training libraries took over 3 minutes"}
        try:
            return json.loads(out.decode(errors="replace").strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {"python": "the import check printed nothing useful (exit %s)" % proc.returncode}

    async def free_vram(self):
        try:
            cards = parse_smi(await self.smi())
        except Exception as err:
            return None, "nvidia-smi failed: %s" % (str(err)[:120] or type(err).__name__)
        if not cards:
            return None, "nvidia-smi shows no gpu"
        card = cards[0]
        if card["used_mb"] is None or card["total_mb"] is None:
            return None, "nvidia-smi gave numbers I can't read"
        return card["total_mb"] - card["used_mb"], None

    def example_count(self):
        from train_clean import clean_examples
        from train_export import build_examples
        return len(clean_examples(build_examples(self.memory, self.read_file("persona"))))

    async def preflight(self):
        s = self.train_settings()
        problems = []
        info = {"python": s["python"], "base_path": s["base_path"] or None, "disk_path": s["disk_path"]}
        base = s["base_path"]
        if not base:
            problems.append("TRAIN_BASE_PATH isn't set. Download the base model with scripts/get_base_model.sh and put the folder in cinder.env")
        elif not Path(base).is_dir():
            problems.append("TRAIN_BASE_PATH %s doesn't exist" % base)
        elif not (Path(base) / "config.json").is_file():
            problems.append("TRAIN_BASE_PATH %s has no config.json, it has to be a Hugging Face model folder" % base)
        disk = Path(s["disk_path"])
        if not disk.is_dir():
            problems.append("%s doesn't exist, can't check free disk" % disk)
            info["disk_free_gb"] = None
        else:
            free = shutil.disk_usage(disk).free / 1024 ** 3
            info["disk_free_gb"] = round(free, 1)
            if free < s["min_disk_gb"]:
                problems.append("only %.1f GB free under %s, need %g" % (free, disk, s["min_disk_gb"]))
        try:
            info["examples"] = self.example_count()
        except Exception as err:
            info["examples"] = None
            problems.append("couldn't build examples: %s" % (str(err)[:120] or type(err).__name__))
        if info["examples"] == 0:
            problems.append("no training examples left after the opt-in filter and cleaning")
        broken = await self.import_check(s["python"])
        info["imports"] = {name: broken.get(name) or "ok" for name in LIBS}
        for name, why in broken.items():
            problems.append("can't import %s under %s: %s (set TRAIN_PYTHON to the venv that has the training libraries, or run ./install_train.sh)" % (name, s["python"], why) if name in LIBS else why)
        free, err = await self.free_vram()
        info["vram_free_mb"] = free
        info["vram_needed_mb"] = s["min_vram_mb"]
        if err:
            problems.append(err)
        return {"ok": not problems, "problems": problems, "info": info, "ts": self.clock()}

    def block_gpu(self):
        gpu = self.gpu
        llm = self.llm()
        held = []

        async def busy(*a, **k):
            raise RuntimeError("the gpu is busy with training, she's offline until it ends")

        if gpu is not None:
            gpu.ensure = busy
            held.append((gpu, "ensure"))
        if llm is not None:
            llm.chat = busy
            held.append((llm, "chat"))
        self.blocked = held

    def unblock_gpu(self):
        for obj, name in self.blocked or []:
            try:
                delattr(obj, name)
            except AttributeError:
                pass
        self.blocked = None

    async def unload_all(self):
        gpu = self.gpu
        if gpu is None:
            return
        try:
            await gpu.release_all()
        except Exception as err:
            self.board.log("web: release_all before training failed: %r" % err)
        for name, client in (getattr(gpu, "clients", {}) or {}).items():
            unload = getattr(client, "unload", None)
            if unload is None:
                continue
            try:
                await asyncio.wait_for(unload(), 30)
            except Exception as err:
                self.board.log("web: unloading %s before training failed: %r" % (name, err))

    async def wait_vram(self, need):
        free, err = await self.free_vram()
        end = time.monotonic() + self.vram_wait
        while not err and free < need and time.monotonic() < end:
            await asyncio.sleep(1)
            free, err = await self.free_vram()
        return free, err

    async def after_job(self, job):
        try:
            code = await job.wait()
        finally:
            self.unblock_gpu()
        outcome = job.info()["state"]
        print("web: training %s (exit %s), her models can load again" % (outcome, code), flush=True)
        try:
            self.memory.audit("/training/" + outcome.split(" (")[0].replace(" ", "-")[:60], code == 0 and not job.cancelled, ts=self.clock())
        except Exception as err:
            self.board.log("web: audit failed: %r" % err)
        self.training_info.at = None
        gpu = self.gpu
        if gpu is not None and "llm" in (getattr(gpu, "clients", {}) or {}):
            asyncio.ensure_future(self.reload_llm(gpu))

    async def reload_llm(self, gpu):
        try:
            await gpu.ensure("llm")
        except Exception as err:
            self.board.log("web: reloading the llm after training failed: %r" % err)

    def adapter_list(self, active):
        out = []
        if not self.adapters.is_dir():
            return out
        for path in sorted(self.adapters.iterdir(), reverse=True):
            if not path.is_dir() or not re.match(r"^\d{4}-\d{2}-\d{2}", path.name):
                continue
            size = 0
            for f in path.glob("*"):
                if f.is_file():
                    size += f.stat().st_size
            examples = None
            try:
                examples = json.loads((path / "examples.json").read_text()).get("count")
            except (OSError, ValueError, AttributeError):
                pass
            out.append({"name": "cinder-" + path.name, "folder": path.name, "ts": path.stat().st_mtime, "bytes": size,
                        "examples": examples, "active": "cinder-" + path.name == active})
        return out[:50]

    def train_state(self):
        try:
            return json.loads((self.adapters / "state.json").read_text())
        except (OSError, ValueError):
            return {}

    async def training_tab(self, request):
        state = self.train_state()
        try:
            active_file = (self.adapters / "active_model.txt").read_text().strip() or None
        except OSError:
            active_file = None
        s = self.train_settings()
        job = self.job
        run = dict(job.info(), forced=self.job_forced) if job else {"state": "idle"}
        if self.checking:
            run["state"] = "checking"
        return self.reply({
            "run": run,
            "tail": list(job.lines) if job else [],
            "checks": self.checks,
            "training": await self.training_info.get(),
            "active_model": active_file or getattr(self.config, "local_model", None),
            "trained": bool(active_file),
            "configured_model": getattr(self.config, "local_model", None),
            "adapters": self.adapter_list(active_file),
            "eval": state.get("last_eval"),
            "can_rollback": bool(state.get("active")),
            "gpu_held": bool(self.blocked),
            "feedback": feedback.stats(self.memory, since=state.get("last_ts") or 0, now=self.clock()),
            "rated": feedback.recent(self.memory, 20),
            "settings": {"base_path": s["base_path"] or None, "python": s["python"], "disk_path": s["disk_path"],
                         "min_vram_mb": s["min_vram_mb"], "min_disk_gb": s["min_disk_gb"]},
        })

    async def training_unrate(self, request):
        from web_api import Fail
        data = await self.body(request)
        try:
            fid = int(data.get("id"))
        except (TypeError, ValueError):
            raise Fail(400, "id must be a number")
        if not feedback.remove(self.memory, fid):
            raise Fail(404, "no such rating")
        return self.reply({"ok": True})

    def busy_training(self):
        return self.checking or (self.job is not None and self.job.running)

    async def training_check(self, request):
        from web_api import Fail
        if self.busy_training():
            raise Fail(409, "training is running, the check would only get in the way")
        self.limits.hit("train-check", 5.0)
        self.checking = True
        try:
            self.checks = await self.preflight()
        finally:
            self.checking = False
        return self.reply(self.checks)

    async def training_start(self, request):
        from web_api import Fail
        data = await self.body(request)
        if data.get("confirm") != "RETRAIN":
            raise Fail(400, "type RETRAIN to confirm")
        if self.busy_training():
            raise Fail(409, "a training run is already going")
        self.checking = True
        try:
            checks = await self.preflight()
            self.checks = checks
            if checks["problems"]:
                raise Fail(409, "not starting: " + "; ".join(checks["problems"]))
            self.block_gpu()
            try:
                await self.unload_all()
                need = self.train_settings()["min_vram_mb"]
                free, err = await self.wait_vram(need)
                checks["info"]["vram_free_mb"] = free
                if err or free < need:
                    why = err or "only %d MB VRAM free after unloading her models, need %d. Something else is on the card" % (free, need)
                    checks["problems"].append(why)
                    checks["ok"] = False
                    raise Fail(409, "not starting: " + why)
                job = Job(self.train_argv("run", force=True), str(self.code_root), self.adapters / "last-run.log",
                          self.board.redact, clock=self.clock)
                await job.start()
            except BaseException:
                self.unblock_gpu()
                raise
            self.job = job
            self.job_forced = True
            self.job_watch = asyncio.ensure_future(self.after_job(job))
        finally:
            self.checking = False
        print("web: forced retrain started (pid %s), her models are unloaded until it ends" % job.proc.pid, flush=True)
        return self.reply({"ok": True, "pid": job.proc.pid, "checks": checks})

    async def training_cancel(self, request):
        from web_api import Fail
        await self.body(request)
        job = self.job
        if job is None or not job.running:
            raise Fail(409, "nothing is training")
        code = await job.stop(self.stop_grace)
        if self.job_watch is not None:
            await self.job_watch
        print("web: training cancelled (exit %s)" % code, flush=True)
        return self.reply({"ok": True, "code": code})

    async def training_rollback(self, request):
        from web_api import Fail
        data = await self.body(request)
        if data.get("confirm") != "rollback":
            raise Fail(400, "type rollback to confirm")
        if self.busy_training():
            raise Fail(409, "can't roll back while training")
        if not self.train_state().get("active"):
            raise Fail(409, "nothing to roll back, she's on the base model")
        self.limits.hit("rollback", 10.0)
        job = Job(self.train_argv("rollback"), str(self.code_root), redact=self.board.redact, clock=self.clock)
        await job.start()
        try:
            code = await asyncio.wait_for(job.wait(), 120)
        except asyncio.TimeoutError:
            code = await job.stop(5)
        self.training_info.at = None
        lines = list(job.lines)
        if code != 0:
            raise Fail(500, "rollback failed: " + (" ".join(lines[-3:]) or "exit %s" % code)[:300])
        back = lines[-1] if lines else "?"
        print("web: rolled back, now on %s" % back, flush=True)
        return self.reply({"ok": True, "now": back})
