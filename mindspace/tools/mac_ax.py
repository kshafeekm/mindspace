"""Seeing and operating apps through macOS Accessibility, the same interface VoiceOver uses.

This is the fast route: instead of a screenshot that a vision model has to study, the AI gets a short
numbered list of the controls in the window ("[4] button "Send"", "[7] text field "To:""), a few
hundred tokens it reads in a fraction of a second, and acts on an element by number. Pressing a
button this way doesn't even move your mouse. Screenshots are the fallback for apps that draw their
own UI (games, canvases, some Electron apps).

Needs the Accessibility permission for the app that runs Mindspace (Terminal, usually).
"""

from __future__ import annotations

from dataclasses import dataclass

import Quartz
from AppKit import NSRunningApplication, NSWorkspace
from ApplicationServices import (
    AXIsProcessTrusted,
    AXUIElementCopyActionNames,
    AXUIElementCopyAttributeValue,
    AXUIElementCopyMultipleAttributeValues,
    AXUIElementCreateApplication,
    AXUIElementPerformAction,
    AXUIElementSetAttributeValue,
    AXUIElementSetMessagingTimeout,
    AXValueGetType,
    AXValueGetValue,
    kAXValueAXErrorType,
    kAXValueCGPointType,
    kAXValueCGSizeType,
)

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


def _clip(s, n: int = 70, lines: bool = False) -> str:
    """One tidy line. With lines=True, line breaks stay visible as ⏎, so an AI can tell
    "three lines" from "one line with spaces" (it can't otherwise, and keeps retyping)."""
    if lines:
        s = " ⏎ ".join(" ".join(part.split()) for part in str(s).rstrip("\n").split("\n"))
    else:
        s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


@dataclass
class Element:
    ref: object
    role: str
    kind: str
    label: str
    value: str
    frame: tuple[float, float, float, float] | None
    enabled: bool
    focused: bool
    secure: bool

    @property
    def center(self) -> tuple[float, float] | None:
        if not self.frame:
            return None
        x, y, w, h = self.frame
        return (x + w / 2, y + h / 2)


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


class Snapshot:
    """One look at a window: numbered elements the AI can refer to until it looks again."""

    def __init__(self, app_name: str, pid: int, window_title: str, elements: list[Element], menus: list[str],
                 truncated: bool):
        self.app_name, self.pid, self.window_title = app_name, pid, window_title
        self.elements, self.menus, self.truncated = elements, menus, truncated

    def render(self) -> str:
        lines = [f'App: {self.app_name} — window: "{self.window_title or "(untitled)"}"']
        if self.menus:
            lines.append("Menus: " + ", ".join(self.menus))
        for i, e in enumerate(self.elements, 1):
            bits = [f"[{i}] {e.kind}"]
            if e.label:
                bits.append(f'"{e.label}"')
            if e.value and e.value != e.label:
                bits.append(f'= "{e.value}"')
            flags = [f for f, on in (("password", e.secure), ("focused", e.focused), ("disabled", not e.enabled)) if on]
            if flags:
                bits.append(f"({', '.join(flags)})")
            lines.append(" ".join(bits))
        if not self.elements:
            lines.append("(No readable controls: this app may draw its own UI. Use the screenshot tool to see it.)")
        if self.truncated:
            lines.append("(List cut short: the window has more. Scroll or narrow down to see the rest.)")
        return "\n".join(lines)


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
        return Snapshot(app.localizedName() or "?", pid, "(no window open)", [], menus, False)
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
            label = _clip(a.get("AXTitle") or a.get("AXDescription") or a.get("AXPlaceholderValue") or a.get("AXHelp") or "")
            value = a.get("AXValue")
            secure = sub == "AXSecureTextField"
            value = "" if secure or value is None or isinstance(value, (list, tuple, dict)) else _clip(value, 300, lines=True) if role == "AXTextArea" else _clip(value, 70)
            if role == "AXStaticText":
                label, value = _clip(value or label, 120), ""
            if role in ("AXRow", "AXCell", "AXOutlineRow") and not label:
                label = _row_text(el)
            if sub == "AXSearchField":
                kind = "search field"
            if label or value or role in _INTERACTIVE:
                if role in _TEXT and not (label or value):
                    pass
                else:
                    elements.append(Element(el, role, kind, label, value, frame, a.get("AXEnabled") is not False,
                                            bool(a.get("AXFocused")), secure))
            if role in ("AXRow", "AXOutlineRow", "AXCell"):
                continue   # its text is already in the label
        if depth < MAX_DEPTH:
            kids = a.get("AXChildren") or []
            stack.extend((k, depth + 1) for k in reversed(list(kids)))
    return Snapshot(app.localizedName() or "?", pid, title, elements, menus, truncated)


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
    return _clip(" · ".join(out), 100)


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


def raise_window(app: NSRunningApplication) -> None:
    activate(app)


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
        match = _pick(kids, want)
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
    item = _pick(_attr(bar, "AXChildren") or [], top) if bar is not None else None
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


def _pick(items, want: str):
    w = want.strip().lower().rstrip("….").strip()
    exact = prefix = None
    for it in items:
        t = (_attr(it, "AXTitle") or "").lower().rstrip("….").strip()
        if t == w:
            exact = it
            break
        if prefix is None and t.startswith(w):
            prefix = it
    return exact or prefix
