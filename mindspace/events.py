"""Everything that happens in the mind, as a stream of events.

Each event is appended to the session log (data/sessions/<id>.jsonl) and pushed to every open
workspace over its WebSocket. A page that connects late gets the recent ones first, so it can draw
what's going on.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import deque
from datetime import datetime

from .config import SESSIONS_DIR


class Bus:
    def __init__(self) -> None:
        self.session = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.log_path = SESSIONS_DIR / f"{self.session}.jsonl"
        self.recent: deque[dict] = deque(maxlen=400)
        self._subs: set[asyncio.Queue] = set()
        self._seq = 0

    def publish(self, type_: str, **data) -> dict:
        self._seq += 1
        ev = {"type": type_, "seq": self._seq, "ts": round(time.time(), 3), **data}
        # Streaming fragments are only for live pages; the log gets the finished text instead.
        if type_ not in ("say_delta", "level"):
            self.recent.append(ev)
            with self.log_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(ev, default=str) + "\n")
        for q in list(self._subs):
            try:
                q.put_nowait(ev)
            except asyncio.QueueFull:   # a page that stopped reading: drop it rather than stall
                self._subs.discard(q)
        return ev

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=2000)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)


bus = Bus()
