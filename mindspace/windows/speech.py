"""The voices built into Windows, through its speech service (SAPI)."""

from __future__ import annotations

import tempfile
import wave
from pathlib import Path

from .com import ComThread, call, create, put

_speech = ComThread("speech", "Windows' voices aren't answering.")
_FORMAT_24K_MONO = 26            # SAFT24kHz16BitMono, what the page plays
_WRITE, _PLAIN_TEXT = 3, 16      # open a file for writing; read < and > as text, not as markup
_NEWER = r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech_OneCore\Voices"      # the ones Settings installs


def _tokens() -> list[tuple[str, str, object]]:
    """(name, language, voice) of every voice, the classic ones first."""
    lists = [call(create("SAPI.SpVoice"), "GetVoices")]
    try:
        newer = create("SAPI.SpObjectTokenCategory")
        call(newer, "SetId", _NEWER, False)
        lists.append(call(newer, "EnumerateTokens"))
    except Exception:  # noqa: BLE001 — none on this PC
        pass
    out, seen = [], set()
    for tokens in lists:
        for i in range(call(tokens, "Count")):
            token = call(tokens, "Item", i)
            name = str(call(token, "GetDescription")).split(" - ")[0].removeprefix("Microsoft ").removesuffix(" Desktop").strip()
            if name and name not in seen:
                seen.add(name)
                out.append((name, str(call(token, "GetAttribute", "Language")), token))
    return out


def is_english(language: str) -> bool:
    """`language` is a list of Windows language numbers in hex, e.g. "409;9". The low ten bits say which language."""
    try:
        return int(language.split(";")[0], 16) & 0x3FF == 9
    except ValueError:
        return False


def _names() -> list[str]:
    return [name for name, language, _ in _tokens() if is_english(language)]


def voices() -> list[str]:
    """English voices on this PC."""
    return _speech.run(_names)


def _speak(text: str, name: str, slot: int, path: str) -> None:
    tokens = _tokens()
    english = [t for t in tokens if is_english(t[1])] or tokens
    chosen = next((t[2] for t in tokens if t[0].lower() == name.lower()), None) if name else None
    if chosen is None and english:
        chosen = english[slot % len(english)][2]
    try:
        _write(text, chosen, path)
    except Exception:  # noqa: BLE001 — some of the newer voices are only for Windows itself: use the standard one
        _write(text, None, path)


def _write(text: str, token, path: str) -> None:
    voice, file, form = create("SAPI.SpVoice"), create("SAPI.SpFileStream"), create("SAPI.SpAudioFormat")
    put(form, "Type", _FORMAT_24K_MONO)
    put(file, "Format", form)
    call(file, "Open", path, _WRITE, False)
    try:
        if token is not None:
            put(voice, "Voice", token)
        put(voice, "AudioOutputStream", file)
        call(voice, "Speak", text, _PLAIN_TEXT)
    finally:
        call(file, "Close")


def speak(text: str, name: str = "", slot: int = 0) -> bytes:
    """One line as raw 24 kHz 16-bit mono sound. `slot` gives each AI a different voice when none is picked."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        path = Path(tmp) / "line.wav"
        _speech.run(_speak, text, name, slot, str(path), timeout=60)
        with wave.open(str(path)) as w:
            return w.readframes(w.getnframes())
