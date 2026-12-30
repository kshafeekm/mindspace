"""What an AI sees when it looks at a window: a short numbered list of controls and text."""

from __future__ import annotations

from dataclasses import dataclass


def clip(s, n: int = 70, lines: bool = False) -> str:
    """One tidy line. With lines=True, line breaks stay visible as ⏎, so an AI can tell
    "three lines" from "one line with spaces" (it can't otherwise, and keeps retyping)."""
    if lines:
        s = " ⏎ ".join(" ".join(part.split()) for part in str(s).rstrip("\n").split("\n"))
    else:
        s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


@dataclass
class Element:
    ref: object                 # how the platform finds this control again
    kind: str                   # "button", "text field"…, as the AI reads it
    label: str
    value: str
    frame: tuple[float, float, float, float] | None
    enabled: bool = True
    focused: bool = False
    secure: bool = False        # a password field: never typed into
    pressable: bool = True      # False for rows and plain text, which need a real click
    fill: str = ""              # text can be put in directly: "line" (one line), "text" (any), "" (no)

    @property
    def center(self) -> tuple[float, float] | None:
        if not self.frame:
            return None
        x, y, w, h = self.frame
        return (x + w / 2, y + h / 2)


class Snapshot:
    """One look at a window: numbered elements the AI can refer to until it looks again."""

    def __init__(self, app, app_name: str, window_title: str, elements: list[Element], menus: list[str], truncated: bool,
                 empty_hint: str = "this app may draw its own UI"):
        self.app, self.app_name, self.window_title = app, app_name, window_title
        self.elements, self.menus, self.truncated, self.empty_hint = elements, menus, truncated, empty_hint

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
            lines.append(f"(No readable controls: {self.empty_hint}. Use the screenshot tool to see it.)")
        if self.truncated:
            lines.append("(List cut short: the window has more. Scroll or narrow down to see the rest.)")
        return "\n".join(lines)


NO_WINDOW = "(no window open)"


def pick(items, want: str, title):
    """The item called `want`: an exact match first, then one that starts with it. Case and a trailing … don't matter."""
    tidy = lambda s: (s or "").split("\t")[0].strip().lower().rstrip("….").strip()  # noqa: E731
    w, prefix = tidy(want), None
    for it in items:
        t = tidy(title(it))
        if t == w:
            return it
        if prefix is None and w and t.startswith(w):
            prefix = it
    return prefix
