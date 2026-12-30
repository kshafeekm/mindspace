"""Dates as the AIs write them."""

from __future__ import annotations

from datetime import datetime


def parse_when(s: str) -> datetime:
    s = s.strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    raise ValueError(f"Use a date like 2026-12-16 14:30, not {s!r}.")


def today() -> datetime:
    return datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
