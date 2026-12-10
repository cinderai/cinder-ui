import asyncio

SIZES_MB = {"llm": 5500, "image": 7700, "whisper": 1500, "tts": 3000}


class GpuManager:
    def __init__(self, clients, budget_mb=16000, sizes=None, pinned=("llm",), headroom_mb=1000):
        self.clients = clients
        self.budget_mb = budget_mb
        self.headroom_mb = headroom_mb
        self.lock = asyncio.Lock()
        self.sizes = dict(sizes or SIZES_MB)
        self.pinned = set(pinned)
        self.resident = []
        self.loading = {}

    def used_mb(self):
        return sum(self.sizes[name] for name in self.resident)

    def touch(self, name):
        if name in self.resident:
            self.resident.remove(name)
        self.resident.append(name)

    def busy(self, name):
        lock = self.loading.get(name)
        return lock is not None and lock.locked()

    def pick_victim(self, keep, force=False):
        for name in self.resident:
            if name != keep and name not in self.pinned and not self.busy(name):
                return name
        if force:
            for name in self.resident:
                if name != keep and not self.busy(name):
                    return name
        return None

    def room_mb(self):
        return self.budget_mb - self.headroom_mb

    async def ensure(self, name, force=False):
        if name not in self.clients:
            raise KeyError(name)
        async with self.lock:
            if name in self.resident:
                self.touch(name)
                return []
            evicted = []
            while self.resident and self.used_mb() + self.sizes[name] > self.room_mb():
                victim = self.pick_victim(name, force)
                if victim is None:
                    break
                await self.drop(victim)
                evicted.append(victim)
            self.touch(name)
        try:
            async with self.loading.setdefault(name, asyncio.Lock()):
                await self.clients[name].load()
        except BaseException:
            async with self.lock:
                if name in self.resident:
                    self.resident.remove(name)
            raise
        return evicted

    async def drop(self, name):
        if name in self.resident:
            await self.clients[name].unload()
            self.resident.remove(name)

    async def release(self, name):
        async with self.lock:
            await self.drop(name)

    async def release_all(self):
        async with self.lock:
            for name in list(self.resident):
                await self.drop(name)

    def status(self):
        return {"resident": list(self.resident), "used_mb": self.used_mb(), "budget_mb": self.budget_mb, "headroom_mb": self.headroom_mb}
