"""Paths and settings. Settings live in data/settings.json (never committed); API keys don't live
there at all: they go to the macOS Keychain (see secrets.py)."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
DATA_DIR = Path(os.environ.get("MINDSPACE_DATA", ROOT / "data"))
SESSIONS_DIR = DATA_DIR / "sessions"
SHOTS_DIR = DATA_DIR / "shots"            # screenshots the AIs took, shown in the Screen panel
BROWSER_PROFILE = DATA_DIR / "browser-profile"
SETTINGS_FILE = DATA_DIR / "settings.json"
TEAM_FILE = DATA_DIR / "team.json"
for d in (DATA_DIR, SESSIONS_DIR, SHOTS_DIR):
    d.mkdir(parents=True, exist_ok=True)

# Loopback only: nothing on your network can reach Mindspace.
HOST = "127.0.0.1"
PORT = int(os.environ.get("MINDSPACE_PORT", "8790"))


def _default_voice_home() -> str:
    """Where Gust (the real-time voice server) and its voices live, if they're next to this repo."""
    guess = ROOT.parent / "voice"
    return str(guess) if (guess / "gust").is_dir() else ""


DEFAULTS: dict = {
    "setup_done": False,
    # How the team addresses you: "Sir", "Ma'am", "Boss", your name… Empty = no title, just "you".
    "address_as": "",
    "providers": {
        "ollama": {"kind": "ollama", "label": "Ollama (on this Mac)", "base_url": "http://127.0.0.1:11434", "num_ctx": 32768},
        "anthropic": {"kind": "anthropic", "label": "Anthropic (Claude)"},
        "openai": {"kind": "openai", "label": "OpenAI", "base_url": "https://api.openai.com/v1"},
        "openrouter": {"kind": "openai", "label": "OpenRouter", "base_url": "https://openrouter.ai/api/v1"},
        "lmstudio": {"kind": "openai", "label": "LM Studio (on this Mac)", "base_url": "http://127.0.0.1:1234/v1"},
    },
    # The model every AI uses unless its profile picks another one.
    "default_model": {"provider": "ollama", "model": ""},
    "voice": {
        # any OpenAI-compatible /audio/transcriptions. language: the one you speak (e.g. "en"); speech
        # that's clearly in another script (background TV, people nearby) is then ignored. "" = any.
        "stt": {"provider": "ollama", "model": "gemma4:e2b", "language": ""},
        "tts": {"engine": "auto", "voice_home": _default_voice_home(), "openai_voice": "alloy"},
        "hear_team": False,     # also speak what the AIs say to each other
    },
    "safety": {
        "countdown_seconds": 3,   # pause before an approved-in-advance risky action, so you can stop it
        "approval_timeout": 300,  # an unanswered approval is a no
        # What happens for each kind of risky action: "ask" (default), "auto" (countdown only) or "block".
        "policy": {"send": "ask", "delete": "ask", "purchase": "ask", "publish": "ask", "submit": "ask", "social": "ask",
                   "shell": "ask", "script": "ask", "settings": "ask", "account": "ask", "open": "ask"},
    },
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


class Settings:
    def __init__(self) -> None:
        self.data = self._load()

    def _load(self) -> dict:
        try:
            saved = json.loads(SETTINGS_FILE.read_text())
        except (OSError, ValueError):
            saved = {}
        return _merge(DEFAULTS, saved)

    def save(self) -> None:
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2))
        tmp.replace(SETTINGS_FILE)

    def update(self, patch: dict) -> dict:
        self.data = _merge(self.data, patch)
        self.save()
        return self.data

    def __getitem__(self, key: str):
        return self.data[key]


settings = Settings()
