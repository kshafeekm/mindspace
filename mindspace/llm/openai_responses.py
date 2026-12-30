"""OpenAI itself, through its Responses API: the current GPT models only use tools there.

Nothing is kept on OpenAI's side for later turns (`store: false`), so each turn sends the conversation
again, including the model's own reasoning items exactly as they came (encrypted; Message.raw).
"""

from __future__ import annotations

import json

import openai

from .base import Message, OnText, ProviderError, Reply, Timer, ToolCall, ToolSpec, b64, emit, image_mime
from .openai_compat import chat_models, explain

PROVIDER = "openai-responses"
_ROOM = 16000       # reasoning counts towards the reply's limit


class OpenAIResponses:
    def __init__(self, api_key: str | None = None, base_url: str = "https://api.openai.com/v1", label: str = "OpenAI"):
        self.label, self.missing_key = label, not api_key
        self.effort: dict[str, str | None] = {}       # model -> the least thinking it accepts
        self.client = openai.AsyncOpenAI(api_key=api_key or "none", base_url=base_url, timeout=600.0, max_retries=1)

    def check_key(self) -> None:
        if self.missing_key:
            raise ProviderError(f"{self.label} needs an API key. Add it in Settings → Model.")

    async def models(self) -> list[str]:
        self.check_key()
        try:
            page = await self.client.models.list()
        except openai.OpenAIError as e:
            raise ProviderError(explain(e, self.label)) from e
        return sorted(i for i in chat_models([m.id for m in page.data]) if i.startswith(("gpt-", "o", "chatgpt", "ft:")))

    async def chat(self, model: str, messages: list[Message], tools: list[ToolSpec] | None = None, *,
                   think: str = "off", on_text: OnText | None = None, temperature: float | None = None,
                   max_tokens: int = 4096) -> Reply:
        self.check_key()
        instructions, items = to_items(messages)
        kwargs: dict = {"model": model, "input": items, "stream": True, "store": False, "max_output_tokens": max(max_tokens, _ROOM)}
        if instructions:
            kwargs["instructions"] = instructions
        if tools:
            kwargs["tools"] = [{"type": "function", "name": t.name, "description": t.description, "parameters": t.parameters,
                                "strict": False} for t in tools]
        reply, timer, final = Reply(raw_provider=PROVIDER), Timer(), None
        try:
            async for event in await self._start(kwargs, think):
                if event.type == "response.output_text.delta":
                    timer.mark()
                    reply.content += event.delta
                    await emit(on_text, event.delta)
                elif event.type == "response.output_item.added" and event.item.type == "function_call":
                    timer.mark()
                elif event.type in ("response.completed", "response.incomplete"):
                    final = event.response
                elif event.type == "response.failed":
                    raise ProviderError(f"{self.label}: {event.response.error.message if event.response.error else 'the reply failed'}")
                elif event.type == "error":
                    raise ProviderError(f"{self.label}: {event.message}")
        except openai.OpenAIError as e:
            raise ProviderError(explain(e, self.label)) from e
        if final is None:
            raise ProviderError(f"{self.label}'s reply was cut off. Try again.")
        for item in final.output:
            if item.type == "function_call":
                if final.status == "incomplete":
                    raise ProviderError(f"{self.label}'s reply was cut off in the middle of a tool call.")
                try:
                    args = json.loads(item.arguments) if item.arguments.strip() else {}
                except ValueError:
                    args = {"_raw": item.arguments}
                reply.tool_calls.append(ToolCall(item.call_id, item.name, args))
            elif item.type == "message" and not reply.content and any(p.type == "refusal" for p in item.content):
                raise ProviderError(f"{self.label} declined this request.")
        if final.usage:
            reply.input_tokens, reply.output_tokens = final.usage.input_tokens or 0, final.usage.output_tokens or 0
        reply.raw = [i.to_dict() for i in final.output]
        return timer.fill(reply)

    async def _start(self, kwargs: dict, think: str):
        """Ask for as little thinking as this model allows: some can stop, some only think less, some never do."""
        model = kwargs["model"]
        ladder: list[str | None] = ["none", "low", None] if think in ("off", "", None) else ["low" if think == "low" else "high", None]
        known = self.effort.get(model, ladder[0])
        steps = ladder[ladder.index(known):] if known in ladder else ladder
        for effort in steps:
            try:
                stream = await self.client.responses.create(**kwargs, **({"reasoning": {"effort": effort}} if effort else {}))
            except openai.BadRequestError as e:
                if effort is None or not any(w in str(e).lower() for w in ("reasoning", "effort")):
                    raise
                continue
            if think in ("off", "", None):
                self.effort[model] = effort
            return stream


def to_items(messages: list[Message]) -> tuple[str, list[dict]]:
    """The system text, and the conversation as Responses input items."""
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    out: list[dict] = []
    for m in messages:
        if m.role == "system":
            continue
        if m.role == "assistant" and m.raw is not None and m.raw_provider == PROVIDER:
            out += m.raw
        elif m.role == "assistant":
            if m.content:
                out.append({"role": "assistant", "content": m.content})
            out += [{"type": "function_call", "call_id": tc.id, "name": tc.name, "arguments": json.dumps(tc.arguments)} for tc in m.tool_calls]
        elif m.role == "tool":
            out.append({"type": "function_call_output", "call_id": m.tool_call_id or "", "output": m.content or "(no output)"})
        elif m.images:
            parts: list[dict] = [{"type": "input_text", "text": m.content}] if m.content else []
            parts += [{"type": "input_image", "detail": "auto", "image_url": f"data:{image_mime(i)};base64,{b64(i)}"} for i in m.images]
            out.append({"role": "user", "content": parts})
        else:
            out.append({"role": "user", "content": m.content})
    return system, out
