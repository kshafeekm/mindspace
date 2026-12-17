"""Edyth's memory, wrapping up instead of throwing work away, and ignoring background speech."""

import asyncio

from mindspace.agents import runtime
from mindspace.agents.runtime import Mind, TaskInfo, _compact, _over
from mindspace.agents.team import Team
from mindspace.llm import Message, ToolCall
from mindspace.llm.base import Reply
from mindspace.voice.engine import noise_reason


def test_background_speech_in_another_script_is_ignored():
    assert noise_reason("근데 요즘은 어 음 아니 없나", "en") == "not en"
    assert noise_reason("बा अक्षर का स्टिच ऑफ opiniin स्टिच ऑफ", "en") == "not en"
    assert noise_reason("Can you ask Edyth what she knows about Kerala?", "en") == ""
    assert noise_reason("Tell me about Thiruvananthapuram, the capital", "en") == ""
    assert noise_reason("[music]", "en") == "no words" and noise_reason("(silence)", "") == "no words"
    assert noise_reason("근데 요즘은", "") == ""          # no language set: accept anything
    echo = "Follow these specific instructions for formatting the answer:Only output the transcription, with no newlines."
    assert noise_reason(echo, "en") == noise_reason(echo, "") == "the speech model's own instructions"


def _history(n_tools=4, size=5000):
    msgs = [Message("system", "s"), Message("user", "task")]
    for i in range(n_tools):
        msgs.append(Message("assistant", f"note {i}", tool_calls=[ToolCall(f"c{i}", "web_open", {})]))
        msgs.append(Message("tool", f"Page {i}: " + "x" * size, tool_call_id=f"c{i}", name="web_open"))
    msgs.append(Message("user", "Screenshot from the action above:", images=[b"old"]))
    msgs.append(Message("user", "Screenshot from the action above:", images=[b"new"]))
    return msgs


def test_older_results_are_shortened_all_at_once_and_notes_kept():
    msgs = _history()
    saved = _compact(msgs)
    tools = [m for m in msgs if m.role == "tool"]
    assert saved > 8000                                                        # two 5,000-character pages down to about 550 each
    assert all("older result shortened" in m.content and m.content.startswith(f"Page {i}:") for i, m in enumerate(tools[:2]))
    assert all(len(m.content) > 5000 for m in tools[2:])                      # the latest two stay whole
    assert [m.content for m in msgs if m.role == "assistant"] == [f"note {i}" for i in range(4)]   # notes untouched
    assert [bool(m.images) for m in msgs if m.role == "user"][1:] == [False, True]
    assert _compact(msgs) == 0                                                # nothing more to do: cache stays valid


def test_shortening_starts_past_55_percent_of_the_context():
    assert not _over(17000, [], 32768) and _over(19000, [], 32768)


class _Model:
    """Plays Edyth: keeps searching until asked to report, then reports."""
    def __init__(self):
        self.calls = 0

    async def chat(self, model, messages, tools=None, **kw):
        self.calls += 1
        if "report" in messages[-1].content and messages[-1].role == "user":
            return Reply(content="Kerala's capital is Thiruvananthapuram. I didn't get to the food.")
        await asyncio.sleep(0.05)
        return Reply(content="Noted: capital is Thiruvananthapuram.",
                     tool_calls=[ToolCall(f"t{self.calls}", "web_search", {"query": "Kerala"})], input_tokens=1000)


def test_wrap_up_reports_what_was_found(monkeypatch):
    async def go():
        model = _Model()
        monkeypatch.setattr(runtime.llm, "resolve", lambda choice: (model, "m", "ollama"))

        async def fake_run(tc, ctx, allowed):
            from mindspace.tools.registry import Result
            return Result("Page: results")
        monkeypatch.setattr(runtime.registry, "run", fake_run)
        mind = Mind()
        mind.team = Team.load()
        edyth = mind.team.find("Edyth")
        info = TaskInfo(1, edyth, "Find out about Kerala")
        mind.tasks[1] = info
        info.handle = asyncio.create_task(mind._run_task(info))
        await asyncio.sleep(0.2)
        result = await mind._lead_tool(ToolCall("w", "wrap_up", {"task_id": 1}))
        assert result.startswith("Task #1") and info.status == "wrapping"
        await asyncio.wait_for(info.handle, 5)
        assert info.status == "done"
        assert info.result.startswith("(Stopped early, as asked.)") and "Thiruvananthapuram" in info.result
        kind, (tid, who, status, report) = await mind.inbox.get()
        assert (kind, tid, who, status) == ("report", 1, "Edyth", "done")
    asyncio.run(go())
