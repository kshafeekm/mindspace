"""The "computer" skill: operate apps on this computer, through the modules desktop.py picks for it.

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

from .. import host
from .desktop import hands, screen, system, ui
from .registry import Ctx, Result, tool
from .safety import Blocked, check_path, classify_label, is_mindspace_url, is_mindspace_window, key_risk, plain_path, return_risk
from .snapshot import NO_WINDOW, Element, Snapshot

_snaps: dict[str, Snapshot] = {}   # each AI's latest look, so element numbers mean something


async def _refuse(app, title: str | None = None) -> None:
    """Some windows are never operated: Mindspace's own, and (on Windows) the Run box."""
    if title is None:
        title = await asyncio.to_thread(ui.window_title, app)
    if is_mindspace_window(ui.names_of(app), title):
        raise Blocked("The window in front is Mindspace itself, which the AIs don't operate. Nothing was typed or clicked. "
                      "Open the app you need with open_app.")
    if why := ui.off_limits(app):
        raise Blocked(why)


async def _look(ctx: Ctx, app=None, settle: float = 0.0) -> Snapshot:
    if settle:
        await asyncio.sleep(settle)
    snap = await asyncio.to_thread(ui.observe, app)
    try:
        await _refuse(snap.app, snap.window_title)
    except Blocked:
        _snaps.pop(ctx.agent, None)
        raise
    _snaps[ctx.agent] = snap
    return snap


def _element(ctx: Ctx, n: int) -> Element:
    snap = _snaps.get(ctx.agent)
    if snap is None:
        raise ValueError("Look at the screen first (the look tool), then use the element numbers it gives.")
    if not 1 <= n <= len(snap.elements):
        raise ValueError(f"There's no element [{n}] in your latest look ({len(snap.elements)} elements). Look again.")
    return snap.elements[n - 1]


def _app_of(ctx: Ctx):
    snap = _snaps.get(ctx.agent)
    app = (ui.app_of(snap) if snap else None) or ui.frontmost()
    if app is None:
        raise ValueError("No app is open. Open one with open_app.")
    return app


async def _bring_front(app) -> None:
    """Keystrokes go to whichever app is in front. Make sure that's the app this AI is working in,
    so a click elsewhere (by you, or a notification) can't send its typing into the wrong window,
    and that the window isn't Mindspace itself (say you switched that browser's tab to it)."""
    await _refuse(app)
    if await asyncio.to_thread(ui.is_front, app):
        return
    await asyncio.to_thread(ui.activate, app)
    for _ in range(20):
        await asyncio.sleep(0.05)
        if await asyncio.to_thread(ui.is_front, app):
            await asyncio.sleep(0.1)   # let it finish taking keyboard focus
            return
    front = ui.frontmost()
    raise ValueError(f"{ui.name_of(app)} wouldn't come to the front "
                     f"({ui.name_of(front) if front else 'another app'} is in front), so nothing was typed. Look again.")


async def _check_return(ctx: Ctx, app, text: str = "") -> None:
    name, risk = ui.name_of(app), return_risk(*ui.names_of(app))
    if risk == "send":
        await ctx.approve("send", f"Press Return in {name} (this sends)", detail=text[:500], source=name)
    elif risk == "shell":
        await ctx.approve("shell", f"Run a command in {name}", detail=text[:500] or "(whatever is typed there)", source=name)


def _after(snap: Snapshot, did: str) -> Result:
    return Result(f"{did}\n\nNow:\n{snap.render()}", ui={"app": snap.app_name})


@tool("look", "computer", "Read the front window of an app as a numbered list of its controls and text (fast, no screenshot). "
      "Use the numbers with click and type. Optionally name an app to read instead of the frontmost one.",
      {"app": {"type": "string", "description": "App name. Default: the frontmost app."}})
async def look(args: dict, ctx: Ctx) -> Result:
    ui.check()
    app = None
    if args.get("app"):
        app = ui.app_by_name(args["app"])
        if app is None:
            return Result(f"{args['app']} isn't running. Open it with open_app.", ok=False)
    snap = await _look(ctx, app)
    return Result(snap.render(), ui={"app": snap.app_name})


@tool("open_app", "computer", "Open (or switch to) an app by name, and read its window.",
      {"name": {"type": "string", "description": f"e.g. \"{host.EDITOR}\", \"Calculator\", \"{host.FILE_MANAGER}\""}}, ["name"])
async def open_app(args: dict, ctx: Ctx) -> Result:
    ui.check()
    name = args["name"].strip()
    try:
        find = await asyncio.to_thread(system.launch, name)
    except ValueError as e:
        return Result(str(e), ok=False)
    app = None
    for i in range(40):   # wait until it's in front with a window (up to ~4 s)
        app = await asyncio.to_thread(find)
        if app is not None:
            if not await asyncio.to_thread(ui.is_front, app):
                await asyncio.to_thread(ui.activate, app)
            if await asyncio.to_thread(ui.is_front, app):
                snap = await _look(ctx, app)
                if snap.window_title != NO_WINDOW or i >= 25:
                    return _after(snap, f"Opened {ui.name_of(app)}.")
        await asyncio.sleep(0.1)
    if app is None:
        return Result(f"Started {name}, but it hasn't shown a window yet. Wait a moment, then use look.", ok=False)
    return _after(await _look(ctx, app), f"Opened {name}.")


@tool("click", "computer", "Click an element from your latest look (by number), or a point on screen. Buttons are pressed "
      "directly without moving the mouse when possible.",
      {"element": {"type": "integer", "description": "Element number from look"},
       "x": {"type": "number"}, "y": {"type": "number"},
       "double": {"type": "boolean", "description": "Double-click"},
       "right": {"type": "boolean", "description": "Right-click (context menu)"}}, gui=True)
async def click(args: dict, ctx: Ctx) -> Result:
    ui.check()
    if "element" in args:
        el = _element(ctx, int(args["element"]))
        app = _app_of(ctx)
        await _refuse(app)
        await _check_click(ctx, el.label or el.value, ui.name_of(app))
        plain = not args.get("double") and not args.get("right")
        if plain and el.pressable and await asyncio.to_thread(ui.press, el.ref):
            return _after(await _look(ctx, app, 0.3), f'Pressed {el.kind} "{el.label}".')
        if not el.center:
            return Result("That element has no position on screen; try another way (menu or keys).", ok=False)
        x, y = el.center
        where = f'{el.kind} "{el.label}"'
    elif "x" in args and "y" in args:
        x, y, where = float(args["x"]), float(args["y"]), f"({args['x']}, {args['y']})"
        app = ui.frontmost()
        under, title = await asyncio.to_thread(ui.window_at, x, y)       # what the click would really land on
        if under is not None:
            await _refuse(under, title)
    else:
        return Result("Give an element number, or x and y.", ok=False)
    if "element" in args and not await asyncio.to_thread(ui.is_front, app):
        await _bring_front(app)          # a click lands on whatever is on top at that spot
    await asyncio.to_thread(hands.click, x, y, "right" if args.get("right") else "left", 2 if args.get("double") else 1)
    snap = await _look(ctx, app, 0.35)
    return Result(f"Clicked {where}.\n\nNow:\n{snap.render()}", ui={"click": [x, y], "app": snap.app_name})


async def _check_click(ctx: Ctx, label: str, app_name: str) -> None:
    cat = classify_label(label)
    if cat:
        await ctx.approve(cat, f'Click "{label}" in {app_name}', source=app_name)


@tool("type", "computer", "Type text, into an element from your latest look (by number) or wherever the cursor is. "
      "If the element already has text, the new text goes in at the cursor; set replace to overwrite it instead. "
      "Use \\n for new lines (a look shows line breaks as ⏎). Set submit to press Return afterwards. "
      "In Calculator, type the whole sum (e.g. 12*3.5=) instead of pressing its buttons.",
      {"text": {"type": "string"}, "element": {"type": "integer"},
       "replace": {"type": "boolean", "description": "Replace the element's current text instead of adding to it"},
       "submit": {"type": "boolean", "description": "Press Return after typing"}}, ["text"], gui=True)
async def type_(args: dict, ctx: Ctx) -> Result:
    ui.check()
    text = args["text"]
    app = _app_of(ctx)
    await _refuse(app)
    how = "Typed"
    if "element" in args:
        el = _element(ctx, int(args["element"]))
        if el.secure:
            raise Blocked("That's a password field. The AIs never type passwords: ask the user to do it.")
        # Filling the value directly is fastest, but it replaces everything, so only when that's wanted.
        fillable = el.fill == "text" or (el.fill == "line" and "\n" not in text)
        set_ok = fillable and (args.get("replace") or not el.value) and \
            await asyncio.to_thread(ui.set_value, el.ref, text)
        if not set_ok:
            if "\n" in text or "\r" in text:
                await _check_return(ctx, app, text)
            await _bring_front(app)
            await asyncio.to_thread(ui.focus, el.ref)
            await asyncio.sleep(0.05)
            if await asyncio.to_thread(ui.focused_is_secure):
                raise Blocked("That's a password field. The AIs never type passwords: ask the user to do it.")
            await asyncio.to_thread(hands.type_text, text)
        else:
            how = "Filled in"
        where = f' into {el.kind} "{el.label}"'
    else:
        if "\n" in text or "\r" in text:
            await _check_return(ctx, app, text)
        await _bring_front(app)
        if await asyncio.to_thread(ui.focused_is_secure):
            raise Blocked("The cursor is in a password field. The AIs never type passwords: ask the user to do it.")
        await asyncio.to_thread(hands.type_text, text)
        where = ""
    if args.get("submit"):
        await _check_return(ctx, app, text)
        await _bring_front(app)
        await asyncio.to_thread(hands.key, "return")
    snap = await _look(ctx, app, 0.25)
    return _after(snap, f"{how} {len(text)} characters{where}{' and pressed Return' if args.get('submit') else ''}.")


_SHORTCUTS = '"ctrl+n", "ctrl+shift+t", "alt+f4"' if host.WINDOWS else '"cmd+n", "cmd+shift+t"'


@tool("keys", "computer", f"Press a key or shortcut in the front app, e.g. {_SHORTCUTS}, \"return\", \"escape\", \"tab\", \"down\".",
      {"combo": {"type": "string"}}, ["combo"], gui=True)
async def keys(args: dict, ctx: Ctx) -> Result:
    combo = hands.normalize_combo(args["combo"])
    app = _app_of(ctx)
    if risk := key_risk(combo, *ui.names_of(app)):
        await ctx.approve(risk, f"Press {combo} in {ui.name_of(app)}", source=ui.name_of(app))
    elif combo in ("return", "enter"):
        await _check_return(ctx, app)
    await _bring_front(app)
    await asyncio.to_thread(hands.key, combo)
    snap = await _look(ctx, None, 0.3)
    return _after(snap, f"Pressed {combo}.")


@tool("menu", "computer", "Choose a menu item in the front app by its path, e.g. \"File > New Window\" or \"Format > Font > Bold\". "
      "With just a menu name (\"Edit\") it lists that menu's items."
      + (" Only for apps that show a menu bar; a look lists them after Menus." if host.WINDOWS else ""),
      {"path": {"type": "string"}}, ["path"], gui=True)
async def menu(args: dict, ctx: Ctx) -> Result:
    ui.check()
    app = _app_of(ctx)
    await _bring_front(app)
    parts = [p.strip() for p in re.split(r">|›|→|/", args["path"]) if p.strip()]
    if not parts:
        return Result("Give a menu path, e.g. \"File > New\".", ok=False)
    if len(parts) == 1:
        items = await asyncio.to_thread(ui.menu_titles, app, parts[0])
        return Result(f"{parts[0]} menu: " + (", ".join(items) if items else "(not found)"), ok=bool(items))
    item = await asyncio.to_thread(ui.menu_item, app, parts)
    if item is None:
        items = await asyncio.to_thread(ui.menu_titles, app, parts[0])
        return Result(f"No menu item {' > '.join(parts)!r}. {parts[0]} has: {', '.join(items) or '(menu not found)'}", ok=False)
    title = await asyncio.to_thread(ui.title_of, item)      # what it really says: "Dele" also finds "Delete"
    risky = next((label for label in (title, parts[-1]) if classify_label(label)), "")
    if risky:
        await asyncio.to_thread(ui.close_menus, app, len(parts) - 1)       # it may wait a while for your answer
        await _check_click(ctx, risky, ui.name_of(app))
        await _bring_front(app)
        item = await asyncio.to_thread(ui.menu_item, app, parts)
        if item is None or await asyncio.to_thread(ui.title_of, item) != title:
            await asyncio.to_thread(ui.close_menus, app, len(parts) - 1)
            return Result("That menu changed while waiting for the answer, so nothing was chosen. Look again.", ok=False)
    if not await asyncio.to_thread(ui.press, item):
        await asyncio.to_thread(ui.close_menus, app, len(parts) - 1)
        return Result("That menu item couldn't be chosen (it may be disabled right now).", ok=False)
    return _after(await _look(ctx, app, 0.35), f"Chose {' > '.join(parts)}.")


@tool("scroll", "computer", "Scroll the front window (or over an element).",
      {"direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
       "amount": {"type": "integer", "description": "Lines, default 5"}, "element": {"type": "integer"}},
      ["direction"], gui=True)
async def scroll(args: dict, ctx: Ctx) -> Result:
    n = int(args.get("amount") or 5)
    d = args["direction"]
    at = _element(ctx, int(args["element"])).center if "element" in args else ui.scroll_point(_app_of(ctx))
    dy = n if d == "up" else -n if d == "down" else 0
    dx = n if d == "left" else -n if d == "right" else 0
    await asyncio.to_thread(hands.scroll, dy, dx, at)
    return _after(await _look(ctx, None, 0.25), f"Scrolled {d}.")


@tool("screenshot", "computer", "Take a screenshot of the front window (or a named app's window) to SEE it. Slower than look: "
      "use it when look shows few controls (games, canvases, image content) or to check something visual.",
      {"app": {"type": "string"}})
async def screenshot(args: dict, ctx: Ctx) -> Result:
    app = await asyncio.to_thread(ui.app_by_name, args["app"]) if args.get("app") else ui.frontmost()
    if app is None:
        return Result(f"{args.get('app') or 'No app'} isn't open.", ok=False)
    data, url = await screen.capture(app)
    return Result(f"Screenshot of {ui.name_of(app)} (attached). Screen coordinates for clicks come from look; "
                  "a screenshot shows what's there.", image=data, ui={"image": url, "app": ui.name_of(app)})


@tool("apps", "computer", "List the apps that are open, and which one is in front.")
async def apps(args: dict, ctx: Ctx) -> Result:
    names, front = await asyncio.to_thread(ui.running_apps), ui.frontmost()
    return Result(f"In front: {ui.name_of(front) if front else '(none)'}\nOpen: {', '.join(names) or '(none)'}")


@tool("open_url", "computer", "Open a web address in the user's default browser.", {"url": {"type": "string"}}, ["url"])
async def open_url(args: dict, ctx: Ctx) -> Result:
    url = args["url"].strip()
    if is_mindspace_url(url):
        raise Blocked("That's Mindspace's own address. The AIs don't open or operate Mindspace itself.")
    if not re.match(r"^https?://", url, re.I):
        if re.match(r"^[\w.-]+\.[a-z]{2,}(/|$)", url, re.I):
            url = "https://" + url
        elif not re.match(r"^[a-z][a-z0-9+.-]+:", url, re.I) or url.lower().startswith("file:"):
            return Result("That isn't a web address. For a file or folder use open_file.", ok=False)
        else:
            await ctx.approve("open", f"Open the link {url[:200]}", detail="Links that aren't web pages can make apps do things.")
    await asyncio.to_thread(system.open_target, url)
    _snaps.pop(ctx.agent, None)
    return Result(f"Opened {url} in the default browser.")


@tool("open_file", "computer", f"Open a file or folder with its default app (folders open in {host.FILE_MANAGER}).",
      {"path": {"type": "string"}}, ["path"])
async def open_file(args: dict, ctx: Ctx) -> Result:
    p = plain_path(args["path"]).resolve()
    check_path(str(p))
    if not p.exists():
        return Result(f"{p} doesn't exist.", ok=False)
    marked = not host.WINDOWS and p.is_file() and os.access(p, os.X_OK)       # on Windows every file is
    if p.suffix.lower() in system.RUNS or marked:
        await ctx.approve("open", f"Open {p.name}", detail=f"{p} is an app, installer or script: opening it runs it.")
    await asyncio.to_thread(system.open_target, str(p))
    _snaps.pop(ctx.agent, None)
    return Result(f"Opened {p}.")


@tool("clipboard", "computer", "Read the clipboard, or put text on it (give text).", {"text": {"type": "string"}})
async def clipboard(args: dict, ctx: Ctx) -> Result:
    if "text" in args:
        await asyncio.to_thread(system.write_clipboard, args["text"])
        return Result(f"Copied {len(args['text'])} characters to the clipboard.")
    s = await asyncio.to_thread(system.read_clipboard)
    return Result(f"Clipboard ({len(s)} characters):\n{s[:4000]}" if s else "The clipboard has no text.")


@tool("wait", "computer", "Wait a moment for something to finish loading (max 10 seconds), then look again.",
      {"seconds": {"type": "number"}}, ["seconds"])
async def wait(args: dict, ctx: Ctx) -> Result:
    await asyncio.sleep(max(0.1, min(10.0, float(args["seconds"]))))
    return _after(await _look(ctx), "Waited.")
