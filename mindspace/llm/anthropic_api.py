"""Claude, through Anthropic's official SDK.

Credentials: an API key saved in Settings (kept in the system's password store), or whatever the SDK finds by
itself: ANTHROPIC_API_KEY, or a profile from `ant auth login`.

Notes for current Claude models (Opus 5.6 and friends):
- Thinking can't be switched off; `effort` sets how hard it thinks, so "off" maps to low effort.
- Sampling settings (temperature) are rejected, so they're never sent.
- Each assistant turn goes back exactly as Claude sent it (thinking blocks included), or a later
  turn in the same tool loop can be rejected. That's what Message.raw carries.
- Its thinking only counts in the conversation it came from. Once older messages have been shortened or
  dropped to save space, Claude refuses the leftover thinking, so from then on it's told to skip it.
- On models that support it, a declined request is re-run on a fallback model inside the same call
  (server-side fallbacks, "default" routing).
"""

from __future__ import annotations

import json

import anthropic

from ..services import SERVICES
from .base import Message, OnText, ProviderError, Reply, Timer, ToolCall, ToolSpec, b64, emit, image_mime

# Shown in the model picker when the account can't list models.
KNOWN_MODELS = SERVICES["anthropic"]["think"]
_EFFORT_PREFIXES = ("claude-opus-5", "claude-sonnet-5", "claude-haiku-5", "claude-fable-5", "claude-mythos-5",
                    "claude-opus-4-8", "claude-opus-4-7", "claude-opus-4-6", "claude-sonnet-4-6")
_FALLBACK_MODELS = {"claude-opus-5-6", "claude-sonnet-5-6", "claude-opus-5-5", "claude-opus-5", "claude-fable-5-1", "claude-fable-5-2", "claude-sonnet-5-5"}
_EFFORT = {"off": "low", "low": "low", "medium": "medium", "high": "high", "xhigh": "xhigh", "max": "max"}
PROVIDER = "anthropic"
_NO_KEY = "Claude needs an API key. Add it in Settings → Model, or run `ant auth login` in Terminal."
_SKIP_STALE = {"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}}


class AnthropicAPI:
    def __init__(self, api_key: str | None = None):
        try:
            self.client = anthropic.AsyncAnthropic(api_key=api_key) if api_key else anthropic.AsyncAnthropic()
        except anthropic.AnthropicError as e:
            self.client, self._init_error = None, str(e)
        else:
            self._init_error = None

    def _need_client(self) -> anthropic.AsyncAnthropic:
        if self.client is None:
            raise ProviderError(f"Claude isn't set up: {self._init_error}. Add an API key in Settings, "
                                "or run `ant auth login` in a terminal.")
        return self.client

    async def models(self) -> list[str]:
        try:
            return [m.id async for m in self._need_client().models.list()]
        except TypeError as e:          # what the SDK raises when it finds no key and no sign-in
            raise ProviderError(_NO_KEY) from e
        except anthropic.AuthenticationError as e:
            raise ProviderError("Claude didn't accept the API key. Check it in Settings.") from e
        except anthropic.AnthropicError:
            return list(KNOWN_MODELS)

    async def chat(self, model: str, messages: list[Message], tools: list[ToolSpec] | None = None, *,
                   think: str = "off", on_text: OnText | None = None, temperature: float | None = None,
                   max_tokens: int = 4096) -> Reply:
        client = self._need_client()
        system, convo = to_anthropic(messages)
        # Thinking shares max_tokens with the answer, so leave it room.
        kwargs: dict = {"model": model, "max_tokens": max(max_tokens, 32000), "messages": convo}
        if system:
            kwargs["system"] = system
        if tools:
            # Inputs stream as they're written; the SDK's parser is tolerant, so inputs are checked
            # before any tool runs (here for shape, in the tool registry for each argument).
            kwargs["tools"] = [{"name": t.name, "description": t.description, "input_schema": t.parameters,
                                "eager_input_streaming": True} for t in tools]
        if model.startswith(_EFFORT_PREFIXES):
            kwargs["output_config"] = {"effort": _EFFORT.get(think, "medium")}

        mine = [m for m in messages if m.raw is not None and m.raw_provider == PROVIDER]
        betas = []
        if model in _FALLBACK_MODELS:
            betas, kwargs["fallbacks"] = ["server-side-fallback-2026-07-01"], "default"

        def skip_stale() -> None:
            kwargs["thinking"] = _SKIP_STALE
            betas.append("thinking-binding-controls-2026-08-01")

        if model.startswith(_EFFORT_PREFIXES) and any(m.raw_stale for m in mine):
            skip_stale()

        reply, timer = Reply(raw_provider=PROVIDER), Timer()
        for attempt in range(3):
            try:
                cm = client.beta.messages.stream(**kwargs, betas=betas) if betas else client.messages.stream(**kwargs)
                async with cm as stream:
                    async for event in stream:
                        if event.type == "text":
                            timer.mark()
                            await emit(on_text, event.text)
                        elif event.type == "thinking":
                            reply.thinking += event.thinking
                        elif event.type == "input_json":
                            timer.mark()
                    final = await stream.get_final_message()
                break
            except TypeError as e:
                if "authentication" not in str(e):
                    raise
                raise ProviderError(_NO_KEY) from e
            except ValueError as e:
                # A tool input the SDK couldn't parse at all: there's no tool_use id to answer, so ask again.
                if attempt == 2:
                    raise ProviderError(f"Claude sent a tool call that couldn't be read: {e}") from e
            except anthropic.BadRequestError as e:
                if attempt == 2 or "thinking" in kwargs or "bound to a different conversation" not in str(e):
                    raise ProviderError(f"Claude API error {e.status_code}: {e.message}") from e
                for m in mine:
                    m.raw_stale = True
                skip_stale()
            except anthropic.AuthenticationError as e:
                raise ProviderError("Claude rejected the API key. Check it in Settings.") from e
            except anthropic.NotFoundError as e:
                raise ProviderError(f"Claude doesn't know the model {model!r}.") from e
            except anthropic.RateLimitError as e:
                raise ProviderError("Claude's rate limit was hit; try again in a moment.") from e
            except anthropic.APIStatusError as e:
                raise ProviderError(f"Claude API error {e.status_code}: {e.message}") from e
            except anthropic.APIConnectionError as e:
                raise ProviderError("Couldn't reach the Claude API (network).") from e

        if final.stop_reason == "refusal":
            details = getattr(final, "stop_details", None)
            raise ProviderError(f"Claude declined this request ({getattr(details, 'category', None) or 'policy'}).")
        tool_uses = [b for b in final.content if b.type == "tool_use"]
        if final.stop_reason == "max_tokens" and tool_uses:
            raise ProviderError("Claude's reply was cut off in the middle of a tool call.")
        reply.content = "".join(b.text for b in final.content if b.type == "text")
        for b in tool_uses:
            args = b.input if isinstance(b.input, dict) else {"_invalid": json.dumps(b.input, default=str)}
            reply.tool_calls.append(ToolCall(b.id, b.name, args))
        reply.input_tokens = final.usage.input_tokens or 0
        reply.output_tokens = final.usage.output_tokens or 0
        reply.raw = [b.to_dict() for b in final.content]
        return timer.fill(reply)


def to_anthropic(messages: list[Message]) -> tuple[str, list[dict]]:
    """System text, and the turns in Claude's format. Tool results (and any screenshot that follows
    them) go back together in one user turn."""
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    out: list[dict] = []

    def user_blocks() -> list:
        if not out or out[-1]["role"] != "user":
            out.append({"role": "user", "content": []})
        return out[-1]["content"]

    for m in messages:
        if m.role == "system":
            continue
        if m.role == "assistant":
            if m.raw is not None and m.raw_provider == PROVIDER:
                out.append({"role": "assistant", "content": m.raw})
                continue
            blocks: list[dict] = [{"type": "text", "text": m.content}] if m.content else []
            blocks += [{"type": "tool_use", "id": tc.id, "name": tc.name, "input": tc.arguments} for tc in m.tool_calls]
            out.append({"role": "assistant", "content": blocks or [{"type": "text", "text": "…"}]})
        elif m.role == "tool":
            user_blocks().append({"type": "tool_result", "tool_use_id": m.tool_call_id or "", "content": m.content or "(no output)"})
        else:
            blocks = user_blocks()
            blocks += [{"type": "image", "source": {"type": "base64", "media_type": image_mime(i), "data": b64(i)}}
                       for i in m.images]
            if m.content:
                blocks.append({"type": "text", "text": m.content})
    if out and out[0]["role"] != "user":
        out.insert(0, {"role": "user", "content": [{"type": "text", "text": "(start)"}]})
    return system, out
