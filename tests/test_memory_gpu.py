import asyncio

from gpu import GpuManager


def run(coro):
    return asyncio.run(coro)


class FakeModel:
    def __init__(self, log, name):
        self.log = log
        self.name = name

    async def load(self):
        self.log.append("load " + self.name)

    async def unload(self):
        self.log.append("unload " + self.name)


SIZES = {"llm": 5500, "image": 11000, "whisper": 1500, "tts": 3000}


def make(sizes=SIZES):
    log = []
    clients = {n: FakeModel(log, n) for n in ("llm", "image", "whisper", "tts")}
    return GpuManager(clients, sizes=sizes), log


def test_fts_search_and_exclude(memory):
    a = memory.log_message(10, 1, "mia", "i love ramen soup")
    memory.log_message(10, 2, "joe", "nothing here")
    memory.log_message(11, 2, "joe", "ramen in another channel")
    assert [r["id"] for r in memory.search("ramen", channel_id=10)] == [a]
    assert memory.search("ramen", channel_id=10, exclude_ids=[a]) == []
    assert memory.search("!!!") == []


def test_fact_dedupe_and_wipe(memory):
    assert memory.add_fact("x likes y") == memory.add_fact("x likes y")
    memory.wipe_facts()
    assert memory.count("facts") == 0
    assert memory.search_facts("likes") == []


def test_gpu_evicts():
    gpu, log = make()
    run(gpu.ensure("llm"))
    run(gpu.ensure("whisper"))
    run(gpu.ensure("tts"))
    assert gpu.used_mb() == 10000
    evicted = run(gpu.ensure("image"))
    assert evicted == ["whisper", "tts"]
    assert gpu.resident == ["llm", "image"]
    assert "unload llm" not in log


def test_gpu_llm_only_goes_when_forced():
    gpu, log = make()
    run(gpu.ensure("llm"))
    run(gpu.ensure("image"))
    assert gpu.resident == ["llm", "image"]
    run(gpu.ensure("tts"))
    assert "unload llm" not in log
    gpu, log = make()
    run(gpu.ensure("llm"))
    assert run(gpu.ensure("image", force=True)) == ["llm"]
    assert gpu.resident == ["image"]


def test_gpu_real_sizes_keep_llm_while_drawing():
    gpu, log = make(None)
    for name in ("llm", "whisper", "image"):
        run(gpu.ensure(name))
    assert gpu.resident == ["llm", "whisper", "image"]
    assert log == ["load llm", "load whisper", "load image"]


def test_gpu_load_does_not_hold_the_lock():
    async def go():
        log = []
        gate = asyncio.Event()

        class Slow(FakeModel):
            async def load(self):
                await gate.wait()
                self.log.append("load slow")

        clients = {"llm": FakeModel(log, "llm"), "image": Slow(log, "image")}
        gpu = GpuManager(clients, sizes=SIZES)
        await gpu.ensure("llm")
        drawing = asyncio.create_task(gpu.ensure("image"))
        await asyncio.sleep(0)
        await asyncio.wait_for(gpu.ensure("llm"), 1)
        gate.set()
        await drawing
        return log

    assert run(go()) == ["load llm", "load slow"]


def test_gpu_failed_load_is_not_resident():
    class Broken(FakeModel):
        async def load(self):
            raise RuntimeError("boom")

    gpu = GpuManager({"image": Broken([], "image")}, sizes=SIZES)
    try:
        run(gpu.ensure("image"))
    except RuntimeError:
        pass
    assert gpu.resident == []


def test_gpu_release():
    gpu, log = make()
    run(gpu.ensure("llm"))
    run(gpu.ensure("llm"))
    assert log == ["load llm"]
    run(gpu.release_all())
    assert gpu.resident == []


def test_gpu_never_evicts_a_model_while_it_loads():
    async def go():
        log = []
        gate = asyncio.Event()

        class Slow(FakeModel):
            async def load(self):
                await gate.wait()
                self.log.append("load slow")

        clients = {"image": Slow(log, "image"), "tts": FakeModel(log, "tts")}
        gpu = GpuManager(clients, budget_mb=12000, sizes=SIZES)
        drawing = asyncio.create_task(gpu.ensure("image"))
        await asyncio.sleep(0)
        await gpu.ensure("tts")
        gate.set()
        await drawing
        return log, gpu.resident

    log, resident = run(go())
    assert "unload image" not in log
    assert resident == ["image", "tts"]
