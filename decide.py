import asyncio
import os
import time

PROMPT = (
    "You decide if Cinder, a cat girl in a small friends' discord server, should chime in on the LAST message. "
    "She is a friend in the chat, not a helper. Most messages are not for her, so lean NO. "
    "YES only when a normal friend would jump in: a question to the whole room that nobody answered yet, something said about her, "
    "or a joke aimed at nobody that begs for a punchline. "
    "NO for people talking to each other, private stuff, arguments between two people, filler like ok or lol, and one word replies. "
    "Answer with one word, YES or NO."
)

SHOTS = [
    ("mia: does anyone know a good game for 4 people\njoe: idk\nmia: anyone??", "YES"),
    ("joe: what do you call a cat that can't stop talking", "YES"),
    ("mia: joe did you finish the essay\njoe: almost, sending it tonight", "NO"),
    ("joe: lol\nmia: ok", "NO"),
    ("mia: you never listen\njoe: i literally did what you said\nmia: no you didnt", "NO"),
    ("mia: want pizza tonight?\njoe: sure", "NO"),
]

TIMEOUT = float(os.environ.get("DECIDE_TIMEOUT") or 30)


class Decider:
    def __init__(self, llm, cooldown=120.0, clock=time.monotonic, gpu=None, prompt=None, shots=None):
        self.llm = llm
        self.prompt = prompt or PROMPT
        self.shots = SHOTS if shots is None else shots
        self.cooldown = cooldown
        self.clock = clock
        self.gpu = gpu
        self.last_spoke = {}

    def mark_spoke(self, channel_id):
        self.last_spoke[channel_id] = self.clock()

    def cooling_down(self, channel_id):
        last = self.last_spoke.get(channel_id)
        return last is not None and self.clock() - last < self.cooldown

    def messages(self, transcript, hint=""):
        lines = transcript.strip().splitlines()[-12:]
        convo = [{"role": "system", "content": self.prompt + (" " + hint if hint else "")}]
        for chat, answer in self.shots:
            convo.append({"role": "user", "content": chat})
            convo.append({"role": "assistant", "content": answer})
        body = "\n".join(lines[:-1])
        last = "LAST MESSAGE: " + lines[-1]
        convo.append({"role": "user", "content": (body + "\n" if body else "") + last})
        return convo

    async def should_speak(self, channel_id, transcript, hint=""):
        if not transcript.strip() or self.cooling_down(channel_id):
            return False
        try:
            if self.gpu is not None:
                await asyncio.wait_for(self.gpu.ensure("llm"), TIMEOUT)
            reply = await asyncio.wait_for(self.llm.chat(self.messages(transcript, hint), think=False, max_tokens=4), TIMEOUT)
        except Exception:
            return False
        return (reply.get("content") or "").strip().upper().startswith("YES")
