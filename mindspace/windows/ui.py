"""Seeing and operating apps through UI Automation, the interface Windows gives to screen readers.

The same idea as tools/mac_ax.py: instead of a screenshot that a vision model has to study, the AI gets
a short numbered list of the controls in the window, and acts on one by number without moving your
mouse. On Windows the unit is a window rather than an app, because two windows of one program are
usually two different jobs.

Windows asks for no permission, but it does protect programs that run as administrator (and its own
"Do you want to allow…" screen) from ordinary programs like this one. The AIs can't operate those.
"""

from __future__ import annotations

import itertools
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import PureWindowsPath

import psutil

from ..tools.snapshot import NO_WINDOW, Element, Snapshot, clip, pick
from . import api
from .com import ComThread

# Control types (UIAutomationClient.h) worth showing, and how to name them for the model.
_KINDS = {
    50000: "button", 50002: "checkbox", 50003: "combo box", 50004: "text field", 50005: "link", 50007: "row", 50011: "menu item",
    50013: "radio", 50015: "slider", 50016: "stepper", 50019: "tab", 50024: "row", 50029: "row", 50030: "text area",
    50031: "menu button", 50035: "column header",
}
_TEXT = {50020: "text", 50006: "image"}
_BUTTON, _CHECKBOX, _COMBO, _EDIT, _LISTITEM, _MENU, _MENUBAR, _MENUITEM, _RADIO = 50000, 50002, 50003, 50004, 50007, 50009, 50010, 50011, 50013
_SLIDER, _TABITEM, _TEXTTYPE, _TREEITEM, _DATAITEM, _DOCUMENT = 50015, 50019, 50020, 50024, 50029, 50030
_ROWS = {_LISTITEM, _TREEITEM, _DATAITEM}
_CLICK_ONLY = _ROWS | set(_TEXT) | {_EDIT, _DOCUMENT}      # these need a real click: to open, or to put the cursor there
_SKIP = {50014, 50022, 50027, 50037, _MENU}         # scroll bars, tooltips, drag handles, title bars, open menus
_LEAVES = {_BUTTON, _CHECKBOX, _COMBO, _EDIT, 50005, 50006, _RADIO, _SLIDER, 50016, _TABITEM, _TEXTTYPE, 50031, _LISTITEM, _DATAITEM}

# Property and pattern numbers from the same header. For a control that doesn't have one, Windows answers with a
# default ("partly on", "read-only") instead of nothing, so the has_ ones are checked first.
_P = {"rect": 30001, "type": 30003, "name": 30005, "focus": 30008, "focusable": 30009, "enabled": 30010, "help": 30013,
      "password": 30019, "offscreen": 30022, "has_text": 30040, "has_toggle": 30041, "has_value": 30043, "value": 30045, "readonly": 30046,
      "number": 30047, "selected": 30079, "toggle": 30086}
_INVOKE, _VALUE, _EXPAND, _SELECT, _TEXTPATTERN, _TOGGLE, _LEGACY = 10000, 10002, 10005, 10010, 10014, 10015, 10018
_CHILDREN, _DESCENDANTS = 2, 4                       # TreeScope

MAX_WALK = 5000      # elements visited per observation
MAX_SHOW = 220       # elements listed
MAX_DEPTH = 45
MAX_SECONDS = 6.0    # a huge window is cut short rather than waited for
_TIMED_OUT = -2146233083    # UIA_E_TIMEOUT: the app took the action but was slow to say so

# The taskbar, the desktop and Start are windows too, but not apps anyone means by "the app in front".
_SHELL = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW", "NotifyIconOverflowWindow", "TopLevelWindowForOverflowXamlIsland"}
_STORE_FRAME = "ApplicationFrameWindow"             # the frame Windows puts round Store apps
_FRIENDLY = {"explorer": "File Explorer", "windowsterminal": "Windows Terminal", "cmd": "Command Prompt", "applicationframehost": "",
             "searchhost": "Search", "startmenuexperiencehost": "Start"}

_uia = ComThread("ui", "The app isn't answering Windows' accessibility service. Wait a moment and look again, or use a screenshot.")
_own = threading.local()        # the automation object lives on the thread above


# ── apps ─────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class App:
    hwnd: int
    pid: int
    exe: str        # program file name without .exe, lower case
    name: str


_names: dict[str, str] = {}      # program path → its own name


def _describe(hwnd: int) -> App:
    pid = api.pid_of(hwnd)
    title = api.title(hwnd)
    if api.class_name(hwnd) == _STORE_FRAME:          # the frame belongs to Windows; the app is inside it
        inner = next((c for c in api.child_windows(hwnd) if api.class_name(c) == "Windows.UI.Core.CoreWindow" and api.pid_of(c) != pid), 0)
        pid = api.pid_of(inner) if inner else pid
    try:
        path = psutil.Process(pid).exe()
    except (psutil.Error, OSError):
        path = ""
    exe = PureWindowsPath(path).stem.lower()
    if path not in _names:
        _names[path] = _FRIENDLY.get(exe) or (api.description_of(path) if path else "")
    store = api.class_name(hwnd) == _STORE_FRAME
    name = title.rsplit(" - ", 1)[-1] if store and title else _names[path]
    return App(hwnd, pid, exe, name or title or exe or "?")


def _is_app_window(hwnd: int) -> bool:
    if not api.shown(hwnd) or api.class_name(hwnd) in _SHELL:
        return False
    style = api.ex_style(hwnd)
    if style & api.WS_EX_TOOLWINDOW or api.owner(hwnd) and not style & api.WS_EX_APPWINDOW:
        return False
    left, top, right, bottom = api.bounds(hwnd)
    return bool(api.title(hwnd)) and (api.minimized(hwnd) or right - left > 1 and bottom - top > 1)


def app_windows() -> list[int]:
    """Windows you'd see in the Alt+Tab list, front to back."""
    return [h for h in api.top_windows() if _is_app_window(h)]


def check() -> None:
    """Windows needs no permission for this (macOS does)."""


def name_of(app: App) -> str:
    return app.name


def names_of(app: App) -> list[str]:
    """Every name the safety rules should check: the display name can be translated, the program's file name isn't."""
    return [app.name, app.exe]


def app_of(snap: Snapshot) -> App | None:
    app = snap.app
    if app is None:
        return None
    return app if api.exists(app.hwnd) else next((a for a in map(_describe, app_windows()) if a.pid == app.pid), None)


def off_limits(app: App) -> str:
    """The Run box starts any command you type, so the AIs stay out of it. (It's Explorer's only dialog with
    a combo box directly in it, which holds in every language.)"""
    if app.exe == "explorer" and api.class_name(_window_for(app)) == "#32770" and api.direct_child(_window_for(app), "ComboBox"):
        return "That's the Run box, which starts any command. Use open_app for apps, or the shell tool for commands."
    return ""


def app_by_name(name: str) -> App | None:
    want = name.strip().lower().removesuffix(".exe")
    if not want:
        return None
    apps = [(_a, api.title(_a.hwnd).lower()) for _a in map(_describe, app_windows())]
    tests = (lambda a, t: want in (a.name.lower(), a.exe) or t == want,
             lambda a, t: t.endswith(f" - {want}"),
             lambda a, t: want in a.name.lower() or len(want) > 3 and a.exe.startswith(want.replace(" ", "")))
    return next((a for test in tests for a, t in apps if test(a, t)), None)


def frontmost() -> App | None:
    """The window in front. When that's the desktop or the taskbar, the app window just behind it."""
    hwnd = api.foreground()
    if hwnd and api.class_name(hwnd) not in _SHELL:
        return _describe(hwnd)
    return next((_describe(h) for h in app_windows() if not api.minimized(h)), None)


def window_at(x: float, y: float) -> tuple[App | None, str]:
    """The app and title of the window at a point on screen: what a click there would land on."""
    hwnd = api.root_at(x, y)
    return (_describe(hwnd), api.title(hwnd)) if hwnd else (None, "")


def _belongs(hwnd: int, app: App) -> bool:
    """Whether a window is this one, or a dialog it opened."""
    for _ in range(6):
        if not hwnd or hwnd == app.hwnd:
            break
        hwnd = api.owner(hwnd)
    return bool(hwnd) and hwnd == app.hwnd


def _window_for(app: App) -> int:
    """Where typing and clicks for this app go: its dialog, when it has one in front. Never another window of the
    same program: two browser windows are two different jobs."""
    front = api.foreground()
    return front if front and _belongs(front, app) else app.hwnd


def _latest_window(app: App) -> App:
    """What to look at after an action: a window the same program has just put in front counts ("New window")."""
    front = api.foreground()
    if not front or front == app.hwnd or api.class_name(front) in _SHELL:
        return app
    other = _describe(front)
    return other if other.pid == app.pid else app


def is_front(app: App) -> bool:
    front = api.foreground()
    return bool(front) and _belongs(front, app)


def window_title(app: App) -> str:
    return api.title(_window_for(app))


def scroll_point(app: App) -> tuple[float, float]:
    """The middle of the window: on Windows the wheel scrolls whatever is under the pointer."""
    left, top, right, bottom = api.bounds(_window_for(app))
    return ((left + right) / 2, (top + bottom) / 2)


def activate(app: App) -> None:
    """Bring a window to the front. Windows only lets the program that made the last input do that, so a mouse
    event that moves nothing goes first (the way Microsoft's own PowerToys does it)."""
    from . import hands
    hwnd = _window_for(app)
    if api.minimized(hwnd):
        api.restore(hwnd)
    hands.nudge()
    api.set_foreground(hwnd)


def running_apps() -> list[str]:
    return sorted({_describe(h).name for h in app_windows()})


# ── reading a window ─────────────────────────────────────────────────────────────────────
def _automation():
    """The UI Automation object and a request that fetches everything about an element in one call."""
    if not hasattr(_own, "auto"):
        import comtypes.client as cc
        lib = cc.GetModule("UIAutomationCore.dll")
        try:
            auto = cc.CreateObject(lib.CUIAutomation8, interface=lib.IUIAutomation2)
            auto.ConnectionTimeout, auto.TransactionTimeout = 2000, 4000     # ms: an app that hangs is given up on
        except Exception:  # noqa: BLE001 — an older Windows: the first version does everything but the time limits
            auto = cc.CreateObject(lib.CUIAutomation, interface=lib.IUIAutomation)
        ask = auto.CreateCacheRequest()
        for number in _P.values():
            ask.AddProperty(number)
        _own.auto, _own.lib, _own.ask, _own.visible = auto, lib, ask, auto.ControlViewCondition
    return _own.auto, _own.lib


# Elements are kept on the automation thread; everyone else holds a number that stands for one.
_kept: OrderedDict[int, object] = OrderedDict()
_ids = itertools.count(1)


def _keep(el) -> int:
    n = next(_ids)
    _kept[n] = el
    while len(_kept) > 6000:
        _kept.popitem(last=False)
    return n


def _get(ref: int):
    el = _kept.get(ref)
    if el is None:
        raise ValueError("That element is from an old look. Look again.")
    return el


def _read(el) -> dict:
    out = {}
    for key, number in _P.items():
        try:
            out[key] = el.GetCachedPropertyValue(number)
        except Exception:  # noqa: BLE001 — this kind of control doesn't have it
            out[key] = None
    return out


def _kids(el) -> list:
    found = el.FindAllBuildCache(_CHILDREN, _own.visible, _own.ask)
    return [found.GetElement(i) for i in range(found.Length)] if found else []


def _frame(a: dict):
    r = a.get("rect")
    return tuple(float(v) for v in r) if r is not None and len(r) == 4 and r[2] > 0 and r[3] > 0 else None


def _overlaps(f, w) -> bool:
    return f[0] < w[2] and f[0] + f[2] > w[0] and f[1] < w[3] and f[1] + f[3] > w[1]


def _row_text(el, limit: int = 4) -> str:
    """A row's words, from the text inside it."""
    out, stack, seen = [], _kids(el)[::-1], 0
    while stack and len(out) < limit and seen < 40:
        e = stack.pop()
        seen += 1
        a = _read(e)
        words = a["name"] if a["type"] == _TEXTTYPE else a["value"]
        if words and isinstance(words, str):
            out.append(words)
        stack.extend(_kids(e)[::-1])
    return clip(" · ".join(out), 100)


def _document_text(el) -> str:
    """What's written in an editor that has no simple value, such as Word's page."""
    try:
        pattern = _pattern(el, _TEXTPATTERN, "IUIAutomationTextPattern")
        return pattern.DocumentRange.GetText(2000) if pattern else ""
    except Exception:  # noqa: BLE001
        return ""


def _element(el, a: dict) -> Element | None:
    """This control as the AI will read it, or None if there's nothing to show."""
    kind_no = a["type"]
    kind = _KINDS.get(kind_no) or _TEXT.get(kind_no)
    if kind is None:
        return None
    label, raw, secure = clip(a["name"] or a["help"] or ""), a["value"], bool(a["password"])
    fill, value = "", ""
    if kind_no == _DOCUMENT:
        # A web page or a PDF is a "document" too; only one you can write in is a text area.
        if not a["focusable"] or a["has_value"] and a["readonly"] or not (a["has_value"] or a["has_text"]):
            return None
        raw = raw if isinstance(raw, str) and raw else _document_text(el)
        fill = "text" if a["has_value"] else ""
    if kind_no == _EDIT:
        many = isinstance(raw, str) and ("\n" in raw or "\r" in raw)
        kind, fill = ("text area" if many else kind), "" if a["readonly"] else "text" if many else "line"
    if secure:
        fill = ""
    elif kind_no in (_EDIT, _DOCUMENT):
        value = clip(str(raw or "").replace("\r\n", "\n").replace("\r", "\n"), 300, lines=True)
    elif kind_no in (_CHECKBOX, _BUTTON):
        value = {0: "off", 1: "on", 2: "partly on"}.get(a["toggle"], "") if a["has_toggle"] else ""
    elif kind_no in (_RADIO, _TABITEM) or kind_no in _ROWS:
        value = "selected" if a["selected"] is True else ""
    elif kind_no == _SLIDER:
        value = f"{a['number']:g}" if isinstance(a["number"], (int, float)) else ""
    elif kind_no == _COMBO:
        value = clip(raw or "")
        fill = "" if a["readonly"] in (None, True) else "line"
    if kind_no == _TEXTTYPE:
        label = clip(a["name"] or "", 120)
    if kind_no in _ROWS and not label:
        label = _row_text(el)
    if not (label or value) and (kind_no in _TEXT or kind_no in _ROWS):
        return None
    return Element(_keep(el), kind, label, value, _frame(a), a["enabled"] is not False, bool(a["focus"]), secure,
                   pressable=kind_no not in _CLICK_ONLY, fill=fill)


def _observe(hwnd: int) -> tuple[list[Element], list[str], bool]:
    auto, _ = _automation()
    root = auto.ElementFromHandleBuildCache(hwnd, _own.ask)
    window = api.bounds(hwnd)
    elements: list[Element] = []
    menus: list[str] = []
    visited, until = 0, time.monotonic() + MAX_SECONDS
    stack = [(root, 0)]
    while stack:
        el, depth = stack.pop()
        visited += 1
        if visited > MAX_WALK or len(elements) >= MAX_SHOW or time.monotonic() > until:
            return elements, menus, True
        a = _read(el)
        kind_no = a["type"]
        if kind_no in _SKIP:
            continue
        if kind_no == _MENUBAR:
            menus += [clip(n.CachedName) for n in _kids(el) if n.CachedName and n.CachedName != "System"]
            continue
        frame = _frame(a)
        if depth and (a["offscreen"] is True or frame is not None and not _overlaps(frame, window)):
            continue
        shown = _element(el, a) if depth and frame else None
        if shown:
            elements.append(shown)
        if kind_no in _LEAVES or kind_no == _DOCUMENT and shown or depth >= MAX_DEPTH:
            continue
        stack.extend((k, depth + 1) for k in reversed(_kids(el)))
    return elements, menus, False


def observe(app: App | None = None) -> Snapshot:
    app = app or frontmost()
    if app is None:
        return Snapshot(None, "(none)", NO_WINDOW, [], [], False, "no app is open")
    app = _latest_window(app)
    hwnd = app.hwnd
    if not api.exists(hwnd):
        return Snapshot(app, app.name, NO_WINDOW, [], [], False, "the window has closed")
    try:
        elements, menus, cut = _uia.run(_observe, hwnd)
    except RuntimeError:
        raise
    except Exception as e:  # noqa: BLE001 — the window closed, or it belongs to a program with more rights
        from .com import why
        return Snapshot(app, app.name, api.title(hwnd), [], [], False,
                        f"Windows wouldn't let it be read ({why(e)}); it may be running as administrator, which the AIs can't operate")
    return Snapshot(app, app.name, api.title(hwnd), elements, menus, cut, "this app may draw its own UI, or be running as administrator")


# ── acting on elements ───────────────────────────────────────────────────────────────────
def _pattern(el, number: int, interface: str):
    found = el.GetCurrentPattern(number)
    return found.QueryInterface(getattr(_own.lib, interface)) if found else None


def _slow_but_done(e: Exception) -> bool:
    return getattr(e, "hresult", None) == _TIMED_OUT


def _press(ref: int) -> bool:
    _automation()
    el = _get(ref)
    for number, interface, act in ((_INVOKE, "IUIAutomationInvokePattern", lambda p: p.Invoke()),
                                   (_TOGGLE, "IUIAutomationTogglePattern", lambda p: p.Toggle()),
                                   (_SELECT, "IUIAutomationSelectionItemPattern", lambda p: p.Select()),
                                   (_EXPAND, "IUIAutomationExpandCollapsePattern", lambda p: p.Collapse() if p.CurrentExpandCollapseState == 1 else p.Expand()),
                                   (_LEGACY, "IUIAutomationLegacyIAccessiblePattern", lambda p: p.DoDefaultAction())):
        try:
            pattern = _pattern(el, number, interface)
            if pattern and (number != _LEGACY or pattern.CurrentDefaultAction):
                act(pattern)
                return True
        except Exception as e:  # noqa: BLE001 — try the next way
            if _slow_but_done(e):       # e.g. a button that opens a window and waits for it: it was pressed
                return True
    return False


def press(ref: int) -> bool:
    return _uia.run(_press, ref)


def _same(a: str, b: str) -> bool:
    tidy = lambda s: s.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")  # noqa: E731
    return tidy(a) == tidy(b)


def _set_value(ref: int, text: str) -> bool:
    _automation()
    try:
        pattern = _pattern(_get(ref), _VALUE, "IUIAutomationValuePattern")
        if not pattern or pattern.CurrentIsReadOnly:
            return False
        pattern.SetValue(text.replace("\r\n", "\n").replace("\n", "\r\n"))
        return _same(pattern.CurrentValue or "", text)
    except ValueError:
        raise
    except Exception:  # noqa: BLE001 — typing it is the other way
        return False


def set_value(ref: int, text: str) -> bool:
    return _uia.run(_set_value, ref, text)


def _focus(ref: int) -> bool:
    _automation()
    try:
        _get(ref).SetFocus()
        return True
    except ValueError:
        raise
    except Exception:  # noqa: BLE001
        return False


def focus(ref: int) -> bool:
    return _uia.run(_focus, ref)


def _focused_password() -> bool:
    auto, _ = _automation()
    try:
        el = auto.GetFocusedElement()
        return bool(el and el.CurrentIsPassword)
    except Exception:  # noqa: BLE001
        return False


def focused_is_secure() -> bool:
    """Whether the cursor is in a password field."""
    return _uia.run(_focused_password)


# ── menus ────────────────────────────────────────────────────────────────────────────────
# Unlike on macOS, a menu's items only exist while it's open, so finding one means opening the way to it.
def _items(el, scope: int) -> list:
    auto, _ = _automation()
    found = el.FindAllBuildCache(scope, auto.CreatePropertyCondition(_P["type"], _MENUITEM), _own.ask)
    return [found.GetElement(i) for i in range(found.Length)] if found else []


def _name(el) -> str:
    return (el.CachedName or "").split("\t")[0]


def _bar(hwnd: int) -> list:
    """The items across the top: File, Edit, View…"""
    auto, _ = _automation()
    root = auto.ElementFromHandle(hwnd)
    bars = root.FindAll(_DESCENDANTS, auto.CreatePropertyCondition(_P["type"], _MENUBAR))
    items = [i for n in range(bars.Length) for i in _items(bars.GetElement(n), _CHILDREN)] if bars else []
    return [i for i in items if _name(i) and _name(i) != "System"]


def _open(el) -> None:
    pattern = _pattern(el, _EXPAND, "IUIAutomationExpandCollapsePattern")
    if pattern:
        if pattern.CurrentExpandCollapseState != 1:
            pattern.Expand()
    elif (pattern := _pattern(el, _INVOKE, "IUIAutomationInvokePattern")):
        pattern.Invoke()


def _opened_items(node, hwnd: int, pid: int, seen: set[str]) -> list:
    """The items of a menu that was just opened. Apps put them in different places: under the item itself,
    in a pop-up window of their own, or somewhere in the main window."""
    auto, _ = _automation()
    for _ in range(12):
        time.sleep(0.06)
        if items := _items(node, _DESCENDANTS):
            return items
        for w in api.top_windows():
            if w != hwnd and api.pid_of(w) == pid and api.shown(w) and not api.title(w):
                if items := [i for i in _items(auto.ElementFromHandle(w), _DESCENDANTS) if _name(i) not in seen]:
                    return items
        if items := [i for i in _items(auto.ElementFromHandle(hwnd), _DESCENDANTS) if _name(i) not in seen]:
            return items
    return []


def _walk_menu(hwnd: int, pid: int, path: list[str]) -> tuple[int | None, list[str]]:
    """Open the way to path[-1]. Returns (the item or None, the names in the last menu that opened)."""
    items = _bar(hwnd)
    seen = {_name(i) for i in items}
    node = pick(items, path[0], _name)
    for want in path[1:]:
        if node is None:
            return None, []
        _open(node)
        items = _opened_items(node, hwnd, pid, seen)
        seen |= {_name(i) for i in items}
        node = pick(items, want, _name)
    return (None if node is None else _keep(node)), [_name(i) for i in items if _name(i)]


def menu_item(app: App, path: list[str]) -> int | None:
    """Open the menus along the path and return the item at its end, ready to press; None (and closed) if there isn't one."""
    item, _ = _uia.run(_walk_menu, _window_for(app), app.pid, path)
    if item is None:
        close_menus(app, len(path) - 1)
    return item


def menu_titles(app: App, top: str) -> list[str]:
    def names(hwnd: int) -> list[str]:
        node = pick(_bar(hwnd), top, _name)
        if node is None:
            return []
        seen = {_name(i) for i in _bar(hwnd)}
        _open(node)
        return [_name(i) for i in _opened_items(node, hwnd, app.pid, seen) if _name(i)]
    found = _uia.run(names, _window_for(app))
    if found:
        close_menus(app, 1)
    return found


def title_of(ref: int) -> str:
    return _uia.run(lambda: _name(_get(ref)))


def close_menus(app: App, levels: int = 1) -> None:
    """Close what menu_item opened, one Esc per level."""
    from . import hands
    if not is_front(app):
        return
    for _ in range(max(1, levels)):
        hands.key("escape")
        time.sleep(0.04)
