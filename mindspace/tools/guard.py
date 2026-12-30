"""Keeps you in charge of the mouse and keyboard, the same way on every system.

  - you press Esc twice quickly  → everything stops (the same gesture fast computer-use agents use)
  - you move the mouse or type   → the AI waits until you've been still for a moment before its
                                   next click or keystroke, instead of fighting you for the cursor.

mac_input.py and windows/hands.py each watch for real input in their own way and report it here.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque


class BaseGuard:
    def __init__(self) -> None:
        self.last_real = 0.0
        self._esc: deque[float] = deque(maxlen=2)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._on_kill = None
        self.active = False

    def _escape(self, now: float) -> None:
        """You pressed Esc. Twice within 0.7 s stops everything."""
        self._esc.append(now)
        if len(self._esc) == 2 and self._esc[1] - self._esc[0] < 0.7:
            self._esc.clear()
            if self._loop and self._on_kill:
                self._loop.call_soon_threadsafe(self._on_kill)

    async def wait_until_idle(self, agent: str, idle: float = 1.2, max_wait: float = 120) -> None:
        if time.monotonic() - self.last_real >= idle:
            return
        from ..events import bus
        bus.publish("agent", agent=agent, state="waiting", detail="Waiting: you're using the mouse or keyboard")
        waited = 0.0
        while time.monotonic() - self.last_real < idle and waited < max_wait:
            await asyncio.sleep(0.2)
            waited += 0.2
        bus.publish("agent", agent=agent, state="acting", detail="")
