"""The team: who's in the mind, what each one is for, and what each may touch.

Saved in data/team.json. The setup wizard writes it from your answers; you can edit it in Settings.
The suggested names are only suggestions: every user names their own team.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

from .. import host
from ..config import TEAM_FILE

COLORS = ["#7aa2ff", "#ff9e64", "#9ece6a", "#bb9af7", "#7dcfff", "#e0af68", "#f7768e", "#73daca"]


@dataclass
class Profile:
    id: str
    name: str
    role: str = "specialist"          # "lead" (talks to you) or "specialist"
    purpose: str = ""
    personality: str = ""
    skills: list[str] = field(default_factory=list)
    model: dict = field(default_factory=dict)   # {"provider": ..., "model": ...}; empty = the default model
    think: str = "off"                # how hard the model thinks: off / low / high
    voice: str = ""                   # voice id for speaking
    color: str = "#7aa2ff"
    max_steps: int = 30

    def __post_init__(self) -> None:
        self.skills = ["computer" if s == "mac" else s for s in self.skills]      # its name before Windows was supported

    def public(self) -> dict:
        return asdict(self)


# Suggestions for setup: roles first; the names are what this repo suggests and anyone can change.
SUGGESTED = [
    Profile("vizion", "Vizion", "lead",
            "Talks with you, works out what you want, hands each job to the right teammate and tells you how it went.",
            "Calm, courteous and precise, with a touch of dry wit. Speaks in short, clear sentences.", [], think="low", color="#e9e4ff"),
    Profile("jarvys", "Jarvys", "specialist",
            f"Operates the {host.COMPUTER}: opens apps, clicks, types, uses menus and shortcuts, works with files.",
            "Dry, efficient and quietly witty.", ["computer", "files"], color="#7aa2ff"),
    Profile("edyth", "Edyth", "specialist",
            "The web expert: searches, reads pages, compares, fills in forms in her own browser.",
            "Sharp and curious; gets to the point.", ["browser"], color="#ff9e64"),
    Profile("fryday", "Fryday", "specialist",
            "Keeps you organised: calendar, reminders, notes, and drafting emails for you to send.",
            "Friendly, practical and on top of things.", ["organizer"], color="#9ece6a"),
]


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "ai"


class Team:
    def __init__(self, members: list[Profile]):
        self.members = members

    @classmethod
    def load(cls) -> Team:
        try:
            raw = json.loads(TEAM_FILE.read_text(encoding="utf-8"))
            known = set(Profile.__dataclass_fields__)
            return cls([Profile(**{k: v for k, v in m.items() if k in known}) for m in raw])
        except (OSError, ValueError, TypeError):
            return cls([Profile(**asdict(p)) for p in SUGGESTED])

    def save(self) -> None:
        TEAM_FILE.write_text(json.dumps([m.public() for m in self.members], indent=2), encoding="utf-8")

    @property
    def lead(self) -> Profile:
        return next((m for m in self.members if m.role == "lead"), self.members[0])

    @property
    def specialists(self) -> list[Profile]:
        return [m for m in self.members if m is not self.lead]

    def find(self, who: str) -> Profile | None:
        w = (who or "").strip().lower()
        for m in self.members:
            if w in (m.id, m.name.lower()):
                return m
        # spoken names come back in the usual spelling, not the team's ("i" for "y", "s" for "z")
        squash = lambda s: re.sub(r"[^a-z]", "", s.lower()).replace("y", "i").replace("z", "s")  # noqa: E731
        for m in self.members:
            if squash(m.name) == squash(w):
                return m
        return None

    def public(self) -> list[dict]:
        return [m.public() for m in self.members]
