"""The "organizer" skill on Windows: calendar and tasks through classic Outlook, mail drafts, and notes.

Windows has no built-in calendar other programs may read, and the new Outlook doesn't let them in either,
so reading the calendar and tasks needs classic Outlook (part of Microsoft 365). Without it, events and
emails are handed to whichever app you use, filled in, for you to save or send.

Drafts only, as on macOS: sending is a separate step that asks you.
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from ..config import DATA_DIR
from ..tools.dates import parse_when, today
from ..tools.registry import Ctx, Result, tool
from . import system
from .com import ComThread, call, create, put

_outlook = ComThread("outlook", "Outlook isn't answering. It may be showing a question of its own: ask the user to check it.")
_MAIL, _EVENT, _TASK = 0, 1, 3              # kinds of item
_CALENDAR, _TASKS = 9, 13                   # its folders
_NEEDS = ("This needs classic Outlook, which isn't on this PC. The new Outlook and Windows' own calendar don't let other programs "
          "read them. Tell the user; if their calendar is also on a website, a teammate with a browser can look there.")


def has_outlook() -> bool:
    import winreg
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Outlook.Application\CLSID"))
        return True
    except OSError:
        return False


def _folder(number: int):
    return call(call(create("Outlook.Application"), "GetNamespace", "MAPI"), "GetDefaultFolder", number)


def _each(items, limit: int):
    """Items one at a time: with repeating events, Outlook can't say how many there are."""
    item = call(items, "GetFirst")
    while item is not None and limit > 0:
        yield item
        limit -= 1
        item = call(items, "GetNext")


def _local_date(d: datetime) -> str:
    """A date the way this PC's owner writes it, which is how Outlook reads one in a filter."""
    import ctypes
    from ctypes import wintypes
    days = (d - datetime(1899, 12, 30)) / timedelta(days=1)
    text = ctypes.c_void_p()
    ole = ctypes.WinDLL("oleaut32")
    ole.VarBstrFromDate.argtypes = [ctypes.c_double, wintypes.DWORD, wintypes.ULONG, ctypes.POINTER(ctypes.c_void_p)]
    ole.SysFreeString.argtypes = [ctypes.c_void_p]
    if ole.VarBstrFromDate(days, 0x400, 0, ctypes.byref(text)) != 0 or not text.value:
        return f"{d:%m/%d/%Y}"
    try:
        return ctypes.wstring_at(text.value)
    finally:
        ole.SysFreeString(text)


def _naive(d) -> datetime:
    return d.replace(tzinfo=None) if isinstance(d, datetime) else datetime(1899, 12, 30) + timedelta(days=float(d))


def _events(start: datetime, end: datetime) -> list[dict]:
    items = call(_folder(_CALENDAR), "Items")
    call(items, "Sort", "[Start]")
    put(items, "IncludeRecurrences", True)            # in this order, or repeating events come out wrong
    first, last = start.replace(hour=0, minute=0), end + timedelta(days=1)
    found = call(items, "Restrict", f"[Start] < '{_local_date(last.replace(hour=0, minute=0))}' AND [End] > '{_local_date(first)}'")
    out = []
    for e in _each(found, 400):
        s, f = _naive(call(e, "Start")), _naive(call(e, "End"))
        if s < end and f > start:
            out.append({"start": s, "end": f, "all_day": bool(call(e, "AllDayEvent")), "title": str(call(e, "Subject") or "(no title)"),
                        "where": str(call(e, "Location") or "")})
    return sorted(out, key=lambda e: e["start"])


@tool("calendar_events", "organizer", "List calendar events from today (or a start date) for a number of days.",
      {"days": {"type": "integer", "description": "Default 1"}, "start": {"type": "string", "description": "YYYY-MM-DD, default today"}})
async def calendar_events(args: dict, ctx: Ctx) -> Result:
    start = parse_when(args["start"]) if args.get("start") else today()
    end = start + timedelta(days=max(1, min(31, int(args.get("days") or 1))))
    if not has_outlook():
        return Result(_NEEDS, ok=False)
    events = await asyncio.to_thread(_outlook.run, _events, start, end, timeout=60)
    if not events:
        return Result(f"No events between {start:%a %d %b} and {end:%a %d %b}.")
    return Result("\n".join(
        f"- {e['start']:%a %d %b} " + ("(all day)" if e["all_day"] else f"{e['start']:%H:%M}–{e['end']:%H:%M}")
        + f": {e['title']}" + (f" @ {e['where']}" if e["where"] else "") for e in events[:60]))


def ics(title: str, start: datetime, minutes: int, location: str = "", notes: str = "") -> str:
    """One event as a calendar file, which every calendar app opens."""
    esc = lambda s: re.sub(r"([\\;,])", r"\\\1", s).replace("\r\n", "\n").replace("\n", "\\n")  # noqa: E731
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Mindspace//EN", "BEGIN:VEVENT", f"UID:{datetime.now():%Y%m%d%H%M%S%f}@mindspace",
             f"DTSTAMP:{datetime.now():%Y%m%dT%H%M%S}", f"DTSTART:{start:%Y%m%dT%H%M%S}", f"DTEND:{start + timedelta(minutes=minutes):%Y%m%dT%H%M%S}",
             f"SUMMARY:{esc(title)}", *([f"LOCATION:{esc(location)}"] if location else []), *([f"DESCRIPTION:{esc(notes)}"] if notes else []),
             "END:VEVENT", "END:VCALENDAR", ""]
    return "\r\n".join(lines)


def _add_event(title: str, start: datetime, minutes: int, location: str, notes: str) -> None:
    ev = call(create("Outlook.Application"), "CreateItem", _EVENT)
    for name, value in (("Subject", title), ("Start", start), ("Duration", minutes), ("Location", location), ("Body", notes)):
        put(ev, name, value)
    call(ev, "Save")


@tool("add_event", "organizer", "Add an event to the default calendar.",
      {"title": {"type": "string"}, "start": {"type": "string", "description": "YYYY-MM-DD HH:MM"},
       "minutes": {"type": "integer", "description": "Length, default 60"}, "location": {"type": "string"},
       "notes": {"type": "string"}}, ["title", "start"])
async def add_event(args: dict, ctx: Ctx) -> Result:
    start, minutes = parse_when(args["start"]), max(1, int(args.get("minutes") or 60))
    title, where, notes = args["title"], args.get("location") or "", args.get("notes") or ""
    if has_outlook():
        await asyncio.to_thread(_outlook.run, _add_event, title, start, minutes, where, notes, timeout=60)
        return Result(f'Added "{title}" on {start:%a %d %b %H:%M}.')
    folder = DATA_DIR / "events"
    folder.mkdir(exist_ok=True)
    path = folder / f"{_file_name(title)}-{start:%Y%m%d-%H%M}.ics"
    path.write_text(ics(title, start, minutes, where, notes), encoding="utf-8", newline="")
    await asyncio.to_thread(system.open_target, str(path))
    return Result(f'"{title}" on {start:%a %d %b %H:%M} is open in the calendar app, filled in. It is NOT saved yet: the user has to press Save.')


def _tasks(want: str) -> list[str]:
    top = _folder(_TASKS)
    subs = call(top, "Folders")
    lists = [top] + [call(subs, "Item", i) for i in range(1, int(call(subs, "Count")) + 1)]
    out = []
    for folder in lists:
        name = str(call(folder, "Name"))
        if want and name.lower() != want:
            continue
        for t in _each(call(call(folder, "Items"), "Restrict", "[Complete] = False"), 80 - len(out)):
            due = _naive(call(t, "DueDate"))
            out.append(f"- {call(t, 'Subject')}" + (f" (due {due:%Y-%m-%d})" if due.year < 4500 else "") + f" [{name}]")
    return out


@tool("reminders", "organizer", "List open reminders (Outlook tasks).", {"list": {"type": "string", "description": "Only this list"}})
async def reminders(args: dict, ctx: Ctx) -> Result:
    if not has_outlook():
        return Result(_NEEDS, ok=False)
    found = await asyncio.to_thread(_outlook.run, _tasks, (args.get("list") or "").strip().lower(), timeout=60)
    return Result("\n".join(found) or "No open reminders.")


def _add_task(title: str, notes: str) -> None:
    item = call(create("Outlook.Application"), "CreateItem", _TASK)
    put(item, "Subject", title)
    put(item, "Body", notes)
    call(item, "Save")


@tool("add_reminder", "organizer", "Add a reminder (an Outlook task).", {"title": {"type": "string"}, "notes": {"type": "string"}}, ["title"])
async def add_reminder(args: dict, ctx: Ctx) -> Result:
    if not has_outlook():
        return Result(_NEEDS + " You can offer to save it as a note instead.", ok=False)
    await asyncio.to_thread(_outlook.run, _add_task, args["title"], args.get("notes") or "", timeout=60)
    return Result(f'Added the reminder "{args["title"]}".')


def _file_name(title: str) -> str:
    """A title as a file name Windows accepts."""
    name = " ".join(re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", title).split())[:80].strip(". ")
    return f"{name} note" if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name) else name or "Note"


def save_note(folder: Path, title: str, body: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    name = _file_name(title)
    path, n = folder / f"{name}.txt", 2
    while path.exists():
        path, n = folder / f"{name} ({n}).txt", n + 1
    path.write_text(f"{title}\n\n{body}\n", encoding="utf-8")
    return path


@tool("new_note", "organizer", "Save a note as a text file in Documents > Notes.",
      {"title": {"type": "string"}, "body": {"type": "string"}}, ["title", "body"])
async def new_note(args: dict, ctx: Ctx) -> Result:
    documents = system.folders().get("Documents", Path.home() / "Documents")
    path = await asyncio.to_thread(save_note, documents / "Notes", args["title"], args["body"])
    return Result(f'Saved the note "{args["title"]}" as {path}.')


def _draft(to: str, subject: str, body: str) -> None:
    mail = call(create("Outlook.Application"), "CreateItem", _MAIL)
    for name, value in (("To", to), ("Subject", subject), ("Body", body)):
        put(mail, name, value)
    call(mail, "Display")


def mailto(to: list[str], subject: str, body: str) -> str:
    return f"mailto:{','.join(quote(a, safe='@') for a in to)}?subject={quote(subject, safe='')}&body={quote(body, safe='')}"


@tool("draft_email", "organizer", "Open a new email draft, filled in and ready for the user to review. It is NOT sent.",
      {"to": {"type": "string", "description": "Addresses, comma-separated"}, "subject": {"type": "string"},
       "body": {"type": "string"}}, ["subject", "body"])
async def draft_email(args: dict, ctx: Ctx) -> Result:
    to = [a.strip() for a in re.split(r"[,;]", args.get("to") or "") if a.strip()]
    subject, body = args["subject"], args["body"]
    done = f'Draft "{subject}" is open in {{}}{" to " + ", ".join(to) if to else ""}. It has not been sent.'
    if has_outlook():
        await asyncio.to_thread(_outlook.run, _draft, "; ".join(to), subject, body, timeout=60)
        return Result(done.format("Outlook"))
    link = mailto(to, subject, body.replace("\r\n", "\n").replace("\n", "\r\n"))
    if len(link) > 1900:                                   # Windows cuts long links off
        await asyncio.to_thread(system.write_clipboard, body)
        await asyncio.to_thread(system.open_target, mailto(to, subject, ""))
        return Result(done.format("the mail app") + " The text was too long to fill in, so it's on the clipboard: the user can paste it (Ctrl+V).")
    await asyncio.to_thread(system.open_target, link)
    return Result(done.format("the mail app"))
