import asyncio
import os
import tempfile

MAX_BYTES = 8 * 1024 * 1024 - 200 * 1024
MIN_SECONDS = 3
MAX_SECONDS = 15
SCALE = "scale='min(1280,iw)':-2"


class ScreenError(Exception):
    pass


def clamp_seconds(value):
    try:
        value = int(float(value))
    except (TypeError, ValueError):
        value = 5
    return max(MIN_SECONDS, min(MAX_SECONDS, value))


class Grabber:
    async def shot(self):
        raise NotImplementedError

    async def clip(self, seconds):
        raise NotImplementedError


class X11Grabber(Grabber):
    def __init__(self, display=":2", xauth="", ffmpeg="ffmpeg"):
        self.display = display or ":2"
        self.xauth = xauth
        self.ffmpeg = ffmpeg

    def env(self):
        env = dict(os.environ)
        env["DISPLAY"] = self.display
        if self.xauth:
            env["XAUTHORITY"] = self.xauth
        return env

    async def run(self, args, timeout):
        proc = await asyncio.create_subprocess_exec(
            self.ffmpeg, "-y", "-loglevel", "error", *args,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
            env=self.env(),
        )
        try:
            _, err = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise ScreenError("ffmpeg timed out")
        if proc.returncode != 0:
            raise ScreenError("ffmpeg failed: %s" % err.decode(errors="replace")[-200:])

    async def shot(self):
        with tempfile.TemporaryDirectory(prefix="cinder-screen-") as folder:
            path = os.path.join(folder, "shot.png")
            await self.run(["-f", "x11grab", "-i", self.display, "-frames:v", "1", "-vf", SCALE, path], 15)
            return self.read(path)

    async def clip(self, seconds):
        seconds = clamp_seconds(seconds)
        with tempfile.TemporaryDirectory(prefix="cinder-screen-") as folder:
            path = os.path.join(folder, "clip.mp4")
            await self.run(
                [
                    "-f", "x11grab", "-framerate", "15", "-i", self.display, "-t", str(seconds),
                    "-vf", SCALE, "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                    "-b:v", "3M", "-maxrate", "3M", "-bufsize", "6M", "-movflags", "+faststart",
                    "-fs", str(MAX_BYTES), path,
                ],
                seconds + 20,
            )
            return self.read(path)

    def read(self, path):
        if not os.path.exists(path):
            raise ScreenError("nothing was captured")
        with open(path, "rb") as f:
            data = f.read()
        if not data:
            raise ScreenError("nothing was captured")
        return data


def screen_command(memory, is_owner, mode):
    if mode == "status":
        return "screen sharing is %s" % ("on" if memory.screen_on() else "off")
    if not is_owner:
        return "owner only sorry"
    if mode not in ("on", "off"):
        return "say on, off or status"
    memory.set_screen(mode == "on")
    return "screen sharing %s" % mode
