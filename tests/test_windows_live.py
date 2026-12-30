"""On a real Windows PC (GitHub's runner is one): open Notepad, type, read it back, take a picture and close it,
through the same tools the AIs use. Skipped everywhere else. It uses the mouse and keyboard for a few seconds."""

import asyncio
import os
import time
from pathlib import Path

import pytest

from mindspace.llm import ToolCall
from mindspace.tools import registry
from mindspace.tools.desktop import hands, system, ui
from mindspace.tools.registry import Ctx

WORDS = "Mindspace was here: ünïcode, 😀 and a second line"


@pytest.fixture(scope="module")
def loop():
    with asyncio.Runner() as runner:
        yield runner


@pytest.fixture
def use(loop):
    ctx = Ctx("Jarvys", 1, asyncio.Lock())
    asked = []

    async def approve(category, summary, detail="", source=""):
        asked.append(category)
    ctx.approve = approve
    registry._load_all()

    def call(tool, **args):
        r = loop.run(registry.run(ToolCall("1", tool, args), ctx, set(registry.TOOLS)))
        print(f"--- {tool} {args}\n{r.text}")
        return r
    call.asked = asked
    return call


def test_notepad_from_start_to_finish(use):
    assert use("open_app", name="Notepad").ok
    app = ui.frontmost()
    try:
        assert "notepad" in ui.names_of(app)
        look = use("look", app="Notepad")
        n = next(i for i, e in enumerate(ui.observe(app).elements, 1) if e.fill == "text" or e.kind in ("text area", "text field"))
        assert look.ok and use("type", text=WORDS, element=n).ok
        assert WORDS in use("look").text
        assert use("keys", combo="ctrl+a").ok and use("keys", combo="ctrl+c").ok
        time.sleep(0.3)
        assert system.read_clipboard().strip() == WORDS
        assert use("menu", path="File").ok
        shot = use("screenshot")
        assert shot.ok and shot.image[:2] == b"\xff\xd8" and len(shot.image) > 2000
    finally:
        use("keys", combo="ctrl+a")
        use("keys", combo="backspace")           # nothing left to save, so it closes without asking
        use("keys", combo="alt+f4")
    time.sleep(1)
    assert not [h for h in ui.app_windows() if h == app.hwnd]


def test_the_clipboard_keeps_any_text():
    system.write_clipboard("one\ntwo ünï 😀")
    assert system.read_clipboard() == "one\ntwo ünï 😀"


def test_files_shell_and_recycle_bin(use, tmp_path_factory):
    folder = Path.home() / "Documents" / f"mindspace-test-{os.getpid()}"
    folder.mkdir(parents=True)
    try:
        assert use("write_file", path=str(folder / "nöte.txt"), text="héllo").ok
        assert "héllo" in use("read_file", path=str(folder / "nöte.txt")).text
        assert "nöte.txt" in use("find_files", query="nöte", folder=str(folder)).text
        r = use("shell", command="Write-Output 'héllo from PowerShell'")
        assert r.ok and "héllo from PowerShell" in r.text and "shell" in use.asked
        assert use("move_to_trash", path=str(folder / "nöte.txt")).ok and not (folder / "nöte.txt").exists()
    finally:
        for f in folder.iterdir():
            f.unlink()
        folder.rmdir()


def test_windows_speaks(loop):
    from mindspace.voice import engine
    assert engine.say_voices()

    async def line():
        return b"".join([c async for c in engine.speak("Good evening. I'm ready.", "", 0, "say")])
    assert len(loop.run(line())) > 24000          # half a second at least, at 24 kHz 16-bit


def test_the_readings(loop):
    from mindspace.system import monitor
    s = loop.run(monitor.snapshot())
    assert s["os"].startswith("Windows") and s["chip"] and s["mem_total"] > 2 ** 30 and s["pressure"] in ("normal", "warning", "critical")


def test_api_keys_go_to_credential_manager():
    from mindspace import secrets
    secrets.set_key("mindspace-test", "not-a-real-key")
    try:
        assert secrets.get_key("mindspace-test") == "not-a-real-key"
    finally:
        secrets.delete_key("mindspace-test")
    assert not secrets.has_key("mindspace-test")


def test_the_guard_watches_without_a_hook(loop):
    async def go():
        assert hands.guard.start(asyncio.get_running_loop(), lambda: None)
        await asyncio.sleep(0.2)
        hands.guard.active = False
    loop.run(go())
