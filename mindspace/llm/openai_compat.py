"""Any OpenAI-compatible chat API: OpenAI itself, OpenRouter, Groq, Gemini's OpenAI endpoint,
LM Studio, vLLM, llama.cpp's server... Give it a base URL and (usually) an API key."""

from __future__ import annotations

import json

import openai

from .base import Message, OnText, ProviderError, Reply, Timer, ToolCall, ToolSpec, b64, emit, image_mime


class OpenAICompat:
    def __init__(self, base_url: str = "https://api.openai.com/v1", api_key: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.is_openai = "api.openai.com" in self.base_url
        self.client = openai.AsyncOpenAI(base_url=self.base_url, api_key=api_key or "none", timeout=600.0, max_retries=1)

    async def models(self) -> list[str]:
        try:
            page = await self.client.models.list()
            return sorted(m.id for m in page.data)
        except openai.OpenAIError as e:
            raise ProviderError(str(e)) from e

    async def chat(self, model: str, messages: list[Message], tools: list[ToolSpec] | None = None, *,
                   think: str = "off", on_text: OnText | None = None, temperature: float | None = None,
                   max_tokens: int = 4096) -> Reply:
        kwargs: dict = {"model": model, "messages": to_openai(messages), "stream": True,
                        "stream_options": {"include_usage": True}}
        if tools:
            kwargs["tools"] = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                                 "parameters": t.parameters}} for t in tools]
        if temperature is not None:
            kwargs["temperature"] = temperature
        # OpenAI's own reasoning models want max_completion_tokens; most compatible servers only know max_tokens.
        kwargs["max_completion_tokens" if self.is_openai else "max_tokens"] = max_tokens
        if self.is_openai and think not in ("off", "", None):
            kwargs["reasoning_effort"] = think

        reply, timer = Reply(), Timer()
        partial: dict[int, dict] = {}   # tool calls arrive in pieces, keyed by index
        try:
            stream = await self.client.chat.completions.create(**kwargs)
            async for chunk in stream:
                if chunk.usage:
                    reply.input_tokens = chunk.usage.prompt_tokens or 0
                    reply.output_tokens = chunk.usage.completion_tokens or 0
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                if delta.content:
                    timer.mark()
                    reply.content += delta.content
                    await emit(on_text, delta.content)
                for tc in delta.tool_calls or []:
                    timer.mark()
                    p = partial.setdefault(tc.index, {"id": "", "name": "", "args": ""})
                    if tc.id:
                        p["id"] = tc.id
                    if tc.function and tc.function.name:
                        p["name"] += tc.function.name
                    if tc.function and tc.function.arguments:
                        p["args"] += tc.function.arguments
        except openai.OpenAIError as e:
            raise ProviderError(str(e)) from e
        for i in sorted(partial):
            p = partial[i]
            try:
                args = json.loads(p["args"]) if p["args"].strip() else {}
            except ValueError:
                args = {"_raw": p["args"]}
            reply.tool_calls.append(ToolCall(p["id"] or f"call_{i}", p["name"], args))
        return timer.fill(reply)


def to_openai(messages: list[Message]) -> list[dict]:
    out = []
    for m in messages:
        if m.role == "tool":
            out.append({"role": "tool", "tool_call_id": m.tool_call_id or "", "content": m.content})
            continue
        if m.images:
            parts: list[dict] = [{"type": "text", "text": m.content}] if m.content else []
            parts += [{"type": "image_url", "image_url": {"url": f"data:{image_mime(i)};base64,{b64(i)}"}} for i in m.images]
            d: dict = {"role": m.role, "content": parts}
        else:
            d = {"role": m.role, "content": m.content}
        if m.tool_calls:
            d["tool_calls"] = [{"id": tc.id, "type": "function",
                                "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)}} for tc in m.tool_calls]
            if not m.content:
                d["content"] = None
        out.append(d)
    return out
