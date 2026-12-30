"""Where screenshots are kept, for the Screen panel to show."""

from __future__ import annotations

import time

from ..config import SHOTS_DIR


def keep(data: bytes) -> str:
    """Save a copy for the Screen panel; returns its address there."""
    name = f"{time.strftime('%H%M%S')}-{int(time.time() * 1000) % 1000:03d}.jpg"
    (SHOTS_DIR / name).write_bytes(data)
    return f"/shots/{name}"
