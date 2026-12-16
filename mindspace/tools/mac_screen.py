"""Screenshots, the fallback for apps the accessibility tree can't describe.

Captures just the app's front window when it can (fewer pixels for the model to read), scaled so
its longer side is at most 1280 px, as JPEG. Needs the Screen Recording permission.
"""

from __future__ import annotations

import asyncio
import tempfile
import time
from pathlib import Path

import Quartz

from ..config import SHOTS_DIR


def allowed() -> bool:
    return bool(Quartz.CGPreflightScreenCaptureAccess())


def front_window_id(pid: int) -> int | None:
    info = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
                                             Quartz.kCGNullWindowID) or []
    for w in info:   # front to back
        if w.get("kCGWindowOwnerPID") == pid and w.get("kCGWindowLayer", 1) == 0:
            b = w.get("kCGWindowBounds") or {}
            if b.get("Width", 0) > 50 and b.get("Height", 0) > 50:
                return int(w["kCGWindowNumber"])
    return None


async def capture(pid: int | None = None, max_px: int = 1280) -> tuple[bytes, str]:
    """(JPEG bytes, URL of the saved copy for the workspace)."""
    if not allowed():
        raise PermissionError("Screen Recording is off for the app running Mindspace. Turn it on in "
                              "System Settings → Privacy & Security → Screen & System Audio Recording.")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "shot.jpg"
        args = ["screencapture", "-x", "-t", "jpg"]
        wid = front_window_id(pid) if pid else None
        if wid:
            args += ["-o", "-l", str(wid)]   # -o: without the window's shadow
        await _run(*args, str(path))
        await _run("sips", "-Z", str(max_px), str(path))
        data = path.read_bytes()
    name = f"{time.strftime('%H%M%S')}-{int(time.time() * 1000) % 1000:03d}.jpg"
    (SHOTS_DIR / name).write_bytes(data)
    return data, f"/shots/{name}"


async def _run(*args: str) -> None:
    proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    if proc.returncode:
        raise RuntimeError(f"{args[0]} failed: {err.decode(errors='replace').strip()}")
