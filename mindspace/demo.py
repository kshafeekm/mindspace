"""Demo mode: one scripted task, played through the real interface.

    ./start.sh --demo          (or: uv run python -m mindspace --demo)

No model is called, no permission is needed, and nothing on this computer is opened, changed or sent. The
events are the same ones a real run publishes, so the map, the panels, the readings and the approval
all behave as they do for real. The approval is a real one too: the demo waits for your answer and
follows it. Reply speeds are typical of a local model on an M5 Pro; the machine readings are live.

It runs on its own port with a throwaway data folder, so it can sit next to your real Mindspace.
"""

from __future__ import annotations

import asyncio
import atexit
import os
import shutil
import tempfile
import time

from . import host

ACTIVE = os.environ.get("MINDSPACE_DEMO") == "1"

# What the demo refuses, because it would reach outside it: your saved keys, system settings, a real
# browser window, or a model.
REFUSED = ("/api/keys", "/api/accounts/", "/api/permissions/open", "/api/models/test", "/api/team/draft",
           "/api/voice/design", "/api/voice/adopt", "/api/voice/check-listening")


def prepare() -> None:
    """Point Mindspace at a throwaway data folder and the demo port. Call before importing config."""
    global ACTIVE
    ACTIVE = True
    os.environ["MINDSPACE_DEMO"] = "1"
    os.environ.setdefault("MINDSPACE_PORT", "8791")
    if "MINDSPACE_DATA" not in os.environ:
        data = tempfile.mkdtemp(prefix="mindspace-demo-")
        os.environ["MINDSPACE_DATA"] = data
        atexit.register(shutil.rmtree, data, ignore_errors=True)


ASK = "I'd like a quiet walk on Saturday morning. Find one, put it in my calendar, and clear the old installer out of my Downloads."
FIRST_WORD = 0.8       # seconds, the median on an M5 Pro with a local model
TOKENS_PER_S = 77
INSTALLER = "Sketchpad-2.1.exe" if host.WINDOWS else "Sketchpad-2.1.dmg"
SPEED = float(os.environ.get("MINDSPACE_DEMO_SPEED", "1"))     # the tests play it faster


async def pause(seconds: float) -> None:
    await asyncio.sleep(seconds / SPEED)


def make_mind():
    from .agents.runtime import _STOP, Mind, TaskInfo, _norm, yes_or_no
    from .events import bus
    from .tools.safety import Denied, approvals

    class DemoMind(Mind):
        """The real mind's state and events, with a script where the models would be."""

        def __init__(self) -> None:
            super().__init__()
            self._show: asyncio.Task | None = None
            self._opening: asyncio.Task | None = None

        def start(self) -> None:          # no lead loop, and no kill switch listening to your keyboard
            if self._opening is None:
                self._opening = asyncio.create_task(self._open())

        async def _open(self) -> None:
            while not bus._subs:          # play once someone is watching
                await asyncio.sleep(0.2)
            await pause(1.6)
            if self._show is None:
                self._begin()

        def _begin(self) -> None:
            self._show = self._turn = asyncio.create_task(self._play())

        # ── you ──────────────────────────────────────────────────────────────────────────────
        async def hear(self, text: str, spoken: bool = False) -> None:
            text = text.strip()
            if not text:
                return
            norm = _norm(text)
            playing = self._show is not None and not self._show.done()
            if norm in ("again", "play again", "play it again", "replay"):
                if not playing:
                    self._begin()
                return
            bus.publish("user", text=text, spoken=spoken)
            if approvals.pending and (answer := yes_or_no(text)) is not None:
                approvals.resolve_latest(answer)
            elif norm in _STOP:
                await self.stop_all("You said stop.")
            elif not playing:
                self._show = self._turn = asyncio.create_task(self._say(
                    "This is the demo, so I only know one script. Press Replay to see it again, or start "
                    "Mindspace without --demo to give me real work."))

        async def warm(self) -> None:     # no model to warm up
            return

        def barge(self) -> None:          # talking over the demo doesn't end it
            pass

        # ── the players ──────────────────────────────────────────────────────────────────────
        async def _say(self, text: str) -> None:
            lead = self.team.lead.name
            self.set_state(lead, "thinking")
            await pause(FIRST_WORD)
            self.set_state(lead, "speaking")
            words = text.split(" ")
            for i, w in enumerate(words):
                bus.publish("say_delta", agent=lead, text=w + (" " if i < len(words) - 1 else ""))
                await pause(0.05)
            tokens = round(len(words) * 1.35)
            bus.publish("timing", agent=lead, ms=round((FIRST_WORD + tokens / TOKENS_PER_S) * 1000), first_ms=round(FIRST_WORD * 1000),
                        tokens_in=3700, tokens_out=tokens, model="demo")
            bus.publish("say", agent=lead, text=text)
            self.set_state(lead, "idle")

        def _task(self, who: str, text: str) -> TaskInfo:
            me = self.team.find(who) or self.team.specialists[0]
            info = TaskInfo(next(self._ids), me, text, status="running")
            info.handle = self._show      # Stop cancels it, as it would a real one
            self.tasks[info.id] = info
            bus.publish("msg", frm=self.team.lead.name, to=me.name, text=text, kind="delegate", task=info.id)
            bus.publish("task", **info.public())
            self.set_state(me.name, "thinking")
            return info

        def _report(self, info: TaskInfo, text: str) -> None:
            info.status, info.result = "done", text
            self.set_state(info.agent.name, "idle")
            bus.publish("msg", frm=info.agent.name, to=self.team.lead.name, text=text, kind="report", task=info.id)
            bus.publish("task", **info.public())

        async def _tool(self, info: TaskInfo, name: str, seconds: float, text: str, gate=None, ui: dict | None = None, **args) -> bool:
            who, ok = info.agent.name, True
            self.set_state(who, "thinking")
            await pause(FIRST_WORD)
            bus.publish("timing", agent=who, task=info.id, ms=round(FIRST_WORD * 1000) + 400, first_ms=round(FIRST_WORD * 1000),
                        tokens_in=3700, tokens_out=31, model="demo")
            self.set_state(who, "acting", name)
            bus.publish("tool", agent=who, task=info.id, tool=name, args=args, phase="start")
            t0 = time.perf_counter()
            if gate:
                try:
                    await approvals.request(who, *gate)
                except Denied as e:
                    ok, text = False, f"Not done: {e}"
            await pause(seconds)
            bus.publish("tool", agent=who, task=info.id, tool=name, phase="end", ok=ok, text=text,
                        ms=round((time.perf_counter() - t0) * 1000), has_image=bool(ui), **(ui or {}))
            return ok

        # ── the script ───────────────────────────────────────────────────────────────────────
        async def _walk(self, info: TaskInfo) -> None:
            await self._tool(info, "web_search", 1.0, "8 results", query="quiet riverside walks, half a day")
            await self._tool(info, "web_open", 0.9, "The River Loop", url="https://quietwalks.example/river-loop",
                             ui={"image": "/demo/river-loop.jpg", "url": "quietwalks.example/river-loop"})
            await self._tool(info, "web_read", 0.05, "7 km, flat, about two hours. Quietest before 10:00.", start=0)
            self._report(info, "The River Loop fits best.\n\n- 7 km, flat, about two hours\n- Quietest before 10:00\n- Starts at the old mill, where there's parking")

        async def _tidy(self, info: TaskInfo) -> bool:
            await self._tool(info, "list_folder", 0.05, "14 items", path="~/Downloads")
            done = await self._tool(info, "move_to_trash", 0.1, f"Moved to the {host.TRASH}.", path=f"~/Downloads/{INSTALLER}",
                                    gate=("delete", f"Move {INSTALLER} to the {host.TRASH}", f"~/Downloads/{INSTALLER}"))
            self._report(info, f"{INSTALLER} is in the {host.TRASH}. You can still put it back." if done
                         else "I didn't get your OK, so I left the installer where it is.")
            return done

        async def _play(self) -> None:
            bus.publish("user", text=ASK, spoken=False)
            await self._say("Of course. Edyth will find the walk while Jarvys sees to the installer. Fryday can book it once we have a route.")
            walk = self._task("edyth", "Find a quiet walk for Saturday morning, half a day at most. Report the length, the time it takes and when it's least busy.")
            await pause(0.5)
            tidy = self._task("jarvys", "Find the old app installer in the Downloads folder and move it to the " + host.TRASH + ".")
            tidying = asyncio.create_task(self._tidy(tidy))
            try:
                await self._walk(walk)
                await self._say("Edyth has a good one: the River Loop, seven flat kilometres. I'll have Fryday book it for nine.")
                book = self._task("fryday", "Add 'River Loop walk' to the calendar on Saturday, 09:00 to 11:30, and a reminder to pack water and a rain jacket.")
                await self._tool(book, "calendar_events", 0.6, "Saturday morning is free.", days=5)
                await self._tool(book, "add_event", 0.3, "Added: River Loop walk, Saturday 09:00 to 11:30.", title="River Loop walk", start="Saturday 09:00")
                await self._tool(book, "add_reminder", 0.3, "Added.", title="Pack water and a rain jacket")
                self._report(book, "River Loop walk is in the calendar for Saturday, 09:00 to 11:30, with a reminder to pack.")
                cleared = await tidying
            except asyncio.CancelledError:      # Stop
                for t in self.tasks.values():
                    if t.status == "running":
                        t.status = "cancelled"
                        bus.publish("task", **t.public())
                raise
            finally:
                tidying.cancel()
            await self._say("All set. You're walking the River Loop on Saturday at nine, and it should be quiet until ten. "
                            + ("I've added a reminder to pack, and the installer is in the " + host.TRASH + "." if cleared
                               else "I've added a reminder to pack. The installer is still in Downloads, since Jarvys didn't get your OK."))

    return DemoMind()
