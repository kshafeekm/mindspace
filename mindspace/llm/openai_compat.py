"""Any OpenAI-compatible chat API: Gemini, Kimi, Qwen, DeepSeek, Groq, OpenRouter, LM Studio, vLLM,
llama.cpp's server... Give it a base URL and (usually) an API key. OpenAI itself has a newer API, which
its current models need for tools: see openai_responses.py.

They all speak the same format, but differ in two ways that matter here:
- How to ask for less thinking (`thinking_args`). A server that turns an option down is asked again
  without it, and the answer is remembered.
- Some want their own notes back. Kimi and DeepSeek refuse a tool conversation without the
  `reasoning_content` they sent, Gemini without the signature on its tool calls, and OpenRouter passes on
  whatever the model behind it needs. That's what Message.raw carries.
"""

from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

import openai

from ..services import is_local
from .base import Message, OnText, ProviderError, Reply, Timer, ToolCall, ToolSpec, b64, emit, image_mime

# Models in a service's list that can't hold a conversation.
_NOT_CHAT = re.compile(r"embed|whisper|transcri|tts|speech|audio|realtime|live|image|video|imagen|veo|lyria|moderation|guard|"
                       r"rerank|orpheus|dall-e|sora|ocr|asr|:batch$", re.I)
_THINKING_ROOM = 16000      # thinking counts towards the reply's limit, so a thinking model needs a high one


def chat_models(ids: list[str]) -> list[str]:
    return [i for i in ids if not _NOT_CHAT.search(i)]


class OpenAICompat:
    def __init__(self, base_url: str, api_key: str | None = None, label: str = "This service", needs_key: bool = False,
                 suggested: list[str] | None = None):
        self.base_url = base_url.rstrip("/")
        self.host = urlsplit(self.base_url).hostname or ""
        self.label, self.suggested = label, suggested or []
        self.local = is_local({"base_url": self.base_url})
        self.missing_key = needs_key and not api_key
        self.tag = f"openai:{self.base_url}"          # whose notes Message.raw holds
        self.refused: dict[str, set[tuple]] = {}      # model -> the options it turned down, and their values
        self.client = openai.AsyncOpenAI(base_url=self.base_url, api_key=api_key or "none", timeout=600.0, max_retries=1)

    def check_key(self) -> None:
        if self.missing_key:
            raise ProviderError(f"{self.label} needs an API key. Add it in Settings → Model.")

    async def models(self) -> list[str]:
        self.check_key()
        try:
            page = await self.client.models.list()
        except openai.NotFoundError:
            return list(self.suggested)               # no list to offer
        except openai.OpenAIError as e:
            raise ProviderError(explain(e, self.label, self.local)) from e
        # OpenRouter says which models can use tools; the team needs one that can.
        found = [m.id.removeprefix("models/") for m in page.data
                 if "tools" in ((m.model_extra or {}).get("supported_parameters") or ["tools"])]
        return sorted(chat_models(found)) or list(self.suggested)

    async def chat(self, model: str, messages: list[Message], tools: list[ToolSpec] | None = None, *,
                   think: str = "off", on_text: OnText | None = None, temperature: float | None = None,
                   max_tokens: int = 4096) -> Reply:
        self.check_key()
        options, room = thinking_args(self.host, think)
        options |= {"stream_options": {"include_usage": True}, "max_tokens": max(max_tokens, room)}
        if temperature is not None:
            options["temperature"] = temperature
        base: dict = {"model": model, "messages": self.to_wire(messages), "stream": True}
        if tools:
            base["tools"] = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                               "parameters": t.parameters}} for t in tools]
        reply, timer = Reply(), Timer()
        partial: dict[int, dict] = {}   # tool calls arrive in pieces, keyed by index
        details: list = []
        try:
            stream = await self._start(base, options)
            async for chunk in stream:
                if chunk.usage:
                    reply.input_tokens = chunk.usage.prompt_tokens or 0
                    reply.output_tokens = chunk.usage.completion_tokens or 0
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                extra = delta.model_extra or {}
                reply.thinking += extra.get("reasoning_content") or extra.get("reasoning") or ""
                details += extra.get("reasoning_details") or []
                if delta.content:
                    timer.mark()
                    reply.content += delta.content
                    await emit(on_text, delta.content)
                for tc in delta.tool_calls or []:
                    timer.mark()
                    # Gemini numbers every call 0 and sends each one whole, so a new id is a new call too.
                    slot = tc.index if tc.index is not None else len(partial)
                    if tc.id and partial.get(slot, {}).get("id") not in (None, "", tc.id):
                        slot = max(partial) + 1
                    elif not tc.id and partial and slot not in partial:
                        slot = max(partial)
                    p = partial.setdefault(slot, {"id": "", "name": "", "args": "", "extra": {}})
                    if tc.id:
                        p["id"] = tc.id
                    if tc.function and tc.function.name:
                        p["name"] += tc.function.name
                    if tc.function and tc.function.arguments:
                        p["args"] += tc.function.arguments
                    p["extra"] |= tc.model_extra or {}
        except openai.OpenAIError as e:
            raise ProviderError(explain(e, self.label, self.local)) from e
        calls = []
        for i in sorted(partial):
            p = partial[i]
            try:
                args = json.loads(p["args"]) if p["args"].strip() else {}
            except ValueError:
                args = {"_raw": p["args"]}
            reply.tool_calls.append(ToolCall(p["id"] or f"call_{i}", p["name"], args))
            calls.append({"id": p["id"] or f"call_{i}", "type": "function",
                          "function": {"name": p["name"], "arguments": p["args"] or "{}"}, **p["extra"]})
        notes = {"reasoning_content": reply.thinking} if reply.thinking and _wants_reasoning(self.host) else \
                {"reasoning_details": details} if details and self.host == "openrouter.ai" else {}
        if notes or any(p["extra"] for p in partial.values()):
            reply.raw = [{"role": "assistant", "content": reply.content or (None if calls else ""), **({"tool_calls": calls} if calls else {}), **notes}]
            reply.raw_provider = self.tag
        return timer.fill(reply)

    async def _start(self, base: dict, options: dict):
        """Open the stream, leaving out (or lowering) any option this server says it doesn't take."""
        refused = self.refused.setdefault(base["model"], set())
        for name in list(options):
            while name in options and _asked(options, name) in refused:
                options = _without(options, name)
        while True:
            body = {k: v for k, v in options.items() if k in _SDK_ARGS}
            extra = {k: v for k, v in options.items() if k not in _SDK_ARGS}
            try:
                return await self.client.chat.completions.create(**base, **body, extra_body=extra or None)
            except (openai.BadRequestError, openai.UnprocessableEntityError) as e:
                name = next((n for n in options if _about(n, str(e).lower())), None)
                lower = _without(options, name) if name else options
                if lower == options:
                    raise
                refused.add(_asked(options, name))
                options = lower

    def to_wire(self, messages: list[Message]) -> list[dict]:
        return [m.raw[0] if m.raw and m.raw_provider == self.tag else d for m, d in zip(messages, to_openai(messages), strict=True)]


# ── what differs between services ────────────────────────────────────────────────────────────
_SDK_ARGS = {"stream_options", "max_tokens", "max_completion_tokens", "temperature", "reasoning_effort"}
_HINTS = {"reasoning_effort": ("reasoning", "effort", "think"), "reasoning": ("reasoning", "effort"), "thinking": ("thinking",),
          "enable_thinking": ("thinking",), "stream_options": ("stream_options", "include_usage"),
          "max_tokens": ("max_tokens", "max_completion_tokens"), "temperature": ("temperature",)}


def thinking_args(host: str, think: str) -> tuple[dict, int]:
    """(options, room to leave for thinking) for "off", "low" or "high" on this service."""
    off, effort = think in ("off", "", None), "low" if think in ("off", "", None, "low") else "high"
    if "moonshot" in host:                                    # always thinks
        return {"reasoning_effort": effort}, _THINKING_ROOM
    if host.endswith("googleapis.com"):                       # some models can only think less, not stop
        return {"reasoning_effort": "minimal" if off else effort}, _THINKING_ROOM
    if "deepseek" in host:
        return ({"thinking": {"type": "disabled"}}, 0) if off else \
               ({"thinking": {"type": "enabled"}, "reasoning_effort": effort}, _THINKING_ROOM)
    if host.endswith("aliyuncs.com"):
        return {"enable_thinking": not off}, 0 if off else _THINKING_ROOM
    if host == "openrouter.ai":
        return {"reasoning": {"effort": "none" if off else effort}}, 8000
    return {}, 0


def _wants_reasoning(host: str) -> bool:
    return "moonshot" in host or "deepseek" in host


def _about(name: str, error: str) -> bool:
    return any(hint in error for hint in _HINTS.get(name, (name,)))


def _asked(options: dict, name: str) -> tuple:
    return name, "" if name.startswith("max_") else str(options[name])


def _without(options: dict, name: str) -> dict:
    """The options with this one lowered if it can be, and otherwise left out."""
    rest = {k: v for k, v in options.items() if k != name}
    value = options.get(name)
    if name == "max_tokens" and value:
        return {**rest, "max_completion_tokens": value}
    if value in ("none", "minimal"):
        return {**rest, name: "low"}
    if value == {"effort": "none"}:
        return {**rest, name: {"effort": "low"}}
    return rest


def explain(e: Exception, label: str, local: bool = False) -> str:
    """A service's error in words that say what to do about it."""
    if isinstance(e, (openai.AuthenticationError, openai.PermissionDeniedError)):
        return f"{label} didn't accept the API key. Check it in Settings. ({_message(e)})"
    if isinstance(e, openai.RateLimitError):
        return f"{label} says you've reached a limit, or the account has no credit left. ({_message(e)})"
    if isinstance(e, openai.APIConnectionError):
        return f"Couldn't reach {label}. " + ("Is it running?" if local else "Check your connection, and the address in Settings.")
    return f"{label}: {_message(e)}"


def _message(e: Exception) -> str:
    """What the service itself said, without the SDK's wrapping."""
    body = getattr(e, "body", None)
    said = body.get("message") if isinstance(body, dict) else None
    return str(said or getattr(e, "message", "") or e).strip()[:300]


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
