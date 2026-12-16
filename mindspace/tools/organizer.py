"""The "organizer" skill: Calendar and Reminders (through EventKit, Apple's own framework), Notes,
and drafting emails in Mail.

Drafts only: an email is opened ready to send, and sending it is a separate step that asks you.
macOS asks once for Calendar, Reminders, Notes and Mail access the first time each is used.
"""

from __future__ import annotations

import asyncio
import threading
from datetime import datetime, timedelta

import EventKit
from Foundation import NSDate

from .registry import Ctx, Result, tool

_store = None


def _ekstore():
    global _store
    if _store is None:
        _store = EventKit.EKEventStore.alloc().init()
    return _store


def _access(kind: int) -> bool:
    """Ask macOS for full access to events or reminders (a one-time prompt) and wait for the answer."""
    status = EventKit.EKEventStore.authorizationStatusForEntityType_(kind)
    if status == 3:   # full access
        return True
    if status in (1, 2):   # restricted / denied
        return False
    done, result = threading.Event(), [False]

    def handler(granted, error):
        result[0] = bool(granted)
        done.set()

    store = _ekstore()
    if kind == EventKit.EKEntityTypeEvent:
        store.requestFullAccessToEventsWithCompletion_(handler)
    else:
        store.requestFullAccessToRemindersWithCompletion_(handler)
    done.wait(120)
    return result[0]


def _nsdate(d: datetime) -> NSDate:
    return NSDate.dateWithTimeIntervalSince1970_(d.timestamp())


def _pydate(d) -> datetime | None:
    return datetime.fromtimestamp(d.timeIntervalSince1970()) if d is not None else None


def _parse_when(s: str) -> datetime:
    s = s.strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    raise ValueError(f"Use a date like 2026-12-16 14:30, not {s!r}.")


@tool("calendar_events", "organizer", "List calendar events from today (or a start date) for a number of days.",
      {"days": {"type": "integer", "description": "Default 1"}, "start": {"type": "string", "description": "YYYY-MM-DD, default today"}})
async def calendar_events(args: dict, ctx: Ctx) -> Result:
    if not await asyncio.to_thread(_access, EventKit.EKEntityTypeEvent):
        return Result("No access to Calendar. Allow it in System Settings → Privacy & Security → Calendars.", ok=False)
    start = _parse_when(args["start"]) if args.get("start") else datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=max(1, min(31, int(args.get("days") or 1))))
    store = _ekstore()
    pred = store.predicateForEventsWithStartDate_endDate_calendars_(_nsdate(start), _nsdate(end), None)
    events = sorted(store.eventsMatchingPredicate_(pred) or [], key=lambda e: e.startDate().timeIntervalSince1970())
    if not events:
        return Result(f"No events between {start:%a %d %b} and {end:%a %d %b}.")
    lines = []
    for e in events[:60]:
        s, f = _pydate(e.startDate()), _pydate(e.endDate())
        when = f"{s:%a %d %b} (all day)" if e.isAllDay() else f"{s:%a %d %b %H:%M}–{f:%H:%M}"
        where = f" @ {e.location()}" if e.location() else ""
        lines.append(f"- {when}: {e.title()}{where} [{e.calendar().title()}]")
    return Result("\n".join(lines))


@tool("add_event", "organizer", "Add an event to the default calendar.",
      {"title": {"type": "string"}, "start": {"type": "string", "description": "YYYY-MM-DD HH:MM"},
       "minutes": {"type": "integer", "description": "Length, default 60"}, "location": {"type": "string"},
       "notes": {"type": "string"}}, ["title", "start"])
async def add_event(args: dict, ctx: Ctx) -> Result:
    if not await asyncio.to_thread(_access, EventKit.EKEntityTypeEvent):
        return Result("No access to Calendar.", ok=False)
    store = _ekstore()
    start = _parse_when(args["start"])
    ev = EventKit.EKEvent.eventWithEventStore_(store)
    ev.setTitle_(args["title"])
    ev.setStartDate_(_nsdate(start))
    ev.setEndDate_(_nsdate(start + timedelta(minutes=int(args.get("minutes") or 60))))
    if args.get("location"):
        ev.setLocation_(args["location"])
    if args.get("notes"):
        ev.setNotes_(args["notes"])
    ev.setCalendar_(store.defaultCalendarForNewEvents())
    ok, err = store.saveEvent_span_commit_error_(ev, EventKit.EKSpanThisEvent, True, None)
    return Result(f"Added \"{args['title']}\" on {start:%a %d %b %H:%M}." if ok else f"Couldn't add it: {err}", ok=bool(ok))


@tool("reminders", "organizer", "List open reminders.", {"list": {"type": "string", "description": "Only this list"}})
async def reminders(args: dict, ctx: Ctx) -> Result:
    if not await asyncio.to_thread(_access, EventKit.EKEntityTypeReminder):
        return Result("No access to Reminders. Allow it in System Settings → Privacy & Security → Reminders.", ok=False)
    store = _ekstore()
    pred = store.predicateForIncompleteRemindersWithDueDateStarting_ending_calendars_(None, None, None)
    done, found = threading.Event(), []

    def got(items):
        found.extend(items or [])
        done.set()

    store.fetchRemindersMatchingPredicate_completion_(pred, got)
    await asyncio.to_thread(done.wait, 20)
    want = (args.get("list") or "").lower()
    items = [r for r in found if not want or r.calendar().title().lower() == want]
    if not items:
        return Result("No open reminders.")
    lines = []
    for r in items[:80]:
        due = r.dueDateComponents()
        due_s = f" (due {due.year()}-{due.month():02d}-{due.day():02d})" if due is not None and due.year() < 10000 else ""
        lines.append(f"- {r.title()}{due_s} [{r.calendar().title()}]")
    return Result("\n".join(lines))


@tool("add_reminder", "organizer", "Add a reminder.", {"title": {"type": "string"}, "notes": {"type": "string"}}, ["title"])
async def add_reminder(args: dict, ctx: Ctx) -> Result:
    if not await asyncio.to_thread(_access, EventKit.EKEntityTypeReminder):
        return Result("No access to Reminders.", ok=False)
    store = _ekstore()
    r = EventKit.EKReminder.reminderWithEventStore_(store)
    r.setTitle_(args["title"])
    if args.get("notes"):
        r.setNotes_(args["notes"])
    r.setCalendar_(store.defaultCalendarForNewReminders())
    ok, err = store.saveReminder_commit_error_(r, True, None)
    return Result(f"Added the reminder \"{args['title']}\"." if ok else f"Couldn't: {err}", ok=bool(ok))


async def _osascript(lines: list[str], *argv: str) -> str:
    """Run AppleScript with the values passed as arguments (never pasted into the script text)."""
    cmd = ["osascript"]
    for line in ["on run argv", *lines, "end run"]:
        cmd += ["-e", line]
    proc = await asyncio.create_subprocess_exec(*cmd, *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await asyncio.wait_for(proc.communicate(), 60)
    if proc.returncode:
        raise RuntimeError(err.decode(errors="replace").strip())
    return out.decode(errors="replace").strip()


@tool("new_note", "organizer", "Create a note in Notes.", {"title": {"type": "string"}, "body": {"type": "string"}}, ["title", "body"])
async def new_note(args: dict, ctx: Ctx) -> Result:
    html = "<h1>{}</h1>{}".format(_html(args["title"]), "".join(f"<div>{_html(line) or '<br>'}</div>" for line in args["body"].split("\n")))
    await _osascript(['tell application "Notes" to make new note with properties {body:item 1 of argv}'], html)
    return Result(f"Created the note \"{args['title']}\".")


@tool("draft_email", "organizer", "Open a new email draft in Mail, filled in and ready for the user to review. It is NOT sent.",
      {"to": {"type": "string", "description": "Addresses, comma-separated"}, "subject": {"type": "string"},
       "body": {"type": "string"}}, ["subject", "body"])
async def draft_email(args: dict, ctx: Ctx) -> Result:
    lines = ['tell application "Mail"',
             'set m to make new outgoing message with properties {subject:item 1 of argv, content:item 2 of argv, visible:true}',
             'set AppleScript\'s text item delimiters to ","',
             'repeat with a in text items of (item 3 of argv)',
             'if length of (a as text) > 0 then tell m to make new to recipient at end of to recipients with properties {address:(a as text)}',
             'end repeat',
             'activate',
             'end tell']
    to = ",".join(a.strip() for a in (args.get("to") or "").split(",") if a.strip())
    await _osascript(lines, args["subject"], args["body"], to)
    return Result(f"Draft \"{args['subject']}\" is open in Mail{' to ' + to if to else ''}. It has not been sent.")


def _html(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
