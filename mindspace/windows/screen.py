"""Screenshots on Windows: one window, scaled so its longer side is at most 1280 px, as JPEG."""

from __future__ import annotations

import asyncio
import io

from ..tools.shots import keep
from . import api, ui


def allowed() -> bool:
    return True


async def capture(app=None, max_px: int = 1280) -> tuple[bytes, str]:
    """(JPEG bytes, URL of the saved copy for the workspace)."""
    app = app or ui.frontmost()
    if app is None:
        raise RuntimeError("No app is open.")
    data = await asyncio.to_thread(_grab, app, max_px)
    return data, keep(data)


def _grab(app, max_px: int) -> bytes:
    from PIL import ImageGrab
    hwnd = ui._window_for(app)
    if api.minimized(hwnd):
        raise RuntimeError(f"{app.name} is minimised. Open it with open_app first.")
    if ui.is_front(app):
        image = ImageGrab.grab(bbox=api.bounds(hwnd), all_screens=True)        # what you see
    else:
        image = ImageGrab.grab(window=hwnd)                                     # drawn by the app, even behind others
    image.thumbnail((max_px, max_px))
    out = io.BytesIO()
    image.convert("RGB").save(out, "JPEG", quality=82)
    return out.getvalue()
