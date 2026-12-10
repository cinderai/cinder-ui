import asyncio
import ctypes
import gc
import time


def tidy():
    gc.collect()
    try:
        import torch
        torch.cuda.empty_cache()
    except ImportError:
        pass
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except OSError:
        pass


class LazyModel:
    def __init__(self, loader, idle_seconds):
        self.loader = loader
        self.idle_seconds = idle_seconds
        self.model = None
        self.last_used = 0.0
        self.lock = asyncio.Lock()
        self.watcher = None

    @property
    def loaded(self):
        return self.model is not None

    async def load(self):
        async with self.lock:
            if self.model is None:
                await asyncio.to_thread(self.fill)
            self.last_used = time.monotonic()
            if self.watcher is None or self.watcher.done():
                self.watcher = asyncio.create_task(self.watch())
            return self.model

    async def run(self, fn, *args):
        async with self.lock:
            if self.model is None:
                await asyncio.to_thread(self.fill)
            try:
                return await asyncio.to_thread(fn, self.model, *args)
            finally:
                self.last_used = time.monotonic()
                if self.watcher is None or self.watcher.done():
                    self.watcher = asyncio.create_task(self.watch())

    async def unload(self):
        async with self.lock:
            self.drop()

    def fill(self):
        self.model = self.loader()
        tidy()
        return self.model

    def drop(self):
        self.model = None
        tidy()

    async def watch(self):
        while True:
            await asyncio.sleep(max(0.05, self.idle_seconds / 4))
            if self.model is None:
                return
            if self.lock.locked():
                continue
            if time.monotonic() - self.last_used >= self.idle_seconds:
                async with self.lock:
                    self.drop()
                return
