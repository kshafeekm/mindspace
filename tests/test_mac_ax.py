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
