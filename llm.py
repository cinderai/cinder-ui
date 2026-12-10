import os

import aiohttp

TIMEOUT = float(os.environ.get("LLM_TIMEOUT") or 90)


class LLMError(Exception):
    pass


class OllamaClient:
    def __init__(self, url, model, session=None, keep_alive="30m", num_ctx=8192):
        self.url = url.rstrip("/")
        self.model = model
        self.keep_alive = keep_alive
        self.num_ctx = num_ctx
        self.session = session
        self.last_stats = None

    async def post(self, path, payload, timeout=None):
        if self.session is None:
            self.session = aiohttp.ClientSession()
        try:
            async with self.session.post(
                self.url + path, json=payload, timeout=aiohttp.ClientTimeout(total=timeout or TIMEOUT)
            ) as res:
                body = await res.json()
                if res.status >= 400:
                    raise LLMError("ollama %s: %s" % (res.status, body))
                return body
        except aiohttp.ClientError as err:
            raise LLMError("ollama unreachable: %s" % err)
        except TimeoutError:
            raise LLMError("ollama took longer than %ds" % (timeout or TIMEOUT))

    async def chat(self, messages, tools=None, think=None, max_tokens=None, temperature=None):
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {"num_ctx": self.num_ctx, "temperature": 0.9, "top_p": 0.9, "repeat_penalty": 1.15},
        }
        if tools:
            payload["tools"] = tools
        payload["think"] = False if think is None else think
        if temperature is not None:
            payload["options"]["temperature"] = temperature
        if max_tokens:
            payload["options"]["num_predict"] = max_tokens
        body = await self.post("/api/chat", payload)
        self.note(body)
        message = body.get("message")
        if not message:
            raise LLMError("ollama sent no message")
        return message

    def note(self, body):
        try:
            count = int(body.get("eval_count") or 0)
            took = int(body.get("eval_duration") or 0) / 1e9
            self.last_stats = {
                "model": body.get("model") or self.model,
                "tokens": count,
                "prompt_tokens": int(body.get("prompt_eval_count") or 0),
                "seconds": round(int(body.get("total_duration") or 0) / 1e9, 2),
                "per_second": round(count / took, 1) if took > 0 else None,
            }
        except (TypeError, ValueError, AttributeError):
            pass

    async def running(self):
        return await self.get("/api/ps")

    async def get(self, path, timeout=5):
        if self.session is None:
            self.session = aiohttp.ClientSession()
        try:
            async with self.session.get(self.url + path, timeout=aiohttp.ClientTimeout(total=timeout)) as res:
                return await res.json()
        except aiohttp.ClientError as err:
            raise LLMError("ollama unreachable: %s" % err)

    async def load(self):
        await self.post("/api/chat", {"model": self.model, "messages": [], "keep_alive": self.keep_alive, "stream": False, "options": {"num_ctx": self.num_ctx}})

    async def unload(self):
        await self.post("/api/chat", {"model": self.model, "messages": [], "keep_alive": 0, "stream": False})

    async def close(self):
        if self.session is not None:
            await self.session.close()


class DeepSeekClient:
    def __init__(self, api_key, base_url="https://api.deepseek.com", model="deepseek-chat", session=None):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.session = session

    async def chat(self, messages, tools=None):
        if not self.api_key:
            raise LLMError("no deepseek key set")
        if self.session is None:
            self.session = aiohttp.ClientSession()
        payload = {"model": self.model, "messages": messages, "stream": False}
        if tools:
            payload["tools"] = tools
        try:
            async with self.session.post(
                self.base_url + "/chat/completions",
                json=payload,
                headers={"Authorization": "Bearer " + self.api_key},
                timeout=aiohttp.ClientTimeout(total=120),
            ) as res:
                body = await res.json()
                if res.status >= 400:
                    raise LLMError("deepseek %s: %s" % (res.status, body))
        except aiohttp.ClientError as err:
            raise LLMError("deepseek unreachable: %s" % err)
        try:
            return body["choices"][0]["message"]
        except (KeyError, IndexError):
            raise LLMError("deepseek sent no message")

    async def ask(self, question, system="Answer briefly. Plain text, no markdown headers."):
        message = await self.chat(
            [{"role": "system", "content": system}, {"role": "user", "content": question}]
        )
        return (message.get("content") or "").strip()

    async def close(self):
        if self.session is not None:
            await self.session.close()
