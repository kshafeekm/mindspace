"""The three model adapters, against mocked HTTP (no real servers, no keys, no cost)."""

import asyncio
import json

import httpx
import openai

from mindspace.llm import Message, ToolCall, ToolSpec
from mindspace.llm.anthropic_api import AnthropicAPI, to_anthropic
from mindspace.llm.ollama import Ollama, to_ollama
from mindspace.llm.openai_compat import OpenAICompat, to_openai

TOOLS = [ToolSpec("open_app", "Open an app", {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]})]
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


def run(coro):
    return asyncio.run(coro)


# ── Ollama ───────────────────────────────────────────────────────────────────────────────
def test_ollama_stream_with_tool_call():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion", "tools", "thinking", "vision"]})
        seen.update(json.loads(req.content))
        lines = [{"message": {"content": "Open"}, "done": False},
                 {"message": {"content": "ing."}, "done": False},
                 {"message": {"content": "", "tool_calls": [{"function": {"name": "open_app", "arguments": {"name": "Notes"}}}]},
                  "done": True, "prompt_eval_count": 50, "eval_count": 7}]
        return httpx.Response(200, content="\n".join(json.dumps(x) for x in lines).encode())

    o = Ollama()
    o._client = lambda: httpx.AsyncClient(base_url="http://x", transport=httpx.MockTransport(handler))
    chunks = []

    async def on_text(t):
        chunks.append(t)

    r = run(o.chat("qwen", [Message("system", "s"), Message("user", "open notes")], TOOLS, think="off", on_text=on_text))
    assert r.content == "Opening." and chunks == ["Open", "ing."]
    assert r.tool_calls[0].name == "open_app" and r.tool_calls[0].arguments == {"name": "Notes"}
    assert r.input_tokens == 50 and r.output_tokens == 7
    assert seen["think"] is False and seen["options"]["num_ctx"] == 32768 and seen["tools"][0]["function"]["name"] == "open_app"


def test_ollama_skips_tools_and_think_when_unsupported():
    seen = {}

    def handler(req):
        if req.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion"]})
        seen.update(json.loads(req.content))
        return httpx.Response(200, content=json.dumps({"message": {"content": "hi"}, "done": True}).encode())

    o = Ollama()
    o._client = lambda: httpx.AsyncClient(base_url="http://x", transport=httpx.MockTransport(handler))
    run(o.chat("tiny", [Message("user", "hi")], TOOLS, think="high"))
    assert "tools" not in seen and "think" not in seen


def test_to_ollama_roundtrip_shapes():
    msgs = to_ollama([Message("user", "look", images=[PNG]),
                      Message("assistant", "", tool_calls=[ToolCall("c1", "open_app", {"name": "Notes"})]),
                      Message("tool", "Opened", tool_call_id="c1", name="open_app")])
    assert msgs[0]["images"] and msgs[1]["tool_calls"][0]["function"]["arguments"] == {"name": "Notes"}
    assert msgs[2]["role"] == "tool" and msgs[2]["tool_name"] == "open_app"


# ── OpenAI-compatible ────────────────────────────────────────────────────────────────────
def _sse(events):
    return ("".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n").encode()


def test_openai_stream_accumulates_tool_call_deltas():
    seen = {}

    def handler(req):
        seen.update(json.loads(req.content))
        base = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "m"}
        ev = [
            {**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": "Sure"}, "finish_reason": None}]},
            {**base, "choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "id": "call_1", "type": "function",
                                                                         "function": {"name": "open_app", "arguments": "{\"na"}}]}, "finish_reason": None}]},
            {**base, "choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "function": {"arguments": "me\": \"Notes\"}"}}]}, "finish_reason": "tool_calls"}]},
            {**base, "choices": [], "usage": {"prompt_tokens": 40, "completion_tokens": 9, "total_tokens": 49}},
        ]
        return httpx.Response(200, content=_sse(ev), headers={"content-type": "text/event-stream"})

    p = OpenAICompat("https://openrouter.example/v1", "k")
    p.client = openai.AsyncOpenAI(base_url=p.base_url, api_key="k", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    r = run(p.chat("some/model", [Message("system", "s"), Message("user", "open notes")], TOOLS))
    assert r.content == "Sure" and r.tool_calls[0].id == "call_1" and r.tool_calls[0].arguments == {"name": "Notes"}
    assert r.input_tokens == 40 and r.output_tokens == 9
    assert seen["stream"] is True and "max_tokens" in seen and "reasoning_effort" not in seen


def test_to_openai_images_and_tools():
    msgs = to_openai([Message("user", "what's this", images=[PNG]),
                      Message("assistant", "", tool_calls=[ToolCall("c1", "open_app", {"name": "Notes"})]),
                      Message("tool", "ok", tool_call_id="c1")])
    assert msgs[0]["content"][-1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert json.loads(msgs[1]["tool_calls"][0]["function"]["arguments"]) == {"name": "Notes"}
    assert msgs[2] == {"role": "tool", "tool_call_id": "c1", "content": "ok"}


# ── Anthropic ────────────────────────────────────────────────────────────────────────────
def _anthropic_sse(events):
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def test_anthropic_stream_tool_use_and_raw_blocks():
    seen = {}

    def handler(req):
        seen["url"] = str(req.url)
        seen["beta"] = req.headers.get("anthropic-beta", "")
        seen.update(json.loads(req.content))
        msg = {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5", "content": [],
               "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 30, "output_tokens": 1}}
        ev = [
            {"type": "message_start", "message": msg},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Opening Notes."}},
            {"type": "content_block_stop", "index": 0},
            {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "toolu_1", "name": "open_app", "input": {}}},
            {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": "{\"name\": \"Notes\"}"}},
            {"type": "content_block_stop", "index": 1},
            {"type": "message_delta", "delta": {"stop_reason": "tool_use", "stop_sequence": None}, "usage": {"output_tokens": 12}},
            {"type": "message_stop"},
        ]
        return httpx.Response(200, content=_anthropic_sse(ev), headers={"content-type": "text/event-stream"})

    import anthropic
    import httpx2   # the Anthropic SDK's own HTTP library

    def handler2(req):
        r = handler(req)
        return httpx2.Response(r.status_code, content=r.content, headers=r.headers)

    p = AnthropicAPI("sk-test")
    p.client = anthropic.AsyncAnthropic(api_key="sk-test", http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler2)))
    r = run(p.chat("claude-opus-5-5", [Message("system", "be brief"), Message("user", "open notes")], TOOLS, think="off"))
    assert r.content == "Opening Notes." and r.tool_calls[0].arguments == {"name": "Notes"} and r.tool_calls[0].id == "toolu_1"
    assert r.raw_provider == "anthropic" and r.raw[1]["type"] == "tool_use"
    assert seen["system"] == "be brief" and "temperature" not in seen
    assert seen["output_config"]["effort"] == "low"                       # thinking can't be off on Opus 5.5
    assert seen["tools"][0]["eager_input_streaming"] is True
    assert "server-side-fallback" in seen["beta"] and seen["fallbacks"] == "default"


def test_to_anthropic_merges_tool_results_and_images():
    raw = [{"type": "text", "text": "Looking."}, {"type": "tool_use", "id": "t1", "name": "look", "input": {}}]
    system, msgs = to_anthropic([
        Message("system", "sys"),
        Message("assistant", "Hello"),                                          # history may start with the AI
        Message("user", "go"),
        Message("assistant", "Looking.", tool_calls=[ToolCall("t1", "look", {})], raw=raw, raw_provider="anthropic"),
        Message("tool", "the window", tool_call_id="t1"),
        Message("user", "Screenshot:", images=[PNG]),
    ])
    assert system == "sys"
    assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant", "user"]
    assert msgs[3]["content"] is raw                                             # thinking/tool blocks go back unchanged
    last = msgs[4]["content"]
    assert [b["type"] for b in last] == ["tool_result", "image", "text"]


def test_claude_skips_thinking_from_a_conversation_that_was_shortened():
    import anthropic
    import httpx2
    seen = []

    def handler(req):
        seen.append((json.loads(req.content), req.headers.get("anthropic-beta", "")))
        if "thinking" not in seen[-1][0]:
            return httpx2.Response(400, json={"type": "error", "error": {"type": "invalid_request_error", "message":
                "messages.1.content.0: Invalid `signature` in `thinking` block. The block is bound to a different conversation. Remove the block."}})
        msg = {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6", "content": [],
               "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 30, "output_tokens": 1}}
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=_anthropic_sse([
            {"type": "message_start", "message": msg}, {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Done."}}, {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 2}}, {"type": "message_stop"}]))

    p = AnthropicAPI("sk-test")
    p.client = anthropic.AsyncAnthropic(api_key="sk-test", max_retries=0, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))
    raw = [{"type": "thinking", "thinking": "", "signature": "sig"}, {"type": "tool_use", "id": "t1", "name": "open_app", "input": {}}]
    history = [Message("user", "go"), Message("assistant", "", tool_calls=[ToolCall("t1", "open_app", {})], raw=raw, raw_provider="anthropic"),
               Message("tool", "(shortened)", tool_call_id="t1")]
    assert run(p.chat("claude-opus-5-6", history, TOOLS)).content == "Done."
    assert len(seen) == 2 and seen[1][0]["thinking"]["block_binding"] == {"prefix_mismatch_behavior": "drop_block"}
    assert "thinking-binding-controls" in seen[1][1] and "server-side-fallback" in seen[1][1]
    assert seen[1][0]["messages"][1]["content"] == raw          # a turn still in progress goes back whole
    run(p.chat("claude-opus-5-6", history, TOOLS))
    assert len(seen) == 3                                       # known now, so it isn't refused a second time


def test_claude_without_a_key_says_what_to_do(monkeypatch, tmp_path):
    import pytest

    from mindspace.llm import ProviderError
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    p = AnthropicAPI()
    for ask in (p.models(), p.chat("claude-opus-5-6", [Message("user", "hi")])):
        with pytest.raises(ProviderError, match="needs an API key|isn't set up"):
            run(ask)
