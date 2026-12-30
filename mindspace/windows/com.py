"""COM work on its own thread.

UI Automation, Outlook, Windows Search and the voices are all COM services. Each gets one thread of its
own, as Microsoft recommends for UI Automation, and callers wait for an answer only so long: if an app
hangs and never replies, that thread is left behind and the next call starts a fresh one.
"""

from __future__ import annotations

import queue
import sys
import threading
from concurrent.futures import Future


class ComThread:
    def __init__(self, name: str, stuck: str) -> None:
        self.name, self.stuck = name, stuck          # `stuck`: what to tell the AI when there's no answer
        self._lock = threading.Lock()
        self._jobs: queue.SimpleQueue | None = None

    def run(self, fn, *args, timeout: float = 20.0):
        """Call fn(*args) on the thread and return its result."""
        with self._lock:
            if self._jobs is None:
                self._jobs = queue.SimpleQueue()
                threading.Thread(target=self._work, args=(self._jobs,), name=f"mindspace-{self.name}", daemon=True).start()
            jobs = self._jobs
        answer: Future = Future()
        jobs.put((answer, fn, args))
        try:
            return answer.result(timeout)
        except TimeoutError:
            if answer.done():
                raise                                # the call itself reported a timeout
            with self._lock:
                if self._jobs is jobs:
                    self._jobs = None
            raise RuntimeError(self.stuck) from None

    @staticmethod
    def _work(jobs: queue.SimpleQueue) -> None:
        try:
            sys.coinit_flags = 0                     # multithreaded; comtypes reads this when it's first imported
            import comtypes
            comtypes.CoInitializeEx(0)               # and this thread, if another one imported it
            broken = None
        except Exception as e:  # noqa: BLE001 — passed on to whoever asked
            broken = e
        while True:
            answer, fn, args = jobs.get()
            if broken is not None:
                answer.set_exception(RuntimeError(f"Windows' COM services couldn't start: {broken}"))
                continue
            try:
                answer.set_result(fn(*args))
            except BaseException as e:  # noqa: BLE001
                answer.set_exception(e)
            del answer, fn, args


def why(e: Exception) -> str:
    """The useful part of a COM error."""
    details = getattr(e, "details", None)
    text = details[0] if details and details[0] else getattr(e, "text", None) or str(e)
    return " ".join(str(text).split())


# ── calling objects by name, the way scripts do ──────────────────────────────────────────
def _raw(obj):
    return getattr(obj, "__dict__", {}).get("_comobj", obj)


def create(progid: str):
    """A new object by its registered name, e.g. "Outlook.Application"."""
    import comtypes.client as cc
    from comtypes.automation import IDispatch
    return cc.CreateObject(progid, interface=IDispatch)


def call(obj, name: str, *args):
    """obj.name, or obj.name(args): a method or a property, whichever it is."""
    raw = _raw(obj)
    return raw.Invoke(raw.GetIDsOfNames(name)[0], *args, _invkind=1 | 2)


def put(obj, name: str, value) -> None:
    """obj.name = value"""
    raw = _raw(obj)
    is_object = hasattr(_raw(value), "QueryInterface")
    raw.Invoke(raw.GetIDsOfNames(name)[0], _raw(value), _invkind=8 if is_object else 4)
