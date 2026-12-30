"""Listening and speaking, for every AI in its own voice.

Listening: your words (a WAV recorded by the page) go to an OpenAI-style /audio/transcriptions
route. By default that's Ollama with Gemma 4 E2B, on this computer.

Speaking: each AI's profile names a voice as "engine:id":
  gust:<id>     Gust, a real-time Apple-GPU build of Breeze TTS 2 (best; needs Gust installed). The
                voice is cloned from a reference clip: data/voices/<id>/reference.wav + .txt, or
                <voice folder>/<id>/voice/reference.wav + .txt (voices you made before).
  say:<name>    a voice built into macOS or Windows (always there; e.g. say:Daniel, say:Zira)
  openai:<name> OpenAI's text-to-speech (needs an OpenAI key; e.g. openai:alloy)
All three stream raw 24 kHz 16-bit mono PCM to the page, which plays it as it arrives.

Gust is shared: if one is already running on 127.0.0.1:8080 (another app may use the same one), it's
used as is. Otherwise Mindspace starts it, bound to this computer only, and stops it after 15 idle minutes.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import re
import subprocess
import tempfile
import time
import unicodedata
import wave
from collections.abc import AsyncIterator
from pathlib import Path

import httpx

from .. import host
from ..config import DATA_DIR, settings
from ..services import is_local
from . import hosted

VOICES_DIR = DATA_DIR / "voices"
CANDIDATES_DIR = VOICES_DIR / "candidates"
GUST_URL = "http://127.0.0.1:8080"
GUST_LOG = DATA_DIR / "gust.log"
IDLE_STOP = 15 * 60
SPEED_ENV = {"BREEZE_MLX_COMPILE": "1", "BREEZE_MLX_FAST_FIRST": "6", "BREEZE_MLX_CACHE_GB": "1"}
RATE = 24000
for d in (VOICES_DIR, CANDIDATES_DIR):
    d.mkdir(parents=True, exist_ok=True)


def voice_home() -> Path | None:
    p = settings["voice"]["tts"].get("voice_home") or ""
    return Path(os.path.expanduser(p)) if p else None


def _gust_paths() -> dict | None:
    home = voice_home()
    if home is None:
        return None
    return {"dir": home / "gust", "python": home / "gust" / ".venv" / "bin" / "python",
            "model": home / "models" / "gust-breeze-tts-2", "voices": home / "gust-voices"}


def gust_installed() -> bool:
    if host.WINDOWS:          # it's built for Apple's graphics chips
        return False
    p = _gust_paths()
    return bool(p and p["python"].exists() and (p["model"] / "config.json").exists())


def reference_for(voice_id: str) -> Path | None:
    """The folder with reference.wav + reference.txt for a Gust voice."""
    own = VOICES_DIR / voice_id
    if (own / "reference.wav").exists() and (own / "reference.txt").exists():
        return own
    home = voice_home()
    if home and (home / voice_id / "voice" / "reference.wav").exists():   # a voice made before, outside Mindspace
        return home / voice_id / "voice"
    return None


def engine_of(voice: str, engine: str = "") -> tuple[str, str]:
    """("gust" | "say" | a hosted service, voice id; "" = pick one). `engine` or the setting overrides the
    voice's own. A Gust voice falls back to the computer's own voices when Gust isn't installed."""
    eng, _, vid = voice.partition(":") if ":" in voice else ("gust", "", voice)
    choice = engine or settings["voice"]["tts"].get("engine") or "auto"
    if choice != "auto" and choice != eng:
        eng, vid = choice, ""
    if eng == "gust" and (not gust_installed() or not vid or reference_for(vid) is None):
        return "say", ""
    return eng, vid


# ── Gust ─────────────────────────────────────────────────────────────────────────────────────
class Gust:
    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.state = "stopped"        # stopped | starting | ready | error
        self.error: str | None = None
        self.last_used = 0.0
        self.registered: set[str] = set()
        self._lock = asyncio.Lock()
        self._reaper: asyncio.Task | None = None

    async def health(self) -> str | None:
        try:
            async with httpx.AsyncClient(base_url=GUST_URL, timeout=2.0) as c:
                r = await c.get("/health")
            return "ok" if r.status_code == 200 else (r.json().get("status") or "error")
        except (httpx.HTTPError, ValueError):
            return None

    async def ensure(self) -> None:
        if self.state == "ready" and await self.health() == "ok":
            self.last_used = time.time()
            return
        async with self._lock:
            if await self.health() == "ok":
                self.state, self.error, self.last_used = "ready", None, time.time()
                return
            p = _gust_paths()
            if not gust_installed() or p is None:
                self.state, self.error = "error", "Gust isn't installed (see the README), so the computer's own voices are used."
                raise RuntimeError(self.error)
            self.state, self.error = "starting", None
            if self.proc is None or self.proc.poll() is not None:
                p["voices"].mkdir(parents=True, exist_ok=True)
                log = open(GUST_LOG, "ab")   # noqa: SIM115 — the child owns it from here
                # Gust's own launcher listens on every network interface with CORS open to any site;
                # started here it listens on this computer only, with no CORS.
                self.proc = subprocess.Popen(
                    [str(p["python"]), "-m", "breeze_infer.api", str(p["model"]), "--host", "127.0.0.1", "--port", "8080",
                     "--ws-port", "disabled", "--chunk-first", "1", "--chunk-max", "1", "--voices-dir", str(p["voices"])],
                    cwd=p["dir"], env={**os.environ, **SPEED_ENV}, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            for _ in range(360):
                h = await self.health()
                if h == "ok":
                    break
                if h not in (None, "loading"):
                    self.state, self.error = "error", f"The voice server reports: {h}"
                    raise RuntimeError(self.error)
                if self.proc.poll() is not None:
                    self.state, self.error = "error", "The voice server stopped while loading (see data/gust.log)."
                    raise RuntimeError(self.error)
                await asyncio.sleep(0.5)
            else:
                self.state, self.error = "error", "The voice server took over 3 minutes to load."
                raise RuntimeError(self.error)
            self.state, self.last_used = "ready", time.time()
            if self._reaper is None or self._reaper.done():
                self._reaper = asyncio.create_task(self._stop_when_idle())

    async def _stop_when_idle(self) -> None:
        while self.proc is not None and self.proc.poll() is None:
            await asyncio.sleep(60)
            if time.time() - self.last_used > IDLE_STOP:
                await asyncio.to_thread(self.stop)

    def stop(self) -> None:
        """Stop the Gust that Mindspace started (one started by another app is left alone)."""
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.state = "stopped"
        self.proc = None

    async def register(self, voice_id: str, force: bool = False) -> None:
        await self.ensure()
        if voice_id in self.registered and not force:
            return
        ref = reference_for(voice_id)
        if ref is None:
            raise RuntimeError(f"No reference clip for the voice {voice_id!r}.")
        async with httpx.AsyncClient(base_url=GUST_URL, timeout=httpx.Timeout(60.0, connect=3.0)) as c:
            r = await c.get("/v1/voices")
            r.raise_for_status()
            exists = any(v.get("id") == voice_id for v in r.json())
            if exists and force:
                await c.delete(f"/v1/voices/{voice_id}")
                exists = False
            if not exists:
                r = await c.post("/v1/voices", data={"name": voice_id, "ref_text": (ref / "reference.txt").read_text(encoding="utf-8").strip()},
                                 files={"ref_audio": ("reference.wav", (ref / "reference.wav").read_bytes(), "audio/wav")})
                if r.status_code not in (200, 201, 409):
                    raise RuntimeError(_err(r))
        self.registered.add(voice_id)

    async def stream(self, fields: dict) -> AsyncIterator[bytes]:
        """POST /v1/audio/speech and pass the PCM through as it's made. Cancelling this (you
        interrupted) closes the request, and Gust stops within one chunk."""
        await self.ensure()
        c = httpx.AsyncClient(base_url=GUST_URL, timeout=httpx.Timeout(connect=3.0, read=60.0, write=10.0, pool=3.0))
        try:
            for _ in range(40):
                r = await c.send(c.build_request("POST", "/v1/audio/speech", data=fields), stream=True)
                if r.status_code == 409:   # still finishing the line that was just cut off
                    await r.aclose()
                    await asyncio.sleep(0.1)
                    continue
                if r.status_code >= 400:
                    await r.aread()
                    raise RuntimeError(f"Voice server: {_err(r)}")
                try:
                    async for chunk in r.aiter_raw():
                        self.last_used = time.time()
                        yield chunk
                finally:
                    await r.aclose()
                return
            raise RuntimeError("The voice server is still busy with another line.")
        finally:
            await c.aclose()


def _err(r: httpx.Response) -> str:
    try:
        body = r.json()
        return str(body.get("error") or body.get("detail") or body)
    except ValueError:
        return r.text[:300]


gust = Gust()


# ── speaking ─────────────────────────────────────────────────────────────────────────────────
_SAY_DEFAULTS = ["Daniel", "Samantha", "Karen", "Moira", "Rishi", "Tessa", "Alex", "Fred"]


async def speak(text: str, voice: str, slot: int = 0, engine: str = "") -> AsyncIterator[bytes]:
    """24 kHz s16le PCM for one line. `slot` gives each AI a different voice when none is picked."""
    eng, vid = engine_of(voice, engine)
    if eng == "gust":
        await gust.register(vid)
        async for chunk in gust.stream({"voice_id": vid, "text": text}):
            yield chunk
    elif eng in hosted.SPEAKERS:
        async for chunk in hosted.speak(eng, text, vid, slot):
            yield chunk
    else:
        yield await _say(text, vid or ("" if host.WINDOWS else _SAY_DEFAULTS[slot % len(_SAY_DEFAULTS)]), slot)


async def _say(text: str, name: str, slot: int = 0) -> bytes:
    if host.WINDOWS:
        from ..windows import speech
        return await asyncio.to_thread(speech.speak, text, name, slot)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "say.wav"
        args = ["say", "-o", str(out), f"--data-format=LEI16@{RATE}"]
        if name:
            args += ["-v", name]
        proc = await asyncio.create_subprocess_exec(*args, "--", text, stdout=asyncio.subprocess.DEVNULL,
                                                    stderr=asyncio.subprocess.PIPE)
        _, err = await proc.communicate()
        if proc.returncode and name:   # that voice isn't installed: the system voice instead
            return await _say(text, "")
        if proc.returncode:
            raise RuntimeError(err.decode(errors="replace").strip() or "say failed")
        with wave.open(str(out)) as w:
            return w.readframes(w.getnframes())


def say_voices() -> list[str]:
    """English voices built into this computer."""
    if host.WINDOWS:
        from ..windows import speech
        return speech.voices()
    out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
    names = []
    for line in out.splitlines():
        m = re.match(r"^(.+?)\s{2,}(en[_-]\w+)", line)
        if m and "(" not in m.group(1):
            names.append(m.group(1).strip())
    return names


async def check_listening(provider: str = "", model: str = "") -> dict:
    """Have the computer say a line, and see what the speech-to-text service makes of it: no microphone needed."""
    line = "Hello, can you hear me clearly?"
    pcm = await _say(line, "")
    r = await transcribe(base64.b64encode(wav_bytes(pcm)).decode(), provider, model)
    return {"said": line, "heard": r["text"] or r.get("heard", ""), "ms": r["ms"]}


# ── voice design (Gust): invent a voice from a description, then keep one take as its reference ──
async def design(agent_id: str, instruction: str, text: str, seeds: list[int]) -> list[dict]:
    out = []
    for seed in seeds:
        pcm = bytearray()
        async for chunk in gust.stream({"text": text, "instruction": instruction, "cfg_scale": "4", "seed": str(seed)}):
            pcm += chunk
        name = f"{agent_id}-{seed}.wav"
        _write_wav(CANDIDATES_DIR / name, bytes(pcm))
        (CANDIDATES_DIR / f"{agent_id}-{seed}.json").write_text(json.dumps({"instruction": instruction, "text": text, "seed": seed}), encoding="utf-8")
        out.append({"file": name, "url": f"/voices/candidates/{name}", "seconds": round(len(pcm) / 2 / RATE, 1), "seed": seed})
    return out


async def adopt(agent_id: str, candidate: str) -> str:
    """Make a designed take the AI's voice: its reference clip, registered with Gust as `agent_id`."""
    src = CANDIDATES_DIR / Path(candidate).name
    meta = json.loads(src.with_suffix(".json").read_text(encoding="utf-8"))
    dest = VOICES_DIR / agent_id
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "reference.wav").write_bytes(src.read_bytes())
    (dest / "reference.txt").write_text(meta["text"], encoding="utf-8")
    (dest / "description.txt").write_text(meta["instruction"], encoding="utf-8")
    gust.registered.discard(agent_id)
    await gust.register(agent_id, force=True)
    return f"gust:{agent_id}"


def _write_wav(path: Path, pcm: bytes) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)


# ── listening ────────────────────────────────────────────────────────────────────────────────
def stt_local() -> bool:
    """Whether speech to text runs on this computer: then the page can also ask for your words as you talk,
    several times per sentence. A hosted service would charge for each of those."""
    return is_local(settings["providers"].get(settings["voice"]["stt"]["provider"], {}))


async def warm_listening() -> None:
    """Load the speech-to-text model before your first sentence needs it."""
    if stt_local():
        await transcribe(base64.b64encode(wav_bytes(bytes(RATE))).decode())      # half a second of silence


async def transcribe(wav_b64: str, provider: str = "", model: str = "") -> dict:
    wav = base64.b64decode(wav_b64, validate=True)
    stt = settings["voice"]["stt"]
    pid, model = provider or stt["provider"], model or stt["model"]
    lang = (stt.get("language") or "").strip().lower()
    started = time.perf_counter()
    text = (await hosted.hear(pid, settings["providers"].get(pid, {}), model, wav, lang)).strip()
    ms = round((time.perf_counter() - started) * 1000)
    why = noise_reason(text, lang)
    if why:
        return {"text": "", "ignored": why, "heard": text[:200], "ms": ms}
    return {"text": text, "ms": ms}


# Languages written in Latin letters: for these, text that's mostly in another script isn't you.
_LATIN_LANGS = {"en", "fr", "de", "es", "it", "pt", "nl", "sv", "da", "no", "nb", "fi", "pl", "cs", "ro", "hu",
                "tr", "id", "ms", "vi", "sw", "ga", "cy", "is", "et", "lv", "lt", "sk", "sl", "hr", "tl"}


_ECHO = re.compile(r"only output the transcription|specific instructions for formatting the answer", re.I)


def noise_reason(text: str, lang: str = "") -> str:
    """Why a transcript looks like background sound rather than you ("" if it looks like you).
    The speech model writes down whatever it hears, in whatever language, so a TV or people talking
    nearby come through as text. Each such line would otherwise reach the lead and cut it off."""
    if _ECHO.search(text):   # on near-silence the speech model can write back its own instructions
        return "the speech model's own instructions"
    bare = re.sub(r"[\[(*][^\])*]*[\])*]", " ", text)          # [music], (noise), *silence*
    letters = [ch for ch in bare if ch.isalpha()]
    if not letters:
        return "no words"
    if lang in _LATIN_LANGS:
        other = sum(1 for ch in letters if not unicodedata.name(ch, "").startswith("LATIN"))
        if other / len(letters) > 0.3:
            return f"not {lang}"
    return ""


async def status() -> dict:
    h = await gust.health()
    if h == "ok":
        gust.state = "ready"
    elif gust.state == "ready":
        gust.state = "stopped"
    return {"gust_installed": gust_installed(), "gust_possible": not host.WINDOWS, "gust": gust.state, "gust_error": gust.error,
            "engine": settings["voice"]["tts"].get("engine", "auto"), "stt": settings["voice"]["stt"], "stt_local": stt_local(),
            "sample_rate": RATE, "voices": sorted(p.name for p in VOICES_DIR.iterdir() if (p / "reference.wav").exists()),
            "home_voices": home_voices(), "candidates": candidates()}


def home_voices() -> list[str]:
    """Voices already made in the voice folder (<id>/voice/reference.wav + reference.txt)."""
    home = voice_home()
    if not home or not home.is_dir():
        return []
    return sorted(p.parent.parent.name for p in home.glob("*/voice/reference.wav") if (p.parent / "reference.txt").exists())


def candidates() -> dict[str, list[dict]]:
    """Designed takes waiting to be picked, by AI id."""
    out: dict[str, list[dict]] = {}
    for wav in sorted(CANDIDATES_DIR.glob("*.wav")):
        agent, _, seed = wav.stem.rpartition("-")
        out.setdefault(agent, []).append({"file": wav.name, "url": f"/voices/candidates/{wav.name}", "seed": seed})
    return out


def wav_bytes(pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return buf.getvalue()
