import pytest

from db import Memory
from tools import RunContext, Tools


class FakeSurface:
    def __init__(self):
        self.events = []
        self.next_id = 1000
        self.voice_channel = 55
        self.restricted = set()
        self.ranks = {}

    def new_id(self):
        self.next_id += 1
        return self.next_id

    async def send(self, channel_id, text, reply_to=None):
        self.events.append(("send", channel_id, text, reply_to))
        return self.new_id()

    async def say(self, channel_id, text):
        self.events.append(("say", channel_id, text))
        return self.new_id()

    async def send_status(self, channel_id, text):
        self.events.append(("status", channel_id, text))
        return self.new_id()

    async def edit_status(self, channel_id, message_id, text):
        self.events.append(("edit_status", message_id, text))

    async def send_image(self, channel_id, data, filename, replace=None):
        self.events.append(("image", channel_id, data))
        self.files = getattr(self, "files", []) + [(channel_id, filename)]
        if replace is not None:
            self.events.append(("replaced", replace))
            return replace
        return self.new_id()

    async def restricted_channel(self, channel_id):
        return channel_id in self.restricted

    async def standing(self, user_id):
        return self.ranks.get(user_id, "crew")

    async def react(self, channel_id, message_id, emoji):
        self.events.append(("react", message_id, emoji))

    async def start_typing(self, channel_id):
        self.events.append(("typing", channel_id))

    async def stop_typing(self, channel_id):
        self.events.append(("stop_typing", channel_id))

    async def voice_channel_of(self, user_id):
        return self.voice_channel

    async def set_avatar(self, data):
        self.events.append(("avatar", data))


class FakeLLM:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    async def chat(self, messages, tools=None, think=None, max_tokens=None, temperature=None):
        self.calls.append({"messages": [dict(m) for m in messages], "tools": tools, "think": think})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeImage:
    def __init__(self):
        self.prompts = []
        self.portraits = []
        self.refs = []
        self.tiers = []

    async def generate(self, prompt, width=832, height=1216, self_portrait=False, refs=None, ref_scale=None, tier="sfw"):
        self.tiers.append(tier)
        self.prompts.append(prompt)
        self.portraits.append(self_portrait)
        self.refs.append((refs, ref_scale))
        return b"png-bytes"


class FakeDeepSeek:
    def __init__(self, answer="forty two"):
        self.answer = answer
        self.questions = []

    async def ask(self, question, system=""):
        self.questions.append(question)
        return self.answer


class FakeVoice:
    def __init__(self):
        self.joined = None

    async def join_vc(self, channel_id):
        self.joined = channel_id

    async def leave_vc(self, reason="asked"):
        self.joined = None


class FakeScreen:
    def __init__(self):
        self.shots = 0
        self.clips = []
        self.clip_data = b"mp4-bytes"

    async def shot(self):
        self.shots += 1
        return b"screen-png"

    async def clip(self, seconds):
        self.clips.append(seconds)
        return self.clip_data


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


def say(text):
    return {"role": "assistant", "content": text}


@pytest.fixture
def memory():
    return Memory(":memory:")


@pytest.fixture
def surface():
    return FakeSurface()


@pytest.fixture
def ctx():
    return RunContext(channel_id=10, guild_id=1, trigger_message_id=500, author_id=7, author_name="mia")


@pytest.fixture
def tools(surface, memory):
    return Tools(surface, memory, image=FakeImage(), deepseek=FakeDeepSeek(), voice=FakeVoice(), self_id=99, screen=FakeScreen(), clock=Clock())

