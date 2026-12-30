"""The demo runs the real server with a script where the models would be, so it's tested as its own process."""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def demo():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if not k.startswith("MINDSPACE_")} | {"MINDSPACE_PORT": str(port), "MINDSPACE_DEMO_SPEED": "25"}
    proc = subprocess.Popen([sys.executable, "-m", "mindspace", "--demo"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(150):
            assert proc.poll() is None, proc.stderr.read().decode()
            try:
                httpx.get(base, timeout=1)
                break
            except httpx.HTTPError:
                time.sleep(0.1)
        yield base
    finally:
        proc.terminate()
        proc.wait(10)


def play(base, allow):
    """Watch the script to its end, answering the one question it asks."""
    from websockets.sync.client import connect
    events = []
    with connect(base.replace("http", "ws") + "/ws", origin=base) as ws:
        hello = json.loads(ws.recv(timeout=10))
        assert hello["demo"] and hello["setup_done"]
        if hello["recent"]:
            ws.send(json.dumps({"type": "say", "text": "play it again"}))
        while not (events and events[-1]["type"] == "say" and events[-1]["text"].startswith("All set")):
            events.append(json.loads(ws.recv(timeout=20)))
            if events[-1]["type"] == "approval" and events[-1]["status"] == "pending":
                ws.send(json.dumps({"type": "approve", "id": events[-1]["id"], "ok": allow}))
    return events


def test_the_script_plays_and_follows_your_answer(demo):
    from mindspace.host import TRASH
    from mindspace.tools import registry
    registry._load_all()
    for allow, ending in [(True, f"in the {TRASH}"), (False, "still in Downloads")]:
        events = play(demo, allow)
        assert ending in events[-1]["text"]
        assert {e["agent"] for e in events if e["type"] == "tool"} == {"Jarvys", "Edyth", "Fryday"}
        assert {e["tool"] for e in events if e["type"] == "tool"} <= set(registry.TOOLS)     # only tools that exist
        trash = next(e for e in events if e["type"] == "tool" and e["phase"] == "end" and e["tool"] == "move_to_trash")
        assert trash["ok"] is allow


def test_the_demo_reaches_nothing_outside_itself(demo):
    for path in ["/api/keys", "/api/accounts/signin", "/api/permissions/open", "/api/models/test", "/api/team/draft"]:
        assert httpx.post(demo + path, json={}).status_code == 403
    shot = httpx.get(demo + "/demo/river-loop.jpg")
    assert shot.status_code == 200 and shot.headers["content-type"] == "image/jpeg"


def test_every_tool_has_plain_words_in_the_workspace():
    from mindspace.tools import registry
    registry._load_all()
    words = (ROOT / "web" / "icons.js").read_text(encoding="utf-8")
    assert [t for t in registry.TOOLS if f"  {t}: [" not in words and f" {t}: [" not in words] == []
