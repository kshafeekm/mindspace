"""Mouse and keyboard on macOS, as synthetic events.

Every event Mindspace posts is tagged, so the guard (see guard.py) can tell your hands from the AI's.
After a click the pointer goes back where you left it. Posting events needs the Accessibility
permission; watching them needs Input Monitoring.
"""

from __future__ import annotations

import asyncio
import threading
import time

import Quartz

from .guard import BaseGuard

MAGIC = 0x4D696E64   # "Mind": marks our own events

_KEYS = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12, "w": 13, "e": 14,
    "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27,
    "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41,
    "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, "`": 50,
    "return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51, "backspace": 51, "escape": 53, "esc": 53,
    "forwarddelete": 117, "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
    "left": 123, "right": 124, "down": 125, "up": 126,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101, "f10": 109,
    "f11": 103, "f12": 111,
}
_MODS = {
    "cmd": Quartz.kCGEventFlagMaskCommand, "command": Quartz.kCGEventFlagMaskCommand,
    "shift": Quartz.kCGEventFlagMaskShift,
    "opt": Quartz.kCGEventFlagMaskAlternate, "option": Quartz.kCGEventFlagMaskAlternate, "alt": Quartz.kCGEventFlagMaskAlternate,
    "ctrl": Quartz.kCGEventFlagMaskControl, "control": Quartz.kCGEventFlagMaskControl,
    "fn": Quartz.kCGEventFlagMaskSecondaryFn,
}


def can_post() -> bool:
    return bool(Quartz.CGPreflightPostEventAccess())


def _post(ev, flags: int = 0) -> None:
    Quartz.CGEventSetFlags(ev, flags)      # always: a new event otherwise keeps the ⌘ of the shortcut pressed before it
    Quartz.CGEventSetIntegerValueField(ev, Quartz.kCGEventSourceUserData, MAGIC)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)


def pointer() -> tuple[float, float]:
    p = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    return (p.x, p.y)


def normalize_combo(combo: str) -> str:
    parts = [p.strip().lower() for p in combo.replace("-", "+").split("+") if p.strip()]
    mods = [m for m in ("cmd", "ctrl", "option", "shift", "fn") if any(_canon(p) == m for p in parts)]
    keys = [p for p in parts if _canon(p) not in ("cmd", "ctrl", "option", "shift", "fn")]
    return "+".join(mods + keys)


def _canon(p: str) -> str:
    return {"command": "cmd", "control": "ctrl", "opt": "option", "alt": "option"}.get(p, p)


def click(x: float, y: float, button: str = "left", count: int = 1, restore: bool = True) -> None:
    home = pointer()
    btn = {"left": Quartz.kCGMouseButtonLeft, "right": Quartz.kCGMouseButtonRight}.get(button, Quartz.kCGMouseButtonLeft)
    down_t, up_t = ((Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp) if button == "right"
                    else (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp))
    _post(Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventMouseMoved, (x, y), btn))
    time.sleep(0.02)
    for n in range(1, count + 1):
        for t in (down_t, up_t):
            ev = Quartz.CGEventCreateMouseEvent(None, t, (x, y), btn)
            Quartz.CGEventSetIntegerValueField(ev, Quartz.kCGMouseEventClickState, n)
            _post(ev)
        time.sleep(0.03)
    if restore:
        time.sleep(0.05)
        Quartz.CGWarpMouseCursorPosition(home)   # moves the pointer without an event: your cursor comes back


def scroll(dy: int, dx: int = 0, at: tuple[float, float] | None = None) -> None:
    if at:
        _post(Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventMouseMoved, at, Quartz.kCGMouseButtonLeft))
    for _ in range(max(1, abs(dy) // 5 or 1)):
        step = max(-10, min(10, dy))
        _post(Quartz.CGEventCreateScrollWheelEvent(None, Quartz.kCGScrollEventUnitLine, 2, step, dx))
        time.sleep(0.01)


def type_text(text: str) -> None:
    """Type any text, Unicode included, independent of the keyboard layout. Short text goes one character at a
    time, as real keys do: some apps (Calculator) take only the first character of a burst. Long text goes in
    bursts, which text fields accept and is much faster."""
    burst = 1 if len(text) <= 80 else 16
    for i, line in enumerate(text.split("\n")):
        if i:
            key("return")
        for start in range(0, len(line), burst):
            chunk = line[start:start + burst]
            for down in (True, False):
                ev = Quartz.CGEventCreateKeyboardEvent(None, 0, down)
                Quartz.CGEventKeyboardSetUnicodeString(ev, len(chunk), chunk)
                _post(ev)
            time.sleep(0.008)


def key(combo: str) -> None:
    """Press a key with modifiers, e.g. "cmd+shift+n", "return", "escape"."""
    parts = [p.strip().lower() for p in combo.replace("-", "+").split("+") if p.strip()]
    flags = 0
    code = None
    for p in parts:
        if p in _MODS:
            flags |= _MODS[p]
        elif p in _KEYS:
            code = _KEYS[p]
        else:
            raise ValueError(f"Unknown key {p!r}. Use names like cmd, shift, option, ctrl, return, tab, escape, left, a-z, 0-9.")
    if code is None:
        raise ValueError("No key in that combination, only modifiers.")
    for down in (True, False):
        ev = Quartz.CGEventCreateKeyboardEvent(None, code, down)
        _post(ev, flags)
    time.sleep(0.02)


class Guard(BaseGuard):
    """Watches real input on its own thread. Needs Input Monitoring; without it, Mindspace still runs
    and the Stop button and voice "stop" still work."""

    def __init__(self) -> None:
        super().__init__()
        self._tap = None

    def start(self, loop: asyncio.AbstractEventLoop, on_kill) -> bool:
        if self.active:
            return True
        if not Quartz.CGPreflightListenEventAccess():
            return False
        self._loop, self._on_kill = loop, on_kill
        ready = threading.Event()
        threading.Thread(target=self._run, args=(ready,), name="mindspace-guard", daemon=True).start()
        ready.wait(2)
        return self.active

    def _run(self, ready: threading.Event) -> None:
        mask = 0
        for t in (Quartz.kCGEventKeyDown, Quartz.kCGEventMouseMoved, Quartz.kCGEventLeftMouseDown,
                  Quartz.kCGEventRightMouseDown, Quartz.kCGEventScrollWheel, Quartz.kCGEventLeftMouseDragged):
            mask |= Quartz.CGEventMaskBit(t)
        self._tap = Quartz.CGEventTapCreate(Quartz.kCGSessionEventTap, Quartz.kCGHeadInsertEventTap,
                                            Quartz.kCGEventTapOptionListenOnly, mask, self._seen, None)
        if not self._tap:
            ready.set()
            return
        src = Quartz.CFMachPortCreateRunLoopSource(None, self._tap, 0)
        Quartz.CFRunLoopAddSource(Quartz.CFRunLoopGetCurrent(), src, Quartz.kCFRunLoopCommonModes)
        Quartz.CGEventTapEnable(self._tap, True)
        self.active = True
        ready.set()
        Quartz.CFRunLoopRun()

    def _seen(self, proxy, etype, event, refcon):
        if etype in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
            Quartz.CGEventTapEnable(self._tap, True)
            return event
        if Quartz.CGEventGetIntegerValueField(event, Quartz.kCGEventSourceUserData) == MAGIC:
            return event   # ours
        now = time.monotonic()
        self.last_real = now
        if etype == Quartz.kCGEventKeyDown and Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode) == 53:
            self._escape(now)
        return event


guard = Guard()
