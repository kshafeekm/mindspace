"""The tools the AIs can use, grouped into skills you hand out in setup (an AI only sees the tools of
the skills its profile lists). Every call is checked against the tool's argument schema, logged as an
event, and run under the safety rules; tools that move the mouse or type share one lock, so only one
AI drives the screen at a time.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from .. import host
from ..events import bus
from ..llm import ToolCall, ToolSpec
from .safety import Blocked, Denied, approvals

# Skills: what an AI can be given in setup.
SKILLS = {
    "computer": f"Operate apps on the {host.COMPUTER}: read the screen, click, type, use menus and shortcuts, open apps",
    "browser": "Use its own web browser: open pages, read them, click links, fill in forms",
    "files": "Find, read and write files in your home folder",
    "organizer": "Calendar, reminders, notes, and drafting emails",
    "shell": "Run terminal commands (each one needs your OK)",
}


@dataclass
class Result:
    text: str
    image: bytes | None = None      # a screenshot to show the model (and the Screen panel)
    ok: bool = True
    ui: dict = field(default_factory=dict)   # extra details for the workspace (e.g. where it clicked)


@dataclass
class Ctx:
    agent: str
    task_id: int
    gui_lock: asyncio.Lock
    guard: object | None = None     # the physical-input watcher (guard.py), if running
    refused: str = ""               # what you said no to (or didn't answer): the task ends there, see runtime.py

    async def approve(self, category: str, summary: str, detail: str = "", source: str = "") -> None:
        try:
            await approvals.request(self.agent, category, summary, detail, source)
        except Denied as e:
            self.refused = f"{e} The question was: {summary}."
            raise


Fn = Callable[[dict, Ctx], Awaitable[Result]]


@dataclass
class Tool:
    name: str
    skill: str
    description: str
    params: dict
    required: list[str]
    fn: Fn
    gui: bool = False   # moves the mouse or types: needs the screen to itself

    def spec(self) -> ToolSpec:
        return ToolSpec(self.name, self.description,
                        {"type": "object", "properties": self.params, "required": self.required})


TOOLS: dict[str, Tool] = {}


def tool(name: str, skill: str, description: str, params: dict | None = None, required: list[str] | None = None,
         gui: bool = False) -> Callable[[Fn], Fn]:
    def wrap(fn: Fn) -> Fn:
        TOOLS[name] = Tool(name, skill, description, params or {}, required or [], fn, gui)
        return fn
    return wrap


def specs_for(skills: list[str]) -> list[ToolSpec]:
    _load_all()
    return [t.spec() for t in TOOLS.values() if t.skill in skills]


_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict}


def validate(t: Tool, args: dict) -> str | None:
    """A model-written call can be truncated or mistyped: check it before anything runs."""
    if not isinstance(args, dict) or "_invalid" in args or "_raw" in args:
        return "The arguments weren't valid JSON. Call the tool again with a JSON object."
    missing = [r for r in t.required if r not in args]
    if missing:
        return f"Missing argument(s): {', '.join(missing)}."
    for k, v in args.items():
        schema = t.params.get(k)
        if schema is None:
            continue
        want = _TYPES.get(schema.get("type", ""))
        if want and not isinstance(v, want) or (schema.get("type") in ("integer", "number") and isinstance(v, bool)):
            if schema.get("type") in ("integer", "number") and isinstance(v, str):
                try:
                    args[k] = int(v) if schema["type"] == "integer" else float(v)
                    continue
                except ValueError:
                    pass
            return f"Argument {k!r} should be a {schema.get('type')}."
        if "enum" in schema and v not in schema["enum"]:
            return f"Argument {k!r} must be one of {schema['enum']}."
    return None


def short(v, n: int = 120) -> str:
    s = v if isinstance(v, str) else repr(v)
    return s if len(s) <= n else s[: n - 1] + "…"


async def run(call: ToolCall, ctx: Ctx, allowed: set[str]) -> Result:
    """Run one tool call for an AI and report it to the workspace."""
    _load_all()
    t = TOOLS.get(call.name)
    if t is None or t.name not in allowed:
        return Result(f"There's no tool called {call.name!r} available to you.", ok=False)
    problem = validate(t, call.arguments)
    args_view = {k: short(v, 200) for k, v in call.arguments.items()} if isinstance(call.arguments, dict) else {}
    bus.publish("tool", agent=ctx.agent, task=ctx.task_id, tool=t.name, args=args_view, phase="start")
    started = time.perf_counter()
    if problem:
        res = Result(problem, ok=False)
    else:
        try:
            if t.gui:
                async with ctx.gui_lock:
                    if ctx.guard is not None:
                        await ctx.guard.wait_until_idle(ctx.agent)   # you're using the mouse: wait
                    res = await t.fn(call.arguments, ctx)
            else:
                res = await t.fn(call.arguments, ctx)
        except Blocked as e:
            res = Result(f"Blocked: {e}", ok=False)
        except Denied as e:
            res = Result(f"Not done: {e} Don't retry it or try another way; tell your lead.", ok=False)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 — the model sees the error and can adapt
            res = Result(f"Error: {type(e).__name__}: {e}", ok=False)
    ms = round((time.perf_counter() - started) * 1000)
    bus.publish("tool", agent=ctx.agent, task=ctx.task_id, tool=t.name, phase="end", ok=res.ok, ms=ms,
                text=short(res.text, 600), has_image=res.image is not None, **res.ui)
    return res


_loaded = False


def _load_all() -> None:
    """Import the tool modules once (each registers its tools with @tool)."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    from . import apps, browser, files, shell  # noqa: F401
    if host.WINDOWS:
        from ..windows import organizer  # noqa: F401
    else:
        from . import organizer  # noqa: F401
