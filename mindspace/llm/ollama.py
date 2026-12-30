"""Ollama, the default: models running on this computer (http://127.0.0.1:11434)."""

from __future__ import annotations

import json
import uuid
from contextlib import contextmanager

import httpx

from .base import Message, OnText, ProviderError, Reply, Timer, ToolCall, ToolSpec, b64, emit

_TIMEOUT = httpx.Timeout(connect=5.0, read=600.0, write=60.0, pool=5.0)   # first token includes loading


@contextmanager
def _needs_ollama():
    try:
        yield
    except httpx.ConnectError as e:
        raise ProviderError("Ollama isn't running. Open it, or get it from ollama.com.") from e


class Ollama:
    def __init__(self, base_url: str = "http://127.0.0.1:11434", num_ctx: int = 32768, keep_alive: str = "30m"):
        self.base_url = base_url.rstrip("/")
        # Ollama reserves memory for a model's whole default context (Qwen4: 1M tokens), which can
        # push other models out. 32K is plenty for an agent turn and keeps the cache small.
        self.num_ctx = num_ctx
        self.keep_alive = keep_alive
        self._caps: dict[str, set[str]] = {}

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base_url, timeout=_TIMEOUT)

    async def models(self) -> list[str]:
        with _needs_ollama():
            async with self._client() as c:
                r = await c.get("/api/tags")
        r.raise_for_status()
        return [m["name"] for m in r.json().get("models", [])]

    async def capabilities(self, model: str) -> set[str]:
        if model not in self._caps:
            with _needs_ollama():
                async with self._client() as c:
                    r = await c.post("/api/show", json={"model": model})
            if r.status_code >= 400:
                raise ProviderError(_error(r.text))
            self._caps[model] = set(r.json().get("capabilities", []))
        return self._caps[model]

    async def load(self, model: str) -> None:
        """An empty prompt loads the model and keeps it in memory, so the first real turn is quick."""
        async with self._client() as c:
            r = await c.post("/api/generate", json={"model": model, "prompt": "", "keep_alive": self.keep_alive,
                                                    "options": {"num_ctx": self.num_ctx}})
            r.raise_for_status()

    async def chat(self, model: str, messages: list[Message], tools: list[ToolSpec] | None = None, *,
                   think: str = "off", on_text: OnText | None = None, temperature: float | None = None,
                   max_tokens: int = 4096) -> Reply:
        caps = await self.capabilities(model)
        options: dict = {"num_ctx": self.num_ctx, "num_predict": max_tokens}
        if temperature is not None:
            options["temperature"] = temperature
        payload: dict = {"model": model, "messages": to_ollama(messages), "stream": True,
                         "keep_alive": self.keep_alive, "options": options}
        if tools and "tools" in caps:
            payload["tools"] = [tool_json(t) for t in tools]
        if "thinking" in caps:
            payload["think"] = False if think in ("off", "", None) else think

        reply, timer = Reply(), Timer()
        with _needs_ollama():
            async with self._client() as c, c.stream("POST", "/api/chat", json=payload) as r:
                if r.status_code >= 400:
                    raise ProviderError(_error((await r.aread()).decode(errors="replace")))
                async for line in r.aiter_lines():
                    if not line.strip():
                        continue
                    chunk = json.loads(line)
                    if "error" in chunk:
                        raise ProviderError(chunk["error"])
                    msg = chunk.get("message") or {}
                    if msg.get("thinking"):
                        reply.thinking += msg["thinking"]
                    if msg.get("content"):
                        timer.mark()
                        reply.content += msg["content"]
                        await emit(on_text, msg["content"])
                    for tc in msg.get("tool_calls") or []:
                        timer.mark()
                        fn = tc.get("function", {})
                        args = fn.get("arguments") or {}
                        if isinstance(args, str):
                            args = _loads(args)
                        reply.tool_calls.append(ToolCall(tc.get("id") or f"call_{uuid.uuid4().hex[:8]}", fn.get("name", ""), args))
                    if chunk.get("done"):
                        reply.input_tokens = chunk.get("prompt_eval_count", 0)
                        reply.output_tokens = chunk.get("eval_count", 0)
        return timer.fill(reply)


def tool_json(t: ToolSpec) -> dict:
    return {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}


def to_ollama(messages: list[Message]) -> list[dict]:
    out = []
    for m in messages:
        d: dict = {"role": m.role, "content": m.content}
        if m.images:
            d["images"] = [b64(i) for i in m.images]
        if m.tool_calls:
            d["tool_calls"] = [{"id": tc.id, "function": {"name": tc.name, "arguments": tc.arguments}} for tc in m.tool_calls]
        if m.role == "tool" and m.name:
            d["tool_name"] = m.name
        out.append(d)
    return out


def _loads(s: str) -> dict:
    try:
        v = json.loads(s)
        return v if isinstance(v, dict) else {"value": v}
    except ValueError:
        return {"_raw": s}


def _error(body: str) -> str:
    try:
        return json.loads(body).get("error", body)
    except (ValueError, AttributeError):
        return body
