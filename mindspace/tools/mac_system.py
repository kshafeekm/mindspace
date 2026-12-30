"""Starting apps, opening things, the clipboard, finding files and the Trash, on macOS."""

from __future__ import annotations

import asyncio
import subprocess
from collections.abc import Callable
from pathlib import Path

from AppKit import NSPasteboard, NSPasteboardTypeString
from Foundation import NSURL, NSFileManager

from . import mac_ax

# Opening one of these runs it, so it asks first.
RUNS = {".app", ".command", ".sh", ".pkg", ".dmg", ".tool", ".workflow", ".scpt", ".applescript", ".terminal", ".jar", ".py"}


def launch(name: str) -> Callable[[], object | None]:
    """Start (or switch to) an app; returns a function that finds it once it's running. ValueError if there's no such app."""
    r = subprocess.run(["open", "-a", name], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise ValueError(f"Couldn't open {name!r}: {r.stderr.strip()}")
    return lambda: mac_ax.app_by_name(name)


def open_target(target: str) -> None:
    """Open a file, folder or link with its default app."""
    r = subprocess.run(["open", target], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise RuntimeError(r.stderr.strip() or "open failed")


def read_clipboard() -> str:
    return NSPasteboard.generalPasteboard().stringForType_(NSPasteboardTypeString) or ""


def write_clipboard(text: str) -> None:
    pb = NSPasteboard.generalPasteboard()
    pb.clearContents()
    pb.setString_forType_(text, NSPasteboardTypeString)


async def find(query: str, by: str, folder: Path) -> list[str]:
    """Paths found by Spotlight, which already indexes the Mac, so it takes milliseconds."""
    cmd = ["mdfind", "-onlyin", str(folder), *(["-name", query] if by == "name" else [query])]
    proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    out, _ = await asyncio.wait_for(proc.communicate(), 15)
    return [h for h in out.decode(errors="replace").splitlines() if "/Library/" not in h]


def trash(path: Path) -> str:
    """Move to the Trash. Returns what went wrong, or ""."""
    ok, _, err = NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(NSURL.fileURLWithPath_(str(path)), None, None)
    return "" if ok else str(err)
