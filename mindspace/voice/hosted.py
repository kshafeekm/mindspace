"""Hosted speech: for a computer that's too small to run its own, or a voice you like better.

`hear` turns a WAV into text, `speak` turns a line into 24 kHz s16le PCM as it arrives, and `voices`
lists what you can pick. Each service uses the same saved key as everywhere else in Mindspace.
"""

from __future__ import annotations

import array
import base64
import struct
import sys
from collections.abc import AsyncIterator
from contextlib import contextmanager
from urllib.parse import quote

import httpx
import openai

from .. import secrets
from ..services import SERVICES, is_local

RATE = 24000
_TIMEOUT = httpx.Timeout(60.0, connect=8.0)

# One voice per AI when none is picked. ElevenLabs has no fixed list: its voices come from the account.
VOICES: dict[str, list[str]] = {
    "openai": ["cedar", "marin", "ash", "coral", "sage", "verse", "ballad", "echo", "shimmer", "alloy"],
    "deepgram": [f"aura-2-{n}-en" for n in (
        "draco", "thalia", "apollo", "andromeda", "orion", "helena", "arcas", "athena", "aries", "asteria", "atlas", "aurora",
        "callista", "cora", "cordelia", "delia", "electra", "harmonia", "hera", "hermes", "hyperion", "iris", "janus", "juno",
        "jupiter", "luna", "mars", "minerva", "neptune", "odysseus", "ophelia", "orpheus", "pandora", "phoebe", "pluto",
        "saturn", "selene", "theia", "vesta", "zeus", "amalthea")],
    "groq": ["daniel", "hannah", "troy", "autumn", "austin", "diana"],
}
SPEAKERS = tuple(pid for pid, s in SERVICES.items() if s.get("speak"))
_BAD_KEY = "OpenAI didn't accept the API key. Check it in Settings → Voice."
_eleven: dict[str, list[dict]] = {}          # key -> the account's voices


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=_TIMEOUT)


@contextmanager
def _reaching(pid: str, conf: dict | None = None):
    """A service that can't be reached, in words."""
    try:
        yield
    except (httpx.TransportError, openai.APIConnectionError, OSError, TimeoutError) as e:
        label = _label(pid) if pid in SERVICES else (conf or {}).get("label", pid)
        what = "Is it running?" if conf and is_local(conf) else "Check your connection."
        raise RuntimeError(f"Couldn't reach {label}. {what}") from e


def _label(pid: str) -> str:
    return SERVICES.get(pid, {}).get("label", pid)


def _key(pid: str) -> str:
    key = secrets.get_key(pid)
    if not key:
        raise RuntimeError(f"{_label(pid)} needs an API key. Add it in Settings → Voice.")
    return key


def _fail(pid: str, r: httpx.Response) -> RuntimeError:
    """What went wrong, from whichever field this service puts it in."""
    try:
        body = r.json()
        err = body.get("error") or body.get("detail") or body.get("err_msg") or body.get("message") or body
        msg = err.get("message") or str(err) if isinstance(err, dict) else str(err)
    except (ValueError, AttributeError):
        msg = r.text[:200]
    if r.status_code in (401, 403):
        return RuntimeError(f"{_label(pid)} didn't accept the API key. Check it in Settings → Voice. ({msg[:200]})")
    if r.status_code == 429:
        return RuntimeError(f"{_label(pid)} says you've reached a limit, or the account has no credit left. ({msg[:200]})")
    return RuntimeError(f"{_label(pid)}: {msg[:300]}")


# ── listening ────────────────────────────────────────────────────────────────────────────────
async def hear(pid: str, conf: dict, model: str, wav: bytes, lang: str) -> str:
    with _reaching(pid, conf):
        return await _hear(pid, conf, model, wav, lang)


async def _hear(pid: str, conf: dict, model: str, wav: bytes, lang: str) -> str:
    async with client() as c:
        if pid == "deepgram":
            r = await c.post("https://api.deepgram.com/v1/listen", content=wav,
                             params={"model": model, "smart_format": "true", "language": lang or "multi"},
                             headers={"Authorization": f"Token {_key(pid)}", "Content-Type": "audio/wav"})
            if r.status_code >= 400:
                raise _fail(pid, r)
            return r.json()["results"]["channels"][0]["alternatives"][0]["transcript"]
        if pid == "elevenlabs":
            r = await c.post("https://api.elevenlabs.io/v1/speech-to-text", headers={"xi-api-key": _key(pid)},
                             data={"model_id": model, "tag_audio_events": "false", **({"language_code": lang} if lang else {})},
                             files={"file": ("speech.wav", wav, "audio/wav")})
            if r.status_code >= 400:
                raise _fail(pid, r)
            return r.json()["text"]
        # Everyone else speaks OpenAI's format, Ollama included.
        if conf.get("kind") not in ("ollama", "openai"):
            raise RuntimeError("Pick a service that can listen, in Settings → Voice.")
        base = conf.get("base_url", "").rstrip("/") + ("/v1" if conf["kind"] == "ollama" else "")
        key = _key(pid) if pid in SERVICES else None if is_local(conf) else secrets.get_key(pid)
        data = {"model": model, "response_format": "json"}
        if pid == "openai" and "whisper" not in model and "gpt-4o" not in model:
            data |= {"languages[]": lang} if lang else {}        # its newer models take a list, and no temperature
        else:
            data |= {"temperature": "0", **({"language": lang} if lang else {})}
        # Loading a local model for the first time can take a while.
        r = await c.post(f"{base}/audio/transcriptions", data=data, headers={"Authorization": f"Bearer {key}"} if key else {},
                         files={"file": ("speech.wav", wav, "audio/wav")}, timeout=httpx.Timeout(120.0, connect=5.0))
        if r.status_code >= 400:
            raise _fail(pid, r) if pid in SERVICES else RuntimeError(f"{conf.get('label', pid)}: {_reason(r)}")
        return r.json().get("text", "")


def _reason(r: httpx.Response) -> str:
    try:
        return str(r.json()["error"]["message"])[:300]
    except (ValueError, KeyError, TypeError):
        return r.text[:300]


# ── speaking ─────────────────────────────────────────────────────────────────────────────────
async def voices(pid: str) -> list[dict]:
    """[{id, name}] to choose from."""
    if pid == "elevenlabs":
        key = _key(pid)
        if key not in _eleven:
            with _reaching(pid):
                async with client() as c:
                    r = await c.get("https://api.elevenlabs.io/v2/voices", params={"page_size": 100}, headers={"xi-api-key": key})
            if r.status_code >= 400:
                raise _fail(pid, r)
            _eleven.clear()
            _eleven[key] = [{"id": v["voice_id"], "name": v.get("name") or v["voice_id"]} for v in r.json()["voices"]]
        return _eleven[key]
    if pid not in VOICES:
        raise RuntimeError(f"{_label(pid)} can't speak.")
    return [{"id": v, "name": v.removeprefix("aura-2-").removesuffix("-en").capitalize()} for v in VOICES[pid]]


async def speak(pid: str, text: str, voice: str, slot: int = 0) -> AsyncIterator[bytes]:
    with _reaching(pid):
        async for chunk in _speak(pid, text, voice, slot):
            yield chunk


async def _speak(pid: str, text: str, voice: str, slot: int) -> AsyncIterator[bytes]:
    key = _key(pid)
    if pid == "openai":
        async for chunk in _openai(key, text, voice if voice in VOICES[pid] else VOICES[pid][slot % len(VOICES[pid])]):
            yield chunk
        return
    if not voice:
        options = await voices(pid)
        if not options:
            raise RuntimeError("There are no voices in your ElevenLabs account yet. Add one there first.")
        voice = options[slot % len(options)]["id"]
    if pid == "elevenlabs":
        async for chunk in _stream(pid, f"https://api.elevenlabs.io/v1/text-to-speech/{quote(voice, safe='')}/stream",
                                   {"output_format": "pcm_24000"}, {"xi-api-key": key}, {"text": text, "model_id": "eleven_v4_turbo"}):
            yield chunk
    elif pid == "deepgram":
        async for chunk in _stream(pid, "https://api.deepgram.com/v1/speak",
                                   {"model": voice, "encoding": "linear16", "sample_rate": str(RATE), "container": "none"},
                                   {"Authorization": f"Token {key}"}, {"text": text}):
            yield chunk
    elif pid == "groq":
        for part in split(text, 200):        # the most it takes at once
            wav = b""
            async for chunk in _stream(pid, "https://api.groq.com/openai/v1/audio/speech", {}, {"Authorization": f"Bearer {key}"},
                                       {"model": "canopylabs/orpheus-v1-english", "voice": voice, "input": part, "response_format": "wav"}):
                wav += chunk
            yield pcm_of(wav)


async def _stream(pid: str, url: str, params: dict, headers: dict, body: dict) -> AsyncIterator[bytes]:
    async with client() as c, c.stream("POST", url, params=params, headers=headers, json=body) as r:
        if r.status_code >= 400:
            await r.aread()
            raise _fail(pid, r)
        async for chunk in r.aiter_bytes():
            yield chunk


async def _openai(key: str, text: str, voice: str) -> AsyncIterator[bytes]:
    """OpenAI's speech now comes from its realtime model, over a WebSocket (its older speech models
    stop on 6 January 2027). It reads the line it's given, though it can change a word."""
    try:
        async with openai.AsyncOpenAI(api_key=key).realtime.connect(model="gpt-realtime-2.1-mini") as conn:
            await conn.response.create(response={
                "output_modalities": ["audio"], "instructions": "Read the supplied text aloud exactly as written.",
                "audio": {"output": {"format": {"type": "audio/pcm", "rate": RATE}, "voice": voice}},
                "input": [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}]})
            async for event in conn:
                if event.type == "response.output_audio.delta":
                    yield base64.b64decode(event.delta)
                elif event.type == "error":
                    bad_key = "API key" in event.error.message
                    raise RuntimeError(_BAD_KEY if bad_key else f"OpenAI: {event.error.message}")
                elif event.type == "response.done":
                    if event.response.status not in ("completed", None):
                        raise RuntimeError(f"OpenAI couldn't speak that line ({event.response.status}).")
                    return
    except openai.OpenAIError as e:
        raise RuntimeError(f"OpenAI: {str(e)[:300]}") from e
    except Exception as e:
        status = getattr(getattr(e, "response", None), "status_code", None)     # the WebSocket was turned down
        if status is None:
            raise
        raise RuntimeError(_BAD_KEY if status in (401, 403)
                           else f"OpenAI's voice couldn't start ({status}).") from e


def split(text: str, limit: int) -> list[str]:
    """Pieces of at most `limit` characters, broken at the last space that fits."""
    out, text = [], text.strip()
    while len(text) > limit:
        cut = text.rfind(" ", 1, limit + 1)
        cut = cut if cut > 0 else limit
        out.append(text[:cut].strip())
        text = text[cut:].strip()
    return [*out, text] if text else out


def pcm_of(wav: bytes) -> bytes:
    """The samples of a 16-bit WAV as mono 24 kHz PCM. A streamed WAV can't know its own length, so its
    header may claim any size: take what's there."""
    if wav[:4] != b"RIFF":
        raise RuntimeError("The service sent audio in a format Mindspace can't read.")
    channels, rate, bits, at = 1, RATE, 16, 12
    while at + 8 <= len(wav):
        name, size = wav[at:at + 4], struct.unpack("<I", wav[at + 4:at + 8])[0]
        if name == b"fmt ":
            channels, rate = struct.unpack("<HI", wav[at + 10:at + 16])
            bits = struct.unpack("<H", wav[at + 22:at + 24])[0]
        elif name == b"data":
            break
        at += 8 + size + size % 2
    if bits != 16:
        raise RuntimeError("The service sent audio in a format Mindspace can't read.")
    data = wav[at + 8:]
    samples = array.array("h", data[:len(data) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    samples = samples[::channels]
    if rate != RATE and samples:
        n, last = len(samples) * RATE // rate, len(samples) - 1
        out = array.array("h", bytes(2 * n))
        for i in range(n):
            x = i * rate / RATE
            j = min(int(x), last)
            out[i] = round(samples[j] + (samples[min(j + 1, last)] - samples[j]) * (x - int(x)))
        samples = out
    if sys.byteorder == "big":
        samples.byteswap()
    return samples.tobytes()
