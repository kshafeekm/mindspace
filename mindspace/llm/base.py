"""One way to talk to any model: messages, tools and images in, text and tool calls out.

Each provider (Ollama, OpenAI-compatible APIs, Anthropic) converts these to and from its own format,
so the agents never care which model they're running on.
"""

from __future__ import annotations

import base64
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal, Protocol

Role = Literal["system", "user", "assistant", "tool"]
OnText = Callable[[str], Awaitable[None] | None]


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class Message:
    role: Role
    content: str = ""
    images: list[bytes] = field(default_factory=list)       # JPEG/PNG bytes, on user messages
    tool_calls: list[ToolCall] = field(default_factory=list)  # on assistant messages
    tool_call_id: str | None = None                          # on tool results
    name: str | None = None                                  # the tool's name, on tool results
    # A provider's own copy of an assistant turn (e.g. Claude's content blocks, thinking included),
    # sent back unchanged to the same provider. Others ignore it and use the fields above.
    raw: list | None = None
    raw_provider: str | None = None
    raw_stale: bool = False      # earlier messages have changed since, so part of it no longer counts


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict   # JSON Schema for the arguments


@dataclass
class Reply:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    thinking: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    ms: int = 0               # wall time for the whole call
    first_token_ms: int = 0   # time to the first text or tool call
    raw: list | None = None   # see Message.raw
    raw_provider: str | None = None


class Provider(Protocol):
    async def chat(self, model: str, messages: list[Message], tools: list[ToolSpec] | None = None, *,
                   think: str = "off", on_text: OnText | None = None, temperature: float | None = None,
                   max_tokens: int = 4096) -> Reply: ...

    async def models(self) -> list[str]: ...


class ProviderError(RuntimeError):
    pass


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def image_mime(data: bytes) -> str:
    return "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"


class Timer:
    """Wall time and time-to-first-output for one call."""

    def __init__(self) -> None:
        self.start = time.perf_counter()
        self.first: float | None = None

    def mark(self) -> None:
        if self.first is None:
            self.first = time.perf_counter()

    def fill(self, reply: Reply) -> Reply:
        now = time.perf_counter()
        reply.ms = round((now - self.start) * 1000)
        reply.first_token_ms = round(((self.first or now) - self.start) * 1000)
        return reply


async def emit(on_text: OnText | None, text: str) -> None:
    if on_text and text:
        r = on_text(text)
        if r is not None:
            await r
