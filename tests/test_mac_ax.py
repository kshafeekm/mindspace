"""Reads Finder through accessibility (read-only: nothing is clicked or typed)."""

import time

import pytest

from mindspace.tools import mac_ax

pytestmark = pytest.mark.skipif(not mac_ax.trusted(), reason="Accessibility isn't granted to this terminal")


def test_observe_finder_is_fast_and_readable():
    finder = mac_ax.app_by_name("Finder")
    assert finder is not None
    t = time.perf_counter()
    snap = mac_ax.observe(finder)
    ms = (time.perf_counter() - t) * 1000
    text = snap.render()
    assert snap.app_name == "Finder" and "Finder" in text
    assert ms < 1500, f"observe took {ms:.0f} ms"
    for i, el in enumerate(snap.elements, 1):
        assert f"[{i}]" in text and el.kind


def test_menus_by_path():
    finder = mac_ax.app_by_name("Finder")
    assert "New Finder Window" in mac_ax.menu_titles(finder, "File")
    assert mac_ax.menu_item(finder, ["File", "New Finder Window"]) is not None
    assert mac_ax.menu_item(finder, ["File", "No Such Item"]) is None


def test_line_breaks_stay_visible_in_text_areas():
    from mindspace.tools.snapshot import clip as _clip
    assert _clip("Cool air\nLED light\nNo fan\n", 300, lines=True) == "Cool air ⏎ LED light ⏎ No fan"
    assert _clip("a  b\nc") == "a b c"


def test_short_text_is_typed_one_key_at_a_time_and_long_text_in_bursts(monkeypatch):
    from mindspace.tools import mac_input
    sent = []
    monkeypatch.setattr(mac_input, "_post", lambda ev, flags=0: None)
    monkeypatch.setattr(mac_input.time, "sleep", lambda s: None)
    monkeypatch.setattr(mac_input.Quartz, "CGEventKeyboardSetUnicodeString", lambda ev, n, chunk: sent.append(chunk))
    mac_input.type_text("330*3=")
    assert sent[::2] == list("330*3=")            # Calculator takes only the first character of a burst
    sent.clear()
    mac_input.type_text("word " * 40)
    assert "".join(sent[::2]) == "word " * 40 and max(map(len, sent)) == 16


def test_a_shortcut_doesnt_leave_its_modifier_on_what_comes_next(monkeypatch):
    from mindspace.tools import mac_input
    Quartz, sent = mac_input.Quartz, []
    monkeypatch.setattr(Quartz, "CGEventPost", lambda tap, ev: sent.append((Quartz.CGEventGetType(ev), Quartz.CGEventGetFlags(ev) & Quartz.kCGEventFlagMaskCommand)))
    monkeypatch.setattr(Quartz, "CGEventCreateKeyboardEvent", lambda *a, make=Quartz.CGEventCreateKeyboardEvent: _held(Quartz, make(*a)))
    monkeypatch.setattr(Quartz, "CGEventCreateMouseEvent", lambda *a, make=Quartz.CGEventCreateMouseEvent: _held(Quartz, make(*a)))
    monkeypatch.setattr(mac_input.time, "sleep", lambda s: None)
    mac_input.key("cmd+a")
    assert len(sent) == 2 and all(cmd for _, cmd in sent)
    sent.clear()
    mac_input.type_text("hi")
    mac_input.click(5, 5)
    assert len(sent) >= 6 and not any(cmd for _, cmd in sent)


def _held(Quartz, ev):
    """An event as macOS makes it straight after a shortcut: with Command still on."""
    Quartz.CGEventSetFlags(ev, Quartz.kCGEventFlagMaskCommand)
    return ev
