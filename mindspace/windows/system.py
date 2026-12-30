"""Starting apps, opening things, the clipboard, finding files and the Recycle Bin, on Windows."""

from __future__ import annotations

import asyncio
import difflib
import os
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from . import api, hands, ui
from .com import ComThread, call, create

# Opening one of these runs it (or changes the PC's settings), so it asks first.
RUNS = {".exe", ".com", ".scr", ".pif", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta",
        ".msi", ".msp", ".msix", ".msixbundle", ".appx", ".appxbundle", ".appinstaller", ".application", ".cpl", ".msc", ".jar",
        ".py", ".pyw", ".pyz", ".reg", ".inf", ".lnk", ".url", ".scf", ".chm", ".settingcontent-ms", ".library-ms", ".search-ms",
        ".diagcab", ".iso", ".img", ".vhd", ".vhdx", ".sh", ".xll"}

_shell = ComThread("shell", "Windows didn't answer. Try again.")
read_clipboard, write_clipboard, trash = api.read_clipboard, api.write_clipboard, lambda path: api.recycle(str(path))


# ── apps ─────────────────────────────────────────────────────────────────────────────────
# What people say → what Start calls it (in English), and a program that opens it on a Windows in any language.
_ALIASES = {"chrome": "google chrome", "edge": "microsoft edge", "vs code": "visual studio code", "vscode": "visual studio code",
            "explorer": "file explorer", "files": "file explorer", "windows explorer": "file explorer", "microsoft word": "word",
            "microsoft excel": "excel", "microsoft powerpoint": "powerpoint", "microsoft outlook": "outlook", "calc": "calculator",
            "cmd": "command prompt", "windows terminal": "terminal", "microsoft teams": "teams", "system settings": "settings"}
_ALWAYS = {"file explorer": "explorer.exe", "notepad": "notepad.exe", "calculator": "calc.exe", "paint": "mspaint.exe",
           "settings": "ms-settings:", "task manager": "taskmgr.exe", "command prompt": "cmd.exe", "control panel": "control.exe",
           "snipping tool": "ms-screenclip:"}


def _start_menu() -> list[tuple[str, str]]:
    """(name, id) of every app in Start, Store apps included."""
    folder = call(create("Shell.Application"), "NameSpace", "shell:AppsFolder")
    items = call(folder, "Items")
    out = []
    for i in range(call(items, "Count")):
        item = call(items, "Item", i)
        out.append((str(call(item, "Name") or ""), str(call(item, "Path") or "")))
    return [(name, path) for name, path in out if name and path]


def match_app(want: str, apps: list[tuple[str, str]]) -> tuple[str, str] | None:
    """The installed app someone means by `want`. Only ever one from the list: a command can't get through here."""
    w = " ".join(want.lower().removesuffix(".exe").split())
    w = _ALIASES.get(w, w)
    names = [(a[0].lower(), a) for a in apps]
    words = set(w.split())
    for test in (lambda n: n == w, lambda n: n.startswith(w + " "), lambda n: words <= set(re.split(r"[^\w+#]+", n)), lambda n: n.startswith(w)):
        found = [a for n, a in names if w and test(n) and not n.startswith("uninstall")]
        if found:
            return min(found, key=lambda a: len(a[0]))
    return (want, _ALWAYS[w]) if w in _ALWAYS else None


def launch(name: str) -> Callable[[], object | None]:
    """Start (or switch to) an app; returns a function that finds its window. ValueError if there's no such app."""
    apps = _shell.run(_start_menu)
    found = match_app(name, apps)
    label = found[0] if found else name
    running = ui.app_by_name(label) or ui.app_by_name(name)
    if running is not None:
        return lambda: running if api.exists(running.hwnd) else ui.app_by_name(label)
    if found is None:
        near = difflib.get_close_matches(name.lower(), [a[0].lower() for a in apps], n=4, cutoff=0.5)
        raise ValueError(f"There's no app called {name!r} on this PC." + (f" Close to it: {', '.join(near)}." if near else ""))
    before = set(ui.app_windows())
    path = found[1]
    hands.nudge()                      # so the new window may come to the front
    if path in _ALWAYS.values():
        os.startfile(path)
    else:                              # Explorer starts Store apps and ordinary ones alike, by their id in Start
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{path}"])

    def find():
        fresh = [h for h in ui.app_windows() if h not in before]
        named = ui.app_by_name(label) or ui.app_by_name(name)
        if named is not None:
            return named
        front = api.foreground()       # it calls its window something else
        return ui._describe(front) if front in fresh else None
    return find


def open_target(target: str) -> None:
    """Open a file, folder or link with its default app."""
    hands.nudge()
    os.startfile(target)


# ── files ────────────────────────────────────────────────────────────────────────────────
def folders() -> dict[str, Path]:
    """Where Documents, Desktop and so on really are: often inside OneDrive rather than the home folder."""
    import winreg
    names = {"Desktop": "Desktop", "Documents": "Personal", "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
             "Pictures": "My Pictures"}
    out = {}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
        for name, value in names.items():
            try:
                path = Path(os.path.expandvars(winreg.QueryValueEx(key, value)[0]))
            except OSError:
                path = Path.home() / name
            if not str(path).startswith("\\\\"):        # a folder on a company server: not ours to use
                out[name] = path
    return out


def search_sql(query: str, by: str, folder: str) -> str:
    """The question for Windows Search. Quotes and wildcards in the words are taken literally."""
    q = " ".join(query.split())
    if by == "name":
        like = re.sub(r"([\[%_])", r"[\1]", q.replace("'", "''"))
        where = f"System.FileName LIKE '%{like}%'"
    else:
        phrase = re.sub(r"[\"'*]", " ", q).strip()
        where = f"CONTAINS('\"{phrase}\"')"
    scope = folder.replace("\\", "/").rstrip("/").replace("'", "''")
    return f"SELECT TOP 100 System.ItemUrl FROM SYSTEMINDEX WHERE SCOPE='file:{scope}' AND {where} ORDER BY System.DateModified DESC"


def _ask_index(sql: str) -> list[str]:
    db, rows = create("ADODB.Connection"), create("ADODB.Recordset")
    call(db, "Open", "Provider=Search.CollatorDSO;Extended Properties='Application=Windows';")
    try:
        call(rows, "Open", sql, db)
        out = []
        while not call(rows, "EOF"):
            url = call(call(call(rows, "Fields"), "Item", "System.ItemUrl"), "Value")
            if url:
                out.append(str(url).removeprefix("file:").replace("/", "\\"))
            call(rows, "MoveNext")
        return out
    finally:
        call(db, "Close")


_SKIP = {"appdata", "node_modules", "__pycache__", "$recycle.bin", ".git", ".venv"}
_WORDS_IN = {".txt", ".md", ".csv", ".log", ".json", ".xml", ".html", ".htm", ".ini", ".yaml", ".yml", ".rtf", ".tex", ".py", ".js", ".css"}


def walk(query: str, by: str, folder: Path, seconds: float = 8.0) -> list[str]:
    """Look through the folders one by one, for a PC where Windows Search is off. Stops after a few seconds."""
    q, until, out = query.lower(), time.monotonic() + seconds, []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d.lower() not in _SKIP]
        for name in (files if by == "content" else [*dirs, *files]):
            path = os.path.join(root, name)
            if by != "content":
                hit = q in name.lower()
            else:
                try:
                    hit = os.path.splitext(name)[1].lower() in _WORDS_IN and os.path.getsize(path) < 2_000_000 \
                        and q in Path(path).read_text(encoding="utf-8", errors="ignore").lower()
                except OSError:
                    hit = False
            if hit:
                out.append(path)
            if len(out) >= 100 or time.monotonic() > until:
                return out
    return out


async def find(query: str, by: str, folder: Path) -> list[str]:
    """Paths found by Windows Search; if it's off or hasn't indexed this folder, by looking."""
    try:
        hits = await asyncio.to_thread(_shell.run, _ask_index, search_sql(query, by, str(folder)))
    except Exception:  # noqa: BLE001 — the service is off
        hits = []
    if not hits:
        hits = await asyncio.to_thread(walk, query, by, folder)
    return [h for h in hits if "\\appdata\\" not in h.lower()]
