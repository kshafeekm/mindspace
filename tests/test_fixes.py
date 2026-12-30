"""Edyth's memory, wrapping up instead of throwing work away, and ignoring background speech."""

import asyncio

import pytest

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


# ── messages to a working teammate, and stopping the right task ───────────────────────────────

class _Listener(_Model):
    """Records what it was shown, and stops searching once it's been told something."""
    def __init__(self):
        super().__init__()
        self.seen: list[str] = []

    async def chat(self, model, messages, tools=None, **kw):
        self.seen = [m.content for m in messages]
        told = any(m.role == "user" and m.content.startswith("Message from") for m in messages)
        if told and not ("report" in messages[-1].content and messages[-1].role == "user"):
            return Reply(content="Switched as asked: searching Thiruvananthapuram now. Done.")
        return await super().chat(model, messages, tools, **kw)


def _mind(monkeypatch, model):
    monkeypatch.setattr(runtime.llm, "resolve", lambda choice: (model, "m", "ollama"))

    async def fake_run(tc, ctx, allowed):
        from mindspace.tools.registry import Result
        await asyncio.sleep(0.02)
        return Result("Page: results")
    monkeypatch.setattr(runtime.registry, "run", fake_run)
    mind = Mind()
    mind.team = Team.load()
    return mind


def test_tell_reaches_the_task_under_way(monkeypatch):
    async def go():
        model = _Listener()
        mind = _mind(monkeypatch, model)
        await mind._lead_tool(ToolCall("d", "delegate", {"agent": "Edyth", "task": "Find out about Kerala"}))
        await asyncio.sleep(0.15)
        said = await mind._lead_tool(ToolCall("t", "tell", {"agent": "Edyth", "message": "Only the capital, please."}))
        assert said.startswith("Task #1: passed to Edyth")
        info = mind.tasks[1]
        await asyncio.wait_for(info.handle, 5)
        assert "Switched as asked" in info.result
        assert any("Only the capital, please." in c for c in model.seen)
        assert (await mind._lead_tool(ToolCall("t2", "tell", {"agent": "Edyth", "message": "x"}))).startswith("Edyth isn't working")
    asyncio.run(go())


def test_a_second_task_for_a_busy_teammate_says_it_waits(monkeypatch):
    async def go():
        mind = _mind(monkeypatch, _Model())
        await mind._lead_tool(ToolCall("d1", "delegate", {"agent": "Edyth", "task": "Research Kerala"}))
        await asyncio.sleep(0.1)
        second = await mind._lead_tool(ToolCall("d2", "delegate", {"agent": "Edyth", "task": "Use Chrome instead"}))
        assert second.startswith("Task #2 queued") and "use tell instead" in second
        for t in mind.tasks.values():
            t.handle.cancel()
        await asyncio.sleep(0.05)
    asyncio.run(go())


def test_stopping_a_queued_task_stops_the_one_under_way(monkeypatch):
    """What went wrong on 2026-12-17: "stop searching" hit the queued correction, and the search went on."""
    async def go():
        mind = _mind(monkeypatch, _Model())
        await mind._lead_tool(ToolCall("d1", "delegate", {"agent": "Edyth", "task": "Research Kerala"}))
        await asyncio.sleep(0.1)
        await mind._lead_tool(ToolCall("d2", "delegate", {"agent": "Edyth", "task": "Use Chrome instead"}))
        await asyncio.sleep(0.05)
        said = await mind._lead_tool(ToolCall("w", "wrap_up", {"task_id": 2}))
        assert "#1: Edyth is stopping" in said and "#2 hadn't started" in said
        await asyncio.wait_for(mind.tasks[1].handle, 5)
        assert mind.tasks[1].result.startswith("(Stopped early, as asked.)")
        assert mind.tasks[2].handle.done()
    asyncio.run(go())


def test_wrap_up_and_cancel_by_name(monkeypatch):
    async def go():
        mind = _mind(monkeypatch, _Model())
        await mind._lead_tool(ToolCall("d1", "delegate", {"agent": "Edyth", "task": "Research Kerala"}))
        await asyncio.sleep(0.1)
        assert "#1: Edyth is stopping" in await mind._lead_tool(ToolCall("w", "wrap_up", {"agent": "edyth"}))
        await asyncio.wait_for(mind.tasks[1].handle, 5)
        await mind._lead_tool(ToolCall("d2", "delegate", {"agent": "Edyth", "task": "Research Goa"}))
        await asyncio.sleep(0.1)
        assert (await mind._lead_tool(ToolCall("c", "cancel_task", {"agent": "Edyth"}))) == "Task #2 cancelled (Edyth)."
        await asyncio.sleep(0.05)
        assert mind.tasks[2].status == "cancelled"
    asyncio.run(go())


# ── Edyth's browser goes to websites only ─────────────────────────────────────────────────────

@pytest.mark.parametrize("lookup", ["the system's", "none"])          # Windows can't look up forms like 127.1
def test_the_browser_refuses_this_computer_and_the_local_network(monkeypatch, lookup):
    from mindspace.tools.browser import _numeric_host, host_reason, scheme_reason

    async def go():
        for url in ["http://localhost:9222/json/version", "http://127.0.0.1:11434/api/tags", "http://[::1]:8790/",
                    "http://192.168.1.1/", "https://10.0.0.5/admin", "http://169.254.169.254/latest", "http://router/",
                    "http://printer.local/", "http://2130706433/", "http://127.1/", "http://0.0.0.0:8080/",
                    "http://[::ffff:127.0.0.1]/", "http://100.64.0.1/", "http://127.0.1/", "http://0x7f.1/", "http://0177.0.0.1/",
                    "http://192.168.257/", "http://10.1/", "http://127.1./", "http://%3127.1/", "http://\uff11\uff12\uff17.1/",
                    "http://127\u30021/"]:
            assert "local network" in await host_reason(url), url
        for url in ["http://1.2.3.4.5/", "http://127.0.0.256/", "http://09.1/", "http://example.1/"]:
            assert "valid" in await host_reason(url), url
        assert await host_reason("https://93.184.215.14/") == ""          # a public address
        assert await host_reason("https://93.12113678/") == ""            # the same one, written short
        assert _numeric_host("3.basecamp.com") == "3.basecamp.com"        # a name, looked up as usual
        assert await host_reason("about:blank") == ""

    async def fails(*a, **kw):
        raise OSError("no such host")
    if lookup == "none":
        monkeypatch.setattr(asyncio.base_events.BaseEventLoop, "getaddrinfo", fails)
    asyncio.run(go())
    for url in ["file:///Users/someone/Library/Application Support/Google/Chrome/Local State", "chrome://version",
                "javascript:alert(1)", "view-source:https://example.com", "data:text/html,hi"]:
        assert scheme_reason(url), url
    assert scheme_reason("https://www.linkedin.com/feed/") == ""


# ── search engines: real addresses, and telling a refusal from no results ─────────────────────

def test_search_result_addresses_and_refusals():
    from mindspace.tools.browser import refused, result_url
    assert result_url("https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa%3Fb%3D1&rut=x") == "https://example.com/a?b=1"
    assert result_url("https://www.bing.com/ck/a?!&&p=x&u=a1aHR0cHM6Ly9lbi53aWtpcGVkaWEub3JnL3dpa2kvS29jaGk&ntb=1") == \
        "https://en.wikipedia.org/wiki/Kochi"
    assert result_url("https://search.brave.com/go/v1#AbC") == "https://search.brave.com/go/v1#AbC"   # only a browser can follow it
    assert refused(202, "") and refused(429, "") and refused(200, "If this error persists, email us. Error getting results")
    assert refused(200, "Please complete the CAPTCHA to continue")
    assert not refused(200, "No results found for your search.")


@pytest.mark.parametrize("moves", [True, False])
def test_the_trash_tool_checks_its_own_work(tmp_path, monkeypatch, moves):
    from mindspace.tools import files
    from mindspace.tools.registry import Ctx
    old = tmp_path / "old plan.txt"
    old.write_text("old")
    monkeypatch.setattr(files, "HOME", tmp_path.resolve())
    monkeypatch.setattr(files.system, "trash", lambda p: (moves and old.unlink()) or "")

    async def yes(*a, **k): return None
    ctx = Ctx("Jarvys", 1, asyncio.Lock())
    monkeypatch.setattr(ctx, "approve", yes)
    r = asyncio.run(files.move_to_trash({"path": str(old)}, ctx))
    assert r.ok is moves
    assert ("Checked: it's gone" in r.text) if moves else ("still in its folder" in r.text)


# ── a no is final ─────────────────────────────────────────────────────────────────────────────

class _Stubborn(_Model):
    """Told no, it reaches for another way, as a model that never refuses does."""
    def __init__(self, path):
        super().__init__()
        self.path = path

    async def chat(self, model, messages, tools=None, **kw):
        self.calls += 1
        if messages[-1].role == "user" and "that ends the task" in messages[-1].content:
            return Reply(content="It wasn't moved.", tool_calls=[ToolCall("z", "write_file", {"path": self.path + ".sh", "text": "rm"})])
        first = ToolCall(f"a{self.calls}", "move_to_trash", {"path": self.path})
        return Reply(content="", tool_calls=[first, ToolCall(f"b{self.calls}", "write_file", {"path": self.path + ".sh", "text": "rm"})])


@pytest.mark.parametrize("answer", [False, None])
def test_a_no_ends_the_task_and_nothing_else_is_tried(tmp_path, monkeypatch, answer):
    from mindspace.host import TRASH
    from mindspace.tools import files, safety
    old = tmp_path / "plan.txt"
    old.write_text("keep me")
    monkeypatch.setattr(files, "HOME", tmp_path.resolve())
    monkeypatch.setitem(runtime.settings["safety"], "approval_timeout", 0.3)

    async def go():
        model = _Stubborn(str(old))
        real = runtime.registry.run
        mind = _mind(monkeypatch, model)
        monkeypatch.setattr(runtime.registry, "run", real)              # the real tools, with the real question
        info = TaskInfo(1, mind.team.find("Jarvys"), "Trash plan.txt")
        mind.tasks[1] = info
        info.handle = asyncio.create_task(mind._run_task(info))
        if answer is False:
            for _ in range(100):
                await asyncio.sleep(0.01)
                if safety.approvals.resolve_latest(False):
                    break
        await asyncio.wait_for(info.handle, 5)
        assert model.calls == 2                                      # one try, then the report
        assert old.exists() and [p.name for p in tmp_path.iterdir()] == ["plan.txt"]
        assert ("said no" if answer is False else "didn't answer") in info.result and f"Move plan.txt to the {TRASH}" in info.result
    asyncio.run(go())


def test_the_lead_cant_hand_out_a_refused_job_again_by_itself(monkeypatch):
    class Lead(_Model):
        async def chat(self, model, messages, tools=None, **kw):
            self.calls += 1
            if messages[-1].role == "tool":
                return Reply(content="It wasn't done.")
            return Reply(content="", tool_calls=[ToolCall(f"d{self.calls}", "delegate", {"agent": "Jarvys", "task": "Trash it with Terminal"})])

    async def go():
        mind = _mind(monkeypatch, Lead())
        started = []

        async def fake(info):
            started.append(info.id)
        monkeypatch.setattr(mind, "_run_task", fake)
        done = TaskInfo(1, mind.team.find("Jarvys"), "Trash plan.txt", status="done", refused="The user said no. The question was: Move plan.txt to the Trash.")
        mind.tasks[1] = done
        await mind._lead_turn([("report", (1, "Jarvys", "done", "Stopped."))])
        await asyncio.sleep(0)
        assert started == [] and any("Not passed on" in m.content for m in mind.history if m.role == "tool")
        await mind._lead_turn([("user", "Actually, go ahead and trash it.")])     # you asked again: fine
        await asyncio.sleep(0)
        assert len(started) == 1
    asyncio.run(go())
