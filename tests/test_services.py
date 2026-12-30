"""What differs between the hosted services: each one's model connection, against mocked HTTP (no keys, no cost)."""

import asyncio
import json

import httpx
import httpx2          # the OpenAI SDK's own HTTP library
import openai
import pytest

from mindspace import llm, services
from mindspace.config import settings
from mindspace.llm import Message, ProviderError, ToolSpec
from mindspace.llm.openai_compat import OpenAICompat, chat_models, thinking_args
from mindspace.llm.openai_responses import OpenAIResponses, to_items

TOOLS = [ToolSpec("open_app", "Open an app", {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]})]
ASK = [Message("system", "be brief"), Message("user", "open notes")]
URL = {pid: s.get("base_url", "") for pid, s in services.SERVICES.items()}


def run(coro):
    return asyncio.run(coro)


def sse(events, done=True):
    body = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + ("data: [DONE]\n\n" if done else "")
    return httpx.Response(200, content=body.encode(), headers={"content-type": "text/event-stream"})


def chunk(delta, **more):
    return {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "m", "choices": [{"index": 0, "delta": delta, "finish_reason": None}], **more}


def call(id_="c1", args='{"name": "Notes"}', index=0, **extra):
    return {"index": index, "id": id_, "type": "function", "function": {"name": "open_app", "arguments": args}, **extra}


def refuse(message):
    return httpx.Response(400, json={"error": {"message": message, "type": "invalid_request_error"}})


def connect(p, handler):
    """Point a connection at `handler`; returns the request bodies it's sent."""
    seen = []

    def record(req):
        seen.append(json.loads(req.content) if req.content else {"path": req.url.path})
        return handler(seen[-1], req)

    p.client = openai.AsyncOpenAI(base_url=str(p.client.base_url), api_key="k", max_retries=0,
                                  http_client=httpx.AsyncClient(transport=httpx.MockTransport(record)))
    return seen


def replayed(reply):
    """The next request in the same tool conversation."""
    return [*ASK, Message("assistant", reply.content, tool_calls=reply.tool_calls, raw=reply.raw, raw_provider=reply.raw_provider),
            Message("tool", "Opened.", tool_call_id=reply.tool_calls[0].id, name="open_app")]


# ── the catalogue ────────────────────────────────────────────────────────────────────────────
def test_every_service_says_what_it_can_do_and_where_to_get_a_key():
    for pid, s in services.SERVICES.items():
        assert s["key_url"].startswith("https://"), pid
        assert s.get("think") or s.get("listen"), pid
        assert s["kind"] != "openai" or s["base_url"].startswith("https://"), pid
        assert not services.is_local(s), pid


def test_settings_hold_only_what_the_user_can_change():
    for conf in services.default_providers().values():
        assert set(conf) <= {"kind", "label", "base_url", "num_ctx"}


def test_a_service_the_user_added_can_think_and_listen():
    mine = services.info("mine", {"kind": "openai", "label": "Mine", "base_url": "https://api.example.com/v1"})
    assert mine["custom"] and mine["can_think"] and mine["can_listen"] and not mine["can_speak"] and not mine["local"]
    assert services.info("ollama", settings["providers"]["ollama"])["local"]


def test_a_speech_service_cannot_be_the_model():
    with pytest.raises(ProviderError, match="can't think"):
        llm.get("deepgram")


@pytest.mark.parametrize("p", [OpenAICompat(URL["kimi"], None, "Kimi", needs_key=True), OpenAIResponses(None)])
def test_no_key_says_so_before_calling_anyone(p):
    seen = connect(p, lambda *_: httpx.Response(500))
    with pytest.raises(ProviderError, match="needs an API key"):
        run(p.chat("m", ASK))
    assert not seen


# ── OpenAI-compatible services ───────────────────────────────────────────────────────────────
@pytest.mark.parametrize("pid, off, high", [
    ("kimi", {"reasoning_effort": "low"}, {"reasoning_effort": "high"}),
    ("gemini", {"reasoning_effort": "minimal"}, {"reasoning_effort": "high"}),
    ("deepseek", {"thinking": {"type": "disabled"}}, {"thinking": {"type": "enabled"}, "reasoning_effort": "high"}),
    ("qwen", {"enable_thinking": False}, {"enable_thinking": True}),
    ("openrouter", {"reasoning": {"effort": "none"}}, {"reasoning": {"effort": "high"}}),
    ("groq", {}, {}),
])
def test_each_service_is_asked_for_less_thinking_its_own_way(pid, off, high):
    p = OpenAICompat(URL[pid], "k")
    seen = connect(p, lambda *_: sse([chunk({"content": "ok"})]))
    run(p.chat("m", ASK, think="off", max_tokens=1024))
    run(p.chat("m", ASK, think="high", max_tokens=1024))
    knobs = ("reasoning_effort", "thinking", "enable_thinking", "reasoning")
    assert [{k: b[k] for k in knobs if k in b} for b in seen] == [off, high]
    assert all("temperature" not in b for b in seen)
    if pid in ("kimi", "gemini"):
        assert seen[0]["max_tokens"] >= 16000          # they think even when asked not to, inside the same limit


@pytest.mark.parametrize("pid", ["kimi", "deepseek"])
def test_reasoning_goes_back_with_the_tool_call(pid):
    p = OpenAICompat(URL[pid], "k")
    seen = connect(p, lambda *_: sse([chunk({"reasoning_content": "They want "}), chunk({"reasoning_content": "Notes."}), chunk({"tool_calls": [call()]})]))
    r = run(p.chat("m", ASK, TOOLS))
    assert r.thinking == "They want Notes." and r.tool_calls[0].arguments == {"name": "Notes"}
    run(p.chat("m", replayed(r), TOOLS))
    sent = seen[1]["messages"][2]
    assert sent["reasoning_content"] == "They want Notes." and sent["tool_calls"][0]["id"] == "c1"
    assert seen[1]["messages"][3]["tool_call_id"] == "c1"


def test_gemini_gets_its_signature_back():
    sig = {"extra_content": {"google": {"thought_signature": "abc"}}}
    p = OpenAICompat(URL["gemini"], "k")
    seen = connect(p, lambda *_: sse([chunk({"tool_calls": [call(**sig)]})]))
    r = run(p.chat("m", ASK, TOOLS))
    run(p.chat("m", replayed(r), TOOLS))
    assert seen[1]["messages"][2]["tool_calls"][0]["extra_content"] == sig["extra_content"]


def test_two_whole_calls_with_the_same_number_stay_two():
    p = OpenAICompat(URL["gemini"], "k")
    connect(p, lambda *_: sse([chunk({"tool_calls": [call("a")]}), chunk({"tool_calls": [call("b", '{"name": "Mail"}')]})]))
    r = run(p.chat("m", ASK, TOOLS))
    assert [(t.id, t.arguments["name"]) for t in r.tool_calls] == [("a", "Notes"), ("b", "Mail")]


def test_openrouter_details_go_back_in_order():
    p = OpenAICompat(URL["openrouter"], "k")
    seen = connect(p, lambda *_: sse([chunk({"reasoning_details": [{"type": "reasoning.text", "text": "a"}]}),
                                      chunk({"reasoning_details": [{"type": "reasoning.encrypted", "data": "b"}], "tool_calls": [call()]})]))
    r = run(p.chat("m", ASK, TOOLS))
    run(p.chat("m", replayed(r), TOOLS))
    assert [d["type"] for d in seen[1]["messages"][2]["reasoning_details"]] == ["reasoning.text", "reasoning.encrypted"]


def test_one_services_notes_never_go_to_another():
    kimi, groq = OpenAICompat(URL["kimi"], "k"), OpenAICompat(URL["groq"], "k")
    connect(kimi, lambda *_: sse([chunk({"reasoning_content": "private"}), chunk({"tool_calls": [call()]})]))
    seen = connect(groq, lambda *_: sse([chunk({"content": "ok"})]))
    run(groq.chat("m", replayed(run(kimi.chat("m", ASK, TOOLS))), TOOLS))
    assert "private" not in json.dumps(seen) and seen[0]["messages"][2]["tool_calls"][0]["id"] == "c1"


def test_an_option_the_server_turns_down_is_left_out_and_remembered():
    def picky(body, _req):
        if body.get("reasoning_effort") == "minimal":
            return refuse("reasoning_effort 'minimal' is not supported by this model")
        if "max_tokens" in body:
            return refuse("Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens' instead.")
        return sse([chunk({"content": "ok"})])

    p = OpenAICompat(URL["gemini"], "k")
    seen = connect(p, picky)
    assert run(p.chat("m", ASK)).content == "ok"
    assert seen[-1]["reasoning_effort"] == "low" and seen[-1]["max_completion_tokens"] >= 16000
    tries = len(seen)
    run(p.chat("m", ASK))
    assert len(seen) == tries + 1                      # straight to what worked last time


def test_an_error_about_something_else_is_reported_once():
    p = OpenAICompat(URL["kimi"], "k", "Kimi")
    seen = connect(p, lambda *_: refuse("This account is not active."))
    with pytest.raises(ProviderError, match="Kimi: .*not active"):
        run(p.chat("m", ASK))
    assert len(seen) == 1


@pytest.mark.parametrize("status, words", [(401, "didn't accept the API key"), (429, "reached a limit")])
def test_errors_say_what_to_do(status, words):
    p = OpenAICompat(URL["kimi"], "k", "Kimi")
    connect(p, lambda *_: httpx.Response(status, json={"error": {"message": "no"}}))
    with pytest.raises(ProviderError, match=words):
        run(p.chat("m", ASK))


def test_the_model_list_shows_only_models_that_can_work_here():
    assert chat_models(["qwen4-max", "text-embedding-3", "whisper-large-v3", "gpt-realtime-2.1", "x:batch"]) == ["qwen4-max"]
    p = OpenAICompat(URL["openrouter"], "k")
    connect(p, lambda *_: httpx.Response(200, json={"object": "list", "data": [
        {"id": "models/a", "object": "model", "supported_parameters": ["tools"]}, {"id": "b", "object": "model", "supported_parameters": ["seed"]},
        {"id": "c", "object": "model"}]}))
    assert run(p.models()) == ["a", "c"]


def test_suggested_models_when_a_service_has_no_list():
    p = OpenAICompat("https://api.example.com/v1", "k", suggested=["one"])
    connect(p, lambda *_: httpx.Response(404, json={"error": {"message": "not found"}}))
    assert run(p.models()) == ["one"]


def test_an_unknown_service_gets_no_special_options():
    assert thinking_args("api.example.com", "off") == ({}, 0)


# ── OpenAI, through the Responses API ────────────────────────────────────────────────────────
REASONING = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "zzz"}
FUNCTION = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "open_app", "arguments": '{"name": "Notes"}', "status": "completed"}


def response(status, output):
    return {"id": "resp_1", "object": "response", "created_at": 0, "model": "m", "status": status, "output": output, "parallel_tool_calls": True,
            "tool_choice": "auto", "tools": [], "usage": {"input_tokens": 40, "output_tokens": 9, "total_tokens": 49,
                                                          "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}}


def finished(output, status="completed"):
    return sse([{"type": "response.output_text.delta", "sequence_number": 1, "item_id": "m1", "output_index": 0, "content_index": 0, "delta": "Sure", "logprobs": []},
                {"type": f"response.{status}", "sequence_number": 2, "response": response(status, output)}], done=False)


def test_openai_uses_tools_and_gets_its_own_items_back():
    p = OpenAIResponses("k")
    seen = connect(p, lambda *_: finished([REASONING, FUNCTION]))
    r = run(p.chat("gpt-6.1-terra", ASK, TOOLS))
    assert r.content == "Sure" and (r.input_tokens, r.output_tokens) == (40, 9)
    assert r.tool_calls[0].id == "call_1" and r.tool_calls[0].arguments == {"name": "Notes"}
    first = seen[0]
    assert first["store"] is False and first["instructions"] == "be brief" and "temperature" not in first
    assert first["tools"][0]["name"] == "open_app" and first["tools"][0]["strict"] is False
    assert first["reasoning"] == {"effort": "none"} and first["max_output_tokens"] >= 16000
    run(p.chat("gpt-6.1-terra", replayed(r), TOOLS))
    items = seen[1]["input"]
    assert items[1]["encrypted_content"] == "zzz" and items[2]["call_id"] == "call_1"
    assert items[3] == {"type": "function_call_output", "call_id": "call_1", "output": "Opened."}


def test_openai_models_that_always_think_are_asked_to_think_less():
    p = OpenAIResponses("k")
    seen = connect(p, lambda b, _: refuse("Unsupported value: 'none' for reasoning.effort") if b.get("reasoning") == {"effort": "none"} else finished([]))
    run(p.chat("gpt-6.3-astra", ASK))
    run(p.chat("gpt-6.3-astra", ASK))
    assert [b["reasoning"]["effort"] for b in seen] == ["none", "low", "low"]


def test_openai_never_runs_a_tool_call_that_was_cut_off():
    p = OpenAIResponses("k")
    connect(p, lambda *_: finished([FUNCTION], "incomplete"))
    with pytest.raises(ProviderError, match="cut off"):
        run(p.chat("m", ASK, TOOLS))


def test_openai_reads_screenshots_and_other_models_turns():
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
    system, items = to_items([Message("system", "s"), Message("user", "look", images=[png]),
                              Message("assistant", "Hello", raw=[{"role": "assistant"}], raw_provider="anthropic")])
    assert system == "s" and items[0]["content"][1]["type"] == "input_image"
    assert items[0]["content"][1]["image_url"].startswith("data:image/png;base64,") and items[1] == {"role": "assistant", "content": "Hello"}


# ── services on this Mac ─────────────────────────────────────────────────────────────────────
def off(req):
    raise httpx.ConnectError("refused", request=req)


def test_ollama_that_is_off_says_so():
    o = llm.Ollama()
    o._client = lambda: httpx.AsyncClient(base_url="http://x", transport=httpx.MockTransport(off))
    for ask in (lambda: o.models(), lambda: o.chat("m", ASK)):
        with pytest.raises(ProviderError, match="Ollama isn't running"):
            run(ask())
    o._caps["m"] = set()
    with pytest.raises(ProviderError, match="Ollama isn't running"):
        run(o.chat("m", ASK))


@pytest.mark.parametrize("url, words", [("http://127.0.0.1:1234/v1", "Is it running"), ("https://api.example.com/v1", "Check your connection")])
def test_unreachable_services_get_the_right_advice(url, words):
    p = OpenAICompat(url, "k", "This one")
    p.client = openai.AsyncOpenAI(base_url=url, api_key="k", max_retries=0, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(off2)))
    with pytest.raises(ProviderError, match=f"Couldn't reach This one. {words}"):
        run(p.chat("m", ASK))


def off2(req):
    raise httpx2.ConnectError("refused", request=req)
