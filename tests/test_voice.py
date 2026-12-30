"""Voice mode: when you've finished talking, and which speech-to-text services hear you as you go."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from mindspace.config import settings
from mindspace.voice import engine

VOICE_JS = Path(__file__).parent.parent / "web" / "voice.js"

ENDINGS = {
    "Who is on your team?": "done", "Turn it on.": "done", "What?": "done", "No, stop!": "done",
    "open the calendar": "unsure", "yes": "unsure", "": "unsure",
    "remind me to": "unfinished", "remind me to.": "unfinished", "Can you explain in one sentence what": "unfinished",
    "put it on": "unfinished", "First,": "unfinished", "I was thinking...": "unfinished", "send it to the": "unfinished",
}


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_ending_waits_for_an_unfinished_sentence():
    js = VOICE_JS.read_text(encoding="utf-8")
    rules = re.search(r"const NEEDS_MORE = .*?\n}\n", js, re.S).group(0)
    out = subprocess.run(["node", "-e", f"{rules}console.log(JSON.stringify({json.dumps(list(ENDINGS))}.map(ending)))"],
                         capture_output=True, text=True, check=True).stdout
    assert dict(zip(ENDINGS, json.loads(out), strict=True)) == ENDINGS


@pytest.mark.parametrize("url, local", [("http://127.0.0.1:11434", True), ("http://localhost:9000/v1", True),
                                        ("https://api.openai.com/v1", False), ("http://127.0.0.1.example.com", False)])
def test_only_a_local_service_hears_you_as_you_talk(monkeypatch, url, local):
    monkeypatch.setitem(settings["voice"], "stt", {"provider": "ears", "model": "m"})
    monkeypatch.setitem(settings["providers"], "ears", {"kind": "openai", "base_url": url})
    assert engine.stt_local() is local
