"""Seeing and operating apps through macOS Accessibility, the same interface VoiceOver uses.

This is the fast route: instead of a screenshot that a vision model has to study, the AI gets a short
numbered list of the controls in the window ("[4] button "Send"", "[7] text field "To:""), a few
hundred tokens it reads in a fraction of a second, and acts on an element by number. Pressing a
button this way doesn't even move your mouse. Screenshots are the fallback for apps that draw their
own UI (games, canvases, some Electron apps).

Needs the Accessibility permission for the app that runs Mindspace (Terminal, usually).
"""

from __future__ import annotations

import Quartz
from AppKit import NSRunningApplication, NSWorkspace
from ApplicationServices import (
    AXIsProcessTrusted,
    AXUIElementCopyActionNames,
    AXUIElementCopyAttributeValue,
    AXUIElementCopyMultipleAttributeValues,
    AXUIElementCreateApplication,
    AXUIElementCreateSystemWide,
    AXUIElementPerformAction,
    AXUIElementSetAttributeValue,
    AXUIElementSetMessagingTimeout,
    AXValueGetType,
    AXValueGetValue,
    kAXValueAXErrorType,
    kAXValueCGPointType,
    kAXValueCGSizeType,
)

from .snapshot import NO_WINDOW, Element, Snapshot, clip, pick

_ATTRS = ["AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXValue", "AXPlaceholderValue", "AXHelp",
          "AXPosition", "AXSize", "AXEnabled", "AXFocused", "AXSelected", "AXChildren"]

# Roles worth showing, and how to name them for the model.
_INTERACTIVE = {
    "AXButton": "button", "AXCheckBox": "checkbox", "AXRadioButton": "radio", "AXPopUpButton": "popup",
    "AXMenuButton": "menu button", "AXComboBox": "combo box", "AXTextField": "text field", "AXTextArea": "text area",
    "AXSlider": "slider", "AXLink": "link", "AXMenuItem": "menu item", "AXDisclosureTriangle": "disclosure",
    "AXIncrementor": "stepper", "AXColorWell": "color well", "AXRow": "row", "AXCell": "cell", "AXTab": "tab",
    "AXSegmentedControl": "segmented", "AXSwitch": "switch", "AXDateField": "date field", "AXOutlineRow": "row",
}
_TEXT = {"AXStaticText": "text", "AXHeading": "heading", "AXImage": "image"}
_CLICK_ONLY = {"AXRow", "AXCell", "AXOutlineRow", "AXStaticText"}      # these need a real click
_FILL = {"AXTextArea": "text", "AXTextField": "line", "AXComboBox": "line"}
_SKIP_SUBTREE = {"AXMenuBar", "AXMenu"}   # menus are reached with the menu tool instead

MAX_WALK = 5000      # elements visited per observation
MAX_SHOW = 220       # elements listed
MAX_DEPTH = 45


def trusted() -> bool:
    return bool(AXIsProcessTrusted())


def _val(v):
    """Unwrap AXValue points/sizes; turn 'attribute missing' into None."""
    if v is None or type(v).__name__ != "AXValueRef":
        return v
    t = AXValueGetType(v)
    if t == kAXValueCGPointType:
        ok, p = AXValueGetValue(v, kAXValueCGPointType, None)
        return (p.x, p.y) if ok else None
    if t == kAXValueCGSizeType:
        ok, s = AXValueGetValue(v, kAXValueCGSizeType, None)
        return (s.width, s.height) if ok else None
    if t == kAXValueAXErrorType:
        return None
    return None


def _attrs(el) -> dict:
    err, vals = AXUIElementCopyMultipleAttributeValues(el, _ATTRS, 0, None)
    if err or vals is None:
        return {}
    return {a: _val(v) for a, v in zip(_ATTRS, vals)}


def _attr(el, name: str):
    err, v = AXUIElementCopyAttributeValue(el, name, None)
    return None if err else _val(v)


# ── apps ─────────────────────────────────────────────────────────────────────────────────
def check() -> None:
    """Raise if macOS hasn't let Mindspace operate apps."""
    if not trusted():
        raise PermissionError("Accessibility is off for the app running Mindspace. Turn it on in System Settings → "
                              "Privacy & Security → Accessibility.")


def name_of(app: NSRunningApplication) -> str:
    return app.localizedName() or "?"


def names_of(app: NSRunningApplication) -> list[str]:
    """Every name the safety rules should check for this app."""
    return [name_of(app)]


def app_of(snap: Snapshot) -> NSRunningApplication | None:
    """The app a snapshot was taken of, if it's still running."""
    return NSRunningApplication.runningApplicationWithProcessIdentifier_(snap.app.processIdentifier())


def off_limits(app: NSRunningApplication) -> str:
    """Why the AIs may not operate this window ("" if they may). Only Windows has such a window."""
    return ""


def scroll_point(app: NSRunningApplication) -> tuple[float, float] | None:
    """Where to put the pointer before scrolling (None = leave it where it is)."""
    return None


def app_by_name(name: str) -> NSRunningApplication | None:
    want = name.lower().removesuffix(".app")
    for a in NSWorkspace.sharedWorkspace().runningApplications():
        n = (a.localizedName() or "").lower()
        if n == want or (a.bundleIdentifier() or "").lower() == want:
            return a
    for a in NSWorkspace.sharedWorkspace().runningApplications():
        if want in (a.localizedName() or "").lower() and a.activationPolicy() == 0:
            return a
    return None


def frontmost() -> NSRunningApplication:
    """The app in front right now. NSWorkspace's frontmostApplication only updates in a process that runs a
    Cocoa event loop, and this server doesn't, so it goes stale. The on-screen window order is always live:
    the owner of the top normal window is the front app."""
    wins = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID) or []
    for w in wins:
        if w.get("kCGWindowLayer") != 0 or w.get("kCGWindowAlpha", 1) <= 0:
            continue
        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(int(w.get("kCGWindowOwnerPID", 0)))
        if app is not None and app.activationPolicy() == 0:
            return app
    return NSWorkspace.sharedWorkspace().frontmostApplication()


def window_at(x: float, y: float) -> tuple[NSRunningApplication | None, str]:
    """The app and title of the topmost window at a point on screen: what a click there would land on."""
    wins = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID) or []
    for w in wins:
        b = w.get("kCGWindowBounds") or {}
        inside = b.get("X", 0) <= x < b.get("X", 0) + b.get("Width", 0) and b.get("Y", 0) <= y < b.get("Y", 0) + b.get("Height", 0)
        if w.get("kCGWindowLayer") != 0 or w.get("kCGWindowAlpha", 1) <= 0 or not inside:
            continue
        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(int(w.get("kCGWindowOwnerPID", 0)))
        if app is not None:
            return app, str(w.get("kCGWindowName") or window_title(app))      # the name needs Screen Recording
    return None, ""


def is_front(app: NSRunningApplication) -> bool:
    """Asks the app itself (live), so it's right even when the app has no window open."""
    return bool(_attr(AXUIElementCreateApplication(app.processIdentifier()), "AXFrontmost"))


def window_title(app: NSRunningApplication) -> str:
    """The title of the app's focused (or first) window, asked live."""
    root = AXUIElementCreateApplication(app.processIdentifier())
    window = _attr(root, "AXFocusedWindow") or (_attr(root, "AXWindows") or [None])[0]
    return str(_attr(window, "AXTitle") or "") if window is not None else ""


def activate(app: NSRunningApplication) -> None:
    """Bring an app to the front. Since macOS 14 a background process's activate requests are usually
    ignored; setting AXFrontmost through accessibility works."""
    if AXUIElementSetAttributeValue(AXUIElementCreateApplication(app.processIdentifier()), "AXFrontmost", True) != 0:
        app.activateWithOptions_(0)


def running_apps() -> list[str]:
    return sorted({a.localizedName() for a in NSWorkspace.sharedWorkspace().runningApplications()
                   if a.activationPolicy() == 0 and a.localizedName()})


def observe(app: NSRunningApplication | None = None) -> Snapshot:
    app = app or frontmost()
    pid = app.processIdentifier()
    root = AXUIElementCreateApplication(pid)
    AXUIElementSetMessagingTimeout(root, 1.5)
    window = _attr(root, "AXFocusedWindow") or (_attr(root, "AXWindows") or [None])[0]
    menus = []
    menubar = _attr(root, "AXMenuBar")
    if menubar is not None:
        menus = [t for t in (_attr(m, "AXTitle") for m in (_attr(menubar, "AXChildren") or [])) if t and t != "Apple"]
    if window is None:
        return Snapshot(app, name_of(app), NO_WINDOW, [], menus, False)
    title = _attr(window, "AXTitle") or ""
    wframe = _frame(_attrs(window))
    elements: list[Element] = []
    visited, truncated = 0, False
    stack = [(window, 0)]
    while stack:
        el, depth = stack.pop()
        visited += 1
        if visited > MAX_WALK or len(elements) >= MAX_SHOW:
            truncated = True
            break
        a = _attrs(el)
        role = a.get("AXRole") or ""
        if role in _SKIP_SUBTREE:
            continue
        kind = _INTERACTIVE.get(role) or _TEXT.get(role)
        sub = a.get("AXSubrole") or ""
        frame = _frame(a)
        visible = frame is None or wframe is None or _overlaps(frame, wframe)
        if kind and visible and el is not window:
            label = clip(a.get("AXTitle") or a.get("AXDescription") or a.get("AXPlaceholderValue") or a.get("AXHelp") or "")
            value = a.get("AXValue")
            secure = sub == "AXSecureTextField"
            value = "" if secure or value is None or isinstance(value, (list, tuple, dict)) else clip(value, 300, lines=True) if role == "AXTextArea" else clip(value, 70)
            if role == "AXStaticText":
                label, value = clip(value or label, 120), ""
            if role in ("AXRow", "AXCell", "AXOutlineRow") and not label:
                label = _row_text(el)
            if sub == "AXSearchField":
                kind = "search field"
            if label or value or role in _INTERACTIVE:
                if role in _TEXT and not (label or value):
                    pass
                else:
                    elements.append(Element(el, kind, label, value, frame, a.get("AXEnabled") is not False, bool(a.get("AXFocused")),
                                            secure, pressable=role not in _CLICK_ONLY, fill=_FILL.get(role, "")))
            if role in ("AXRow", "AXOutlineRow", "AXCell"):
                continue   # its text is already in the label
        if depth < MAX_DEPTH:
            kids = a.get("AXChildren") or []
            stack.extend((k, depth + 1) for k in reversed(list(kids)))
    return Snapshot(app, name_of(app), title, elements, menus, truncated)


def _frame(a: dict):
    pos, size = a.get("AXPosition"), a.get("AXSize")
    if not pos or not size:
        return None
    return (pos[0], pos[1], size[0], size[1])


def _overlaps(f, w) -> bool:
    return f[2] > 0 and f[3] > 0 and f[0] < w[0] + w[2] and f[0] + f[2] > w[0] and f[1] < w[1] + w[3] and f[1] + f[3] > w[1]


def _row_text(el, limit: int = 4) -> str:
    """A table row's words, from the static texts inside it."""
    out, stack, seen = [], [el], 0
    while stack and len(out) < limit and seen < 60:
        e = stack.pop()
        seen += 1
        role = _attr(e, "AXRole")
        if role in ("AXStaticText", "AXTextField"):
            v = _attr(e, "AXValue") or _attr(e, "AXTitle")
            if v and isinstance(v, str):
                out.append(v)
        stack.extend(reversed(list(_attr(e, "AXChildren") or [])))
    return clip(" · ".join(out), 100)


# ── actions on elements ──────────────────────────────────────────────────────────────────
def actions(el) -> list[str]:
    err, names = AXUIElementCopyActionNames(el, None)
    return list(names or []) if not err else []


def press(el) -> bool:
    for action in ("AXPress", "AXConfirm", "AXPick"):
        if action in actions(el) and AXUIElementPerformAction(el, action) == 0:
            return True
    return False


def set_value(el, text: str) -> bool:
    if AXUIElementSetAttributeValue(el, "AXValue", text) != 0:
        return False
    return (_attr(el, "AXValue") or "") == text


def focus(el) -> bool:
    return AXUIElementSetAttributeValue(el, "AXFocused", True) == 0


def focused_is_secure() -> bool:
    """Whether the cursor is in a password field."""
    err, el = AXUIElementCopyAttributeValue(AXUIElementCreateSystemWide(), "AXFocusedUIElement", None)
    return not err and el is not None and _attr(el, "AXSubrole") == "AXSecureTextField"


# ── menus ────────────────────────────────────────────────────────────────────────────────
def title_of(item) -> str:
    return str(_attr(item, "AXTitle") or "")


def close_menus(app: NSRunningApplication, levels: int = 1) -> None:
    """Nothing to do here: macOS menu items can be found and chosen without opening the menu."""


def menu_item(app: NSRunningApplication, path: list[str]):
    """Find a menu item by its path, e.g. ["File", "New Window"]; case-insensitive, prefix match allowed."""
    root = AXUIElementCreateApplication(app.processIdentifier())
    node = _attr(root, "AXMenuBar")
    for depth, want in enumerate(path):
        if node is None:
            return None
        kids = _attr(node, "AXChildren") or []
        if depth > 0 and kids and _attr(kids[0], "AXRole") == "AXMenu":
            kids = _attr(kids[0], "AXChildren") or []
        match = pick(kids, want, title_of)
        if match is None:
            return None
        node = match
        if depth < len(path) - 1:
            sub = _attr(node, "AXChildren") or []
            node = sub[0] if sub else None
            if node is not None and _attr(node, "AXRole") != "AXMenu":
                node = match
    return node


def menu_titles(app: NSRunningApplication, top: str) -> list[str]:
    root = AXUIElementCreateApplication(app.processIdentifier())
    bar = _attr(root, "AXMenuBar")
    item = pick(_attr(bar, "AXChildren") or [], top, title_of) if bar is not None else None
    if item is None:
        return []
    menu = (_attr(item, "AXChildren") or [None])[0]
    titles = []
    for k in (_attr(menu, "AXChildren") or []) if menu is not None else []:
        t = _attr(k, "AXTitle")
        if t:
            sub = " ▸" if _attr(k, "AXChildren") else ""
            titles.append(t + sub)
    return titles
