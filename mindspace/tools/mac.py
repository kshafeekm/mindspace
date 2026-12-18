"""The "mac" skill: operate apps on this Mac.

Speed rules baked in (the ideas that make fast computer-use agents fast, adapted to a local model):
  - read the window as text (accessibility) instead of a screenshot;
  - press buttons and fill fields directly through accessibility, without moving the mouse;
  - every action returns a fresh look at the window, so the AI doesn't spend a turn looking;
  - menus by path ("File > New Window") and keyboard shortcuts beat hunting for buttons.
"""

from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path

from AppKit import NSPasteboard, NSPasteboardTypeString
from ApplicationServices import AXUIElementCopyAttributeValue, AXUIElementCreateSystemWide

from . import mac_ax, mac_input, mac_screen
from .registry import Ctx, Result, tool
from .safety import RISKY_KEYS, Blocked, check_path, classify_label, is_mindspace_url, is_mindspace_window, return_risk

_snaps: dict[str, mac_ax.Snapshot] = {}   # each AI's latest look, so element numbers mean something


async def _look(ctx: Ctx, app=None, settle: float = 0.0) -> mac_ax.Snapshot:
    if settle:
        await asyncio.sleep(settle)
    snap = await asyncio.to_thread(mac_ax.observe, app)
    if is_mindspace_window(snap.app_name, snap.window_title):
        _snaps.pop(ctx.agent, None)
        raise Blocked("The window in front is Mindspace itself, which the AIs don't operate. Open the app you need with open_app.")
    _snaps[ctx.agent] = snap
    return snap


def _element(ctx: Ctx, n: int) -> mac_ax.Element:
    snap = _snaps.get(ctx.agent)
    if snap is None:
        raise ValueError("Look at the screen first (the look tool), then use the element numbers it gives.")
    if not 1 <= n <= len(snap.elements):
        raise ValueError(f"There's no element [{n}] in your latest look ({len(snap.elements)} elements). Look again.")
    return snap.elements[n - 1]


def _app_of(ctx: Ctx):
    snap = _snaps.get(ctx.agent)
    from AppKit import NSRunningApplication
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(snap.pid) if snap else None
    return app or mac_ax.frontmost()


async def _bring_front(app) -> None:
    """Keystrokes go to whichever app is in front. Make sure that's the app this AI is working in,
    so a click elsewhere (by you, or a notification) can't send its typing into the wrong window,
    and that the window isn't Mindspace itself (say you switched that browser's tab to it)."""
    if app is not None and is_mindspace_window(app.localizedName() or "", await asyncio.to_thread(mac_ax.window_title, app)):
        raise Blocked("That window is showing Mindspace itself, which the AIs don't operate. Nothing was typed.")
    if app is None or await asyncio.to_thread(mac_ax.is_front, app):
        return
    await asyncio.to_thread(mac_ax.activate, app)
    for _ in range(20):
        await asyncio.sleep(0.05)
        if await asyncio.to_thread(mac_ax.is_front, app):
            await asyncio.sleep(0.1)   # let it finish taking keyboard focus
            return
    front = mac_ax.frontmost()
    raise ValueError(f"{app.localizedName()} wouldn't come to the front "
                     f"({front.localizedName() if front else 'another app'} is in front), so nothing was typed. Look again.")


async def _check_return(ctx: Ctx, app_name: str, text: str = "") -> None:
    risk = return_risk(app_name)
    if risk == "send":
        await ctx.approve("send", f"Press Return in {app_name} (this sends)", detail=text[:500], source=app_name)
    elif risk == "shell":
        await ctx.approve("shell", f"Run a command in {app_name}", detail=text[:500] or "(whatever is typed there)", source=app_name)


def _need_ax() -> None:
    if not mac_ax.trusted():
        raise PermissionError("Accessibility is off for the app running Mindspace. Turn it on in System Settings → "
                              "Privacy & Security → Accessibility.")


def _after(snap: mac_ax.Snapshot, did: str) -> Result:
    return Result(f"{did}\n\nNow:\n{snap.render()}", ui={"app": snap.app_name})


@tool("look", "mac", "Read the front window of an app as a numbered list of its controls and text (fast, no screenshot). "
      "Use the numbers with click and type. Optionally name an app to read instead of the frontmost one.",
      {"app": {"type": "string", "description": "App name, e.g. \"Safari\". Default: the frontmost app."}})
async def look(args: dict, ctx: Ctx) -> Result:
    _need_ax()
    app = None
    if args.get("app"):
        app = mac_ax.app_by_name(args["app"])
        if app is None:
            return Result(f"{args['app']} isn't running. Open it with open_app.", ok=False)
    snap = await _look(ctx, app)
    return Result(snap.render(), ui={"app": snap.app_name})


@tool("open_app", "mac", "Open (or switch to) an app by name, and read its window.",
      {"name": {"type": "string", "description": "e.g. \"TextEdit\", \"Notes\", \"System Settings\""}}, ["name"])
async def open_app(args: dict, ctx: Ctx) -> Result:
    _need_ax()
    name = args["name"].strip()
    proc = await asyncio.create_subprocess_exec("open", "-a", name, stdout=asyncio.subprocess.DEVNULL,
                                                stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    if proc.returncode:
        return Result(f"Couldn't open {name!r}: {err.decode(errors='replace').strip()}", ok=False)
    app = None
    for _ in range(40):   # wait until it's in front with a window (up to ~4 s)
        app = mac_ax.app_by_name(name)
        if app is not None:
            if not mac_ax.is_front(app):
                mac_ax.activate(app)
            if mac_ax.is_front(app):
                snap = await _look(ctx, app)
                if snap.window_title != "(no window open)" or _ >= 25:
                    return _after(snap, f"Opened {app.localizedName()}.")
        await asyncio.sleep(0.1)
    snap = await _look(ctx, app)
    return _after(snap, f"Opened {name}.")


@tool("click", "mac", "Click an element from your latest look (by number), or a point on screen. Buttons are pressed "
      "directly without moving the mouse when possible.",
      {"element": {"type": "integer", "description": "Element number from look"},
       "x": {"type": "number"}, "y": {"type": "number"},
       "double": {"type": "boolean", "description": "Double-click"},
       "right": {"type": "boolean", "description": "Right-click (context menu)"}}, gui=True)
async def click(args: dict, ctx: Ctx) -> Result:
    _need_ax()
    if "element" in args:
        el = _element(ctx, int(args["element"]))
        app = _app_of(ctx)
        await _check_click(ctx, el.label or el.value, app.localizedName() or "")
        plain = not args.get("double") and not args.get("right")
        if plain and el.role not in ("AXRow", "AXCell", "AXOutlineRow", "AXStaticText") and await asyncio.to_thread(mac_ax.press, el.ref):
            return _after(await _look(ctx, app, 0.3), f'Pressed {el.kind} "{el.label}".')
        if not el.center:
            return Result("That element has no position on screen; try another way (menu or keys).", ok=False)
        x, y = el.center
        where = f'{el.kind} "{el.label}"'
    elif "x" in args and "y" in args:
        x, y, where = float(args["x"]), float(args["y"]), f"({args['x']}, {args['y']})"
        app = mac_ax.frontmost()
    else:
        return Result("Give an element number, or x and y.", ok=False)
    await asyncio.to_thread(mac_input.click, x, y, "right" if args.get("right") else "left", 2 if args.get("double") else 1)
    snap = await _look(ctx, app, 0.35)
    return Result(f"Clicked {where}.\n\nNow:\n{snap.render()}", ui={"click": [x, y], "app": snap.app_name})


async def _check_click(ctx: Ctx, label: str, app_name: str) -> None:
    cat = classify_label(label)
    if cat:
        await ctx.approve(cat, f'Click "{label}" in {app_name}', source=app_name)


def _focused_is_secure() -> bool:
    err, el = AXUIElementCopyAttributeValue(AXUIElementCreateSystemWide(), "AXFocusedUIElement", None)
    if err or el is None:
        return False
    err, sub = AXUIElementCopyAttributeValue(el, "AXSubrole", None)
    return sub == "AXSecureTextField"


@tool("type", "mac", "Type text, into an element from your latest look (by number) or wherever the cursor is. "
      "If the element already has text, the new text goes in at the cursor; set replace to overwrite it instead. "
      "Use \\n for new lines (a look shows line breaks as ⏎). Set submit to press Return afterwards.",
      {"text": {"type": "string"}, "element": {"type": "integer"},
       "replace": {"type": "boolean", "description": "Replace the element's current text instead of adding to it"},
       "submit": {"type": "boolean", "description": "Press Return after typing"}}, ["text"], gui=True)
async def type_(args: dict, ctx: Ctx) -> Result:
    _need_ax()
    text = args["text"]
    app = _app_of(ctx)
    app_name = app.localizedName() or ""
    how = "Typed"
    if "element" in args:
        el = _element(ctx, int(args["element"]))
        if el.secure:
            raise Blocked("That's a password field. The AIs never type passwords: ask the user to do it.")
        # Filling the value directly is fastest, but it replaces everything, so only when that's wanted.
        fillable = el.role in ("AXTextArea",) or (el.role in ("AXTextField", "AXComboBox") and "\n" not in text)
        set_ok = fillable and (args.get("replace") or not el.value) and \
            await asyncio.to_thread(mac_ax.set_value, el.ref, text)
        if not set_ok:
            if "\n" in text or "\r" in text:
                await _check_return(ctx, app_name, text)
            await _bring_front(app)
            await asyncio.to_thread(mac_ax.focus, el.ref)
            await asyncio.sleep(0.05)
            if _focused_is_secure():
                raise Blocked("That's a password field. The AIs never type passwords: ask the user to do it.")
            await asyncio.to_thread(mac_input.type_text, text)
        else:
            how = "Filled in"
        where = f' into {el.kind} "{el.label}"'
    else:
        if "\n" in text or "\r" in text:
            await _check_return(ctx, app_name, text)
        await _bring_front(app)
        if _focused_is_secure():
            raise Blocked("The cursor is in a password field. The AIs never type passwords: ask the user to do it.")
        await asyncio.to_thread(mac_input.type_text, text)
        where = ""
    if args.get("submit"):
        await _check_return(ctx, app_name, text)
        await _bring_front(app)
        await asyncio.to_thread(mac_input.key, "return")
    snap = await _look(ctx, app, 0.25)
    return _after(snap, f"{how} {len(text)} characters{where}{' and pressed Return' if args.get('submit') else ''}.")


@tool("keys", "mac", "Press a key or shortcut in the front app, e.g. \"cmd+n\", \"cmd+shift+t\", \"return\", \"escape\", \"tab\", \"down\".",
      {"combo": {"type": "string"}}, ["combo"], gui=True)
async def keys(args: dict, ctx: Ctx) -> Result:
    combo = mac_input.normalize_combo(args["combo"])
    app = _app_of(ctx)
    app_name = app.localizedName() or ""
    if combo in RISKY_KEYS:
        await ctx.approve(RISKY_KEYS[combo], f"Press {combo} in {app_name}", source=app_name)
    elif combo in ("return", "enter"):
        await _check_return(ctx, app_name)
    await _bring_front(app)
    await asyncio.to_thread(mac_input.key, combo)
    snap = await _look(ctx, None, 0.3)
    return _after(snap, f"Pressed {combo}.")


@tool("menu", "mac", "Choose a menu item in the front app by its path, e.g. \"File > New Window\" or \"Format > Font > Bold\". "
      "With just a menu name (\"Edit\") it lists that menu's items.",
      {"path": {"type": "string"}}, ["path"], gui=True)
async def menu(args: dict, ctx: Ctx) -> Result:
    _need_ax()
    app = _app_of(ctx)
    parts = [p.strip() for p in re.split(r">|›|→|/", args["path"]) if p.strip()]
    if len(parts) == 1:
        items = await asyncio.to_thread(mac_ax.menu_titles, app, parts[0])
        return Result(f"{parts[0]} menu: " + (", ".join(items) if items else "(not found)"), ok=bool(items))
    item = await asyncio.to_thread(mac_ax.menu_item, app, parts)
    if item is None:
        items = await asyncio.to_thread(mac_ax.menu_titles, app, parts[0])
        return Result(f"No menu item {' > '.join(parts)!r}. {parts[0]} has: {', '.join(items) or '(menu not found)'}", ok=False)
    await _check_click(ctx, parts[-1], app.localizedName() or "")
    mac_ax.activate(app)
    if not await asyncio.to_thread(mac_ax.press, item):
        return Result("That menu item couldn't be chosen (it may be disabled right now).", ok=False)
    return _after(await _look(ctx, app, 0.35), f"Chose {' > '.join(parts)}.")


@tool("scroll", "mac", "Scroll the front window (or over an element).",
      {"direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
       "amount": {"type": "integer", "description": "Lines, default 5"}, "element": {"type": "integer"}},
      ["direction"], gui=True)
async def scroll(args: dict, ctx: Ctx) -> Result:
    n = int(args.get("amount") or 5)
    d = args["direction"]
    at = _element(ctx, int(args["element"])).center if "element" in args else None
    dy = n if d == "up" else -n if d == "down" else 0
    dx = n if d == "left" else -n if d == "right" else 0
    await asyncio.to_thread(mac_input.scroll, dy, dx, at)
    return _after(await _look(ctx, None, 0.25), f"Scrolled {d}.")


@tool("screenshot", "mac", "Take a screenshot of the front window (or a named app's window) to SEE it. Slower than look: "
      "use it when look shows few controls (games, canvases, image content) or to check something visual.",
      {"app": {"type": "string"}})
async def screenshot(args: dict, ctx: Ctx) -> Result:
    app = mac_ax.app_by_name(args["app"]) if args.get("app") else mac_ax.frontmost()
    if app is None:
        return Result(f"{args['app']} isn't running.", ok=False)
    data, url = await mac_screen.capture(app.processIdentifier())
    return Result(f"Screenshot of {app.localizedName()} (attached). Screen coordinates for clicks come from look; "
                  "a screenshot shows what's there.", image=data, ui={"image": url, "app": app.localizedName()})


@tool("apps", "mac", "List the apps that are open, and which one is in front.")
async def apps(args: dict, ctx: Ctx) -> Result:
    names = await asyncio.to_thread(mac_ax.running_apps)
    return Result(f"In front: {mac_ax.frontmost().localizedName()}\nOpen: {', '.join(names)}")


@tool("open_url", "mac", "Open a web address in the user's default browser.", {"url": {"type": "string"}}, ["url"])
async def open_url(args: dict, ctx: Ctx) -> Result:
    url = args["url"].strip()
    if is_mindspace_url(url):
        raise Blocked("That's Mindspace's own address. The AIs don't open or operate Mindspace itself.")
    if not re.match(r"^https?://", url, re.I):
        if re.match(r"^[\w.-]+\.[a-z]{2,}(/|$)", url, re.I):
            url = "https://" + url
        else:
            await ctx.approve("open", f"Open the link {url[:200]}", detail="Links that aren't web pages can make apps do things.")
    await _run("open", url)
    _snaps.pop(ctx.agent, None)
    return Result(f"Opened {url} in the default browser.")


_EXEC_EXT = {".app", ".command", ".sh", ".pkg", ".dmg", ".tool", ".workflow", ".scpt", ".applescript", ".terminal", ".jar", ".py"}


@tool("open_file", "mac", "Open a file or folder with its default app (folders open in Finder).",
      {"path": {"type": "string"}}, ["path"])
async def open_file(args: dict, ctx: Ctx) -> Result:
    p = Path(os.path.expanduser(args["path"])).resolve()
    check_path(str(p))
    if not p.exists():
        return Result(f"{p} doesn't exist.", ok=False)
    if p.suffix.lower() in _EXEC_EXT or (p.is_file() and os.access(p, os.X_OK)):
        await ctx.approve("open", f"Open {p.name}", detail=f"{p} is an app, installer or script: opening it runs it.")
    await _run("open", str(p))
    _snaps.pop(ctx.agent, None)
    return Result(f"Opened {p}.")


@tool("clipboard", "mac", "Read the clipboard, or put text on it (give text).", {"text": {"type": "string"}})
async def clipboard(args: dict, ctx: Ctx) -> Result:
    pb = NSPasteboard.generalPasteboard()
    if "text" in args:
        pb.clearContents()
        pb.setString_forType_(args["text"], NSPasteboardTypeString)
        return Result(f"Copied {len(args['text'])} characters to the clipboard.")
    s = pb.stringForType_(NSPasteboardTypeString) or ""
    return Result(f"Clipboard ({len(s)} characters):\n{s[:4000]}" if s else "The clipboard has no text.")


@tool("wait", "mac", "Wait a moment for something to finish loading (max 10 seconds), then look again.",
      {"seconds": {"type": "number"}}, ["seconds"])
async def wait(args: dict, ctx: Ctx) -> Result:
    await asyncio.sleep(max(0.1, min(10.0, float(args["seconds"]))))
    return _after(await _look(ctx), "Waited.")


async def _run(*cmd: str) -> None:
    proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    if proc.returncode:
        raise RuntimeError(err.decode(errors="replace").strip() or f"{cmd[0]} failed")
