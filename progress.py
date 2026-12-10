import asyncio
import time
from contextlib import asynccontextmanager, suppress

WOKE = {}
WAKE_GAP = 60


def line(snap, tier):
    if not isinstance(snap, dict):
        return None
    try:
        pct = max(0, min(100, int(snap.get("percent") or 0)))
    except (TypeError, ValueError):
        return None
    if snap.get("phase") == "loading":
        return "Loading %s image model... %d%%" % (tier, pct)
    if snap.get("phase") == "generating":
        return "Generating %s image... %d%%" % (tier, pct)
    return None


class Poller:
    def __init__(self, surface, channel_id, pid, image, tier, gap=1.0, clock=time.monotonic):
        self.edit = surface.edit_status
        self.channel_id = channel_id
        self.pid = pid
        self.image = image
        self.tier = tier
        self.gap = gap
        self.clock = clock
        self.done = False
        self.busy = False
        self.shown = None
        self.at = None

    async def run(self):
        while not self.done:
            await asyncio.sleep(self.gap)
            try:
                snap = await self.image.progress()
            except Exception:
                continue
            if snap is None:
                return
            text = line(snap, self.tier)
            now = self.clock()
            if self.done or not text or text == self.shown or (self.at is not None and now - self.at < self.gap):
                continue
            self.busy = True
            try:
                await self.edit(self.channel_id, self.pid, text)
            except Exception as err:
                print("progress edit failed: %r" % err, flush=True)
            finally:
                self.busy = False
            self.shown, self.at = text, now


@asynccontextmanager
async def watch(surface, channel_id, pid, image, tier, gap=1.0):
    if pid is None or getattr(surface, "edit_status", None) is None or getattr(image, "progress", None) is None:
        yield None
        return
    poll = Poller(surface, channel_id, pid, image, tier, gap)
    task = asyncio.ensure_future(poll.run())
    try:
        yield poll
    finally:
        poll.done = True
        if not poll.busy:
            task.cancel()
        with suppress(asyncio.CancelledError, Exception):
            await task


async def wake(surface, ctx, job, after=3.0, gap=1.0, clock=time.monotonic):
    task = asyncio.ensure_future(job)
    send = getattr(surface, "send_status", None)
    if not getattr(ctx, "force", False) or getattr(ctx, "via_voice", False) or send is None:
        return await task
    began = clock()
    try:
        done, _ = await asyncio.wait({task}, timeout=after)
        if done or clock() - WOKE.get(ctx.channel_id, -1e9) < WAKE_GAP:
            return await task
        WOKE[ctx.channel_id] = clock()
        try:
            pid = await send(ctx.channel_id, "Waking up my brain... %ds" % (clock() - began))
        except Exception as err:
            print("wake status failed: %r" % err, flush=True)
            return await task
        edit = getattr(surface, "edit_status", None)
        while True:
            done, _ = await asyncio.wait({task}, timeout=gap)
            secs = int(clock() - began)
            if done:
                text = "Brain's awake (%ds)" % secs
            else:
                text = "Waking up my brain... %ds" % secs
            if edit is not None:
                try:
                    await edit(ctx.channel_id, pid, text)
                except Exception as err:
                    print("wake edit failed: %r" % err, flush=True)
            if done:
                return task.result()
    finally:
        if not task.done():
            task.cancel()
