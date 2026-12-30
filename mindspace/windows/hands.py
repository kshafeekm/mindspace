"""Mouse and keyboard on Windows, and the guard that gives way to you.

Typing sends characters rather than key positions, so it works on every keyboard layout. After a click
the pointer goes back where you left it.

The guard asks Windows when the last input happened and whether Esc is down, about 50 times a second,
instead of hooking the keyboard: a hook sits between you and every program (and antivirus programs
rightly distrust it), while asking costs nothing. Esc is only ever ignored in the moment after an AI
itself pressed it, so yours works even while an AI is typing.
"""

from __future__ import annotations

import asyncio
import threading
import time

from ..tools.guard import BaseGuard
from . import api

_VK = {
    "return": 0x0D, "enter": 0x0D, "tab": 0x09, "space": 0x20, "backspace": 0x08, "delete": 0x2E, "forwarddelete": 0x2E, "insert": 0x2D,
    "escape": 0x1B, "esc": 0x1B, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "left": 0x25, "up": 0x26, "right": 0x27,
    "down": 0x28, "printscreen": 0x2C, "menu": 0x5D, "apps": 0x5D, **{f"f{n}": 0x6F + n for n in range(1, 13)},
}
_ESC = _VK["escape"]
# Keys that also exist on the number pad: this flag says which one is meant.
_EXTENDED = {0x2D, 0x2E, 0x24, 0x23, 0x21, 0x22, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x5B, 0x5D}
# Models trained on Mac shortcuts say cmd; on Windows the same shortcuts use Ctrl.
_SAME = {"control": "ctrl", "cmd": "ctrl", "command": "ctrl", "option": "alt", "opt": "alt", "windows": "win", "super": "win", "meta": "win"}
_MODS = {"win": 0x5B, "ctrl": 0x11, "alt": 0x12, "shift": 0x10}

_posted = 0.0        # when we last sent anything
_posted_esc = 0.0    # when we last sent Esc


def can_post() -> bool:
    return True


def _send(events: list) -> None:
    global _posted
    _posted = time.monotonic()
    sent = api.send(events)
    _posted = time.monotonic()
    if sent < len(events):
        raise PermissionError("Windows didn't accept that. The app in front may be running as administrator, or a Windows security "
                              "question is open. The AIs can't operate those: ask the user.")


def nudge() -> None:
    """A mouse event that goes nowhere, which lets us bring a window forward (see ui.activate)."""
    global _posted
    _posted = time.monotonic()
    api.send([api.mouse(api.MOVE)])
    _posted = time.monotonic()


def pointer() -> tuple[float, float]:
    return api.cursor()


def _split(combo: str) -> list[str]:
    parts = [p.strip().lower() for p in combo.replace("-", "+").split("+") if p.strip()]
    return [_SAME.get(p, p) for p in parts]


def normalize_combo(combo: str) -> str:
    parts = _split(combo)
    return "+".join([m for m in _MODS if m in parts] + [p for p in parts if p not in _MODS])


def _place(x: float, y: float) -> None:
    global _posted
    _posted = time.monotonic()
    api.set_cursor(x, y)


def click(x: float, y: float, button: str = "left", count: int = 1, restore: bool = True) -> None:
    home = pointer()
    down, up = (api.RIGHT_DOWN, api.RIGHT_UP) if button == "right" else (api.LEFT_DOWN, api.LEFT_UP)
    _place(x, y)
    time.sleep(0.02)
    for _ in range(count):
        _send([api.mouse(down), api.mouse(up)])
        time.sleep(0.03)
    if restore:
        time.sleep(0.05)
        _place(*home)


def scroll(dy: int, dx: int = 0, at: tuple[float, float] | None = None) -> None:
    """dy > 0 scrolls up and dx > 0 left, in lines. One notch of the wheel is 120, usually three lines."""
    home = pointer()
    if at:
        _place(*at)
        time.sleep(0.02)
    for amount, flag in ((dy, api.WHEEL), (-dx, api.HWHEEL)):
        notches = max(1, round(abs(amount) / 3)) if amount else 0
        for _ in range(min(40, notches)):
            _send([api.mouse(flag, 120 if amount > 0 else -120)])
            time.sleep(0.01)
    if at:
        time.sleep(0.05)
        _place(*home)


def type_text(text: str) -> None:
    """Type any text, emoji included, independent of the keyboard layout."""
    for i, line in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n")):
        if i:
            key("return")
        for j, part in enumerate(line.split("\t")):
            if j:
                key("tab")
            units = part.encode("utf-16-le")
            codes = [int.from_bytes(units[n:n + 2], "little") for n in range(0, len(units), 2)]
            for start in range(0, len(codes), 16):
                _send([api.keyboard(0, code, api.KEY_UNICODE | up) for code in codes[start:start + 16] for up in (0, api.KEY_UP)])
                time.sleep(0.008)


def key(combo: str) -> None:
    """Press a key with modifiers, e.g. "ctrl+shift+n", "return", "escape"."""
    global _posted_esc
    parts = _split(combo)
    mods, keys = [_MODS[p] for p in _MODS if p in parts], [p for p in parts if p not in _MODS]
    if not keys and mods == [_MODS["win"]]:          # the Windows key by itself opens Start
        mods, keys = [], ["win"]
    if len(keys) != 1:
        raise ValueError("Give one key, with modifiers if needed: ctrl+s, alt+f4, return.")
    vk = _MODS.get(keys[0]) or _VK.get(keys[0]) or (ord(keys[0].upper()) if keys[0].isascii() and keys[0].isalnum() and len(keys[0]) == 1
                                                   else api.key_for(keys[0]) if len(keys[0]) == 1 else 0)
    if not vk:
        raise ValueError(f"Unknown key {keys[0]!r}. Use names like ctrl, shift, alt, win, return, tab, escape, left, a-z, 0-9.")
    if vk == _ESC:
        _posted_esc = time.monotonic()
    order = [*mods, vk]
    _send([api.keyboard(k, 0, (api.KEY_EXTENDED if k in _EXTENDED else 0)) for k in order]
          + [api.keyboard(k, 0, (api.KEY_EXTENDED if k in _EXTENDED else 0) | api.KEY_UP) for k in reversed(order)])
    if vk == _ESC:
        _posted_esc = time.monotonic()
    time.sleep(0.02)


class Guard(BaseGuard):
    EVERY = 0.02          # seconds between looks
    OURS = 0.25           # input this soon after something we sent is taken to be ours

    def __init__(self) -> None:
        super().__init__()
        self._esc_down = False
        self._tick: int | None = None

    def start(self, loop: asyncio.AbstractEventLoop, on_kill) -> bool:
        if not self.active:
            self._loop, self._on_kill, self.active = loop, on_kill, True
            threading.Thread(target=self._run, name="mindspace-guard", daemon=True).start()
        return True

    def _run(self) -> None:
        while self.active:
            try:
                self._check(time.monotonic())
            except OSError:
                pass
            time.sleep(self.EVERY)

    def _check(self, now: float) -> None:
        """One look at the keyboard and at when the last input came."""
        state = api.key_state(_ESC)
        down, tapped = bool(state & 0x8000), bool(state & 1)
        pressed = not self._esc_down and (down or tapped)       # `tapped` catches one too short to see
        self._esc_down = down
        if pressed and now - _posted_esc > self.OURS:
            self.last_real = now
            self._escape(now)
        tick = api.last_input()
        if self._tick is not None and tick != self._tick and now - _posted > self.OURS:
            self.last_real = now
        self._tick = tick


guard = Guard()
