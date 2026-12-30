"""Hosted listening and speaking, against mocked HTTP (no keys, no cost, no sound)."""

import asyncio
import io
import json
import struct
import wave

import httpx
import pytest

from mindspace import secrets
from mindspace.config import settings
from mindspace.voice import engine, hosted


@pytest.fixture
def net(monkeypatch):
    """Requests go to `answer`; returns the requests seen."""
    seen = []

    class Net:
        answer = staticmethod(lambda req: httpx.Response(200, json={"text": "hello"}))
        requests = seen

    def handler(req):
        seen.append(req)
        return Net.answer(req)

    monkeypatch.setattr(hosted, "client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(secrets, "get_key", lambda pid: f"key-{pid}")
    hosted._eleven.clear()
    return Net


def hear(pid, model, lang="en"):
    return asyncio.run(hosted.hear(pid, settings["providers"].get(pid, {}), model, b"RIFFwav", lang))


def say(pid, text="Hi there.", voice="", slot=0):
    async def go():
        return [c async for c in hosted.speak(pid, text, voice, slot)]
    return asyncio.run(go())


def fields(req):
    """A form's plain fields."""
    parts = req.content.split(b"--" + req.headers["content-type"].split("boundary=")[1].encode())
    return {p.split(b'name="')[1].split(b'"')[0].decode(): p.split(b"\r\n\r\n", 1)[1].rstrip(b"\r\n").decode()
            for p in parts if b'name="' in p and b"filename=" not in p}


def wav(rate=24000, samples=(1, 2, 3, 4), channels=1):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return buf.getvalue()


# ── listening ────────────────────────────────────────────────────────────────────────────────
def test_openai_takes_a_list_of_languages_and_no_temperature(net):
    assert hear("openai", "gpt-transcribe") == "hello"
    req = net.requests[0]
    assert str(req.url) == "https://api.openai.com/v1/audio/transcriptions" and req.headers["authorization"] == "Bearer key-openai"
    assert fields(req) == {"model": "gpt-transcribe", "response_format": "json", "languages[]": "en"}


def test_groq_takes_one_language(net):
    hear("groq", "whisper-large-v3-turbo", "fr")
    assert net.requests[0].url.host == "api.groq.com"
    assert fields(net.requests[0]) == {"model": "whisper-large-v3-turbo", "response_format": "json", "temperature": "0", "language": "fr"}


@pytest.mark.parametrize("lang, sent", [("en", "en"), ("", "multi")])
def test_deepgram_gets_the_sound_itself(net, lang, sent):
    net.answer = lambda req: httpx.Response(200, json={"results": {"channels": [{"alternatives": [{"transcript": "hi"}]}]}})
    assert hear("deepgram", "nova-3", lang) == "hi"
    req = net.requests[0]
    assert req.content == b"RIFFwav" and req.headers["authorization"] == "Token key-deepgram" and req.url.params["language"] == sent


def test_elevenlabs_listens(net):
    assert hear("elevenlabs", "scribe_v3") == "hello"
    req = net.requests[0]
    assert req.headers["xi-api-key"] == "key-elevenlabs"
    assert fields(req) == {"model_id": "scribe_v3", "tag_audio_events": "false", "language_code": "en"}


def test_no_key_says_where_to_add_it(net, monkeypatch):
    monkeypatch.setattr(secrets, "get_key", lambda pid: None)
    with pytest.raises(RuntimeError, match="Deepgram needs an API key.*Settings"):
        hear("deepgram", "nova-3")
    assert not net.requests


def test_a_local_service_is_never_sent_a_key(net):
    hear("ollama", "gemma4:e2b")
    assert "authorization" not in net.requests[0].headers and net.requests[0].url.host == "127.0.0.1"


@pytest.mark.parametrize("pid, status, body, words", [
    ("deepgram", 401, {"err_msg": "Invalid credentials."}, "didn't accept the API key.*Invalid credentials"),
    ("elevenlabs", 401, {"detail": {"status": "invalid_api_key", "message": "Invalid API key"}}, "didn't accept the API key.*Invalid API key"),
    ("groq", 429, {"error": {"message": "Rate limit reached"}}, "reached a limit"),
    ("openai", 400, {"error": {"message": "bad audio"}}, "OpenAI: bad audio"),
])
def test_each_services_errors_are_readable(net, pid, status, body, words):
    net.answer = lambda req: httpx.Response(status, json=body)
    with pytest.raises(RuntimeError, match=words):
        hear(pid, "m")


# ── speaking ─────────────────────────────────────────────────────────────────────────────────
def test_deepgram_speaks_24k_pcm_and_gives_each_ai_its_own_voice(net):
    net.answer = lambda req: httpx.Response(200, content=b"\x01\x00\x02\x00")
    assert b"".join(say("deepgram")) == b"\x01\x00\x02\x00"
    say("deepgram", slot=1)
    a, b = net.requests
    assert a.url.params["encoding"] == "linear16" and a.url.params["sample_rate"] == "24000" and a.url.params["container"] == "none"
    assert a.url.params["model"] != b.url.params["model"] and json.loads(a.content) == {"text": "Hi there."}


def test_elevenlabs_uses_the_accounts_voices(net):
    def answer(req):
        return httpx.Response(200, json={"voices": [{"voice_id": "v1", "name": "Ann"}, {"voice_id": "v2", "name": "Bo"}]}) if req.method == "GET" \
            else httpx.Response(200, content=b"\x01\x00")
    net.answer = answer
    say("elevenlabs", slot=1)
    say("elevenlabs", slot=1)
    assert [r.method for r in net.requests] == ["GET", "POST", "POST"]          # the list is asked for once
    assert net.requests[1].url.path == "/v1/text-to-speech/v2/stream" and net.requests[1].url.params["output_format"] == "pcm_24000"


def test_an_elevenlabs_account_without_voices(net):
    net.answer = lambda req: httpx.Response(200, json={"voices": []})
    with pytest.raises(RuntimeError, match="no voices"):
        say("elevenlabs")


def test_groq_speaks_long_lines_in_pieces(net):
    net.answer = lambda req: httpx.Response(200, content=wav())
    text = " ".join(["word"] * 100)
    out = say("groq", text)
    sent = [json.loads(r.content)["input"] for r in net.requests]
    assert len(sent) == 3 and max(map(len, sent)) <= 200 and " ".join(sent) == text
    assert b"".join(out) == struct.pack("<4h", 1, 2, 3, 4) * 3


def test_a_line_is_never_sent_when_the_service_fails(net):
    net.answer = lambda req: httpx.Response(403, json={"error": {"message": "no access"}})
    with pytest.raises(RuntimeError, match="Groq didn't accept"):
        say("groq")


class FakeRealtime:
    """OpenAI's realtime connection, as far as speaking one line needs it."""
    def __init__(self, events):
        self.events, self.asked, self.response, self.realtime = events, None, self, self

    def connect(self, model):
        self.model = model
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def create(self, response):
        self.asked = response

    async def __aiter__(self):
        for e in self.events:
            yield e


class Event:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def test_openai_reads_the_line_over_realtime(net, monkeypatch):
    rt = FakeRealtime([Event(type="response.created"), Event(type="response.output_audio.delta", delta="AQACAA=="),
                       Event(type="response.done", response=Event(status="completed"))])
    monkeypatch.setattr(hosted.openai, "AsyncOpenAI", lambda api_key: rt)
    assert say("openai", voice="marin") == [b"\x01\x00\x02\x00"]
    assert rt.asked["audio"]["output"]["voice"] == "marin" and rt.asked["input"][0]["content"][0]["text"] == "Hi there."


@pytest.mark.parametrize("event, words", [
    (Event(type="error", error=Event(message="nope")), "OpenAI: nope"),
    (Event(type="error", error=Event(message="Incorrect API key provided: x.")), "didn't accept the API key"),
    (Event(type="response.done", response=Event(status="failed")), "couldn't speak that line")])
def test_openai_speech_errors_are_not_silence(net, monkeypatch, event, words):
    monkeypatch.setattr(hosted.openai, "AsyncOpenAI", lambda api_key: FakeRealtime([event]))
    with pytest.raises(RuntimeError, match=words):
        say("openai")


def offline(req):
    raise httpx.ConnectError("[Errno 8] nodename nor servname provided", request=req)


@pytest.mark.parametrize("ask", [lambda: hear("deepgram", "nova-3"), lambda: say("deepgram"), lambda: say("elevenlabs"), lambda: say("groq")])
def test_offline_is_said_plainly(net, ask):
    net.answer = offline
    with pytest.raises(RuntimeError, match="Couldn't reach .*Check your connection"):
        ask()


def test_openai_voice_offline_is_said_plainly(net, monkeypatch):
    class Offline(FakeRealtime):
        async def __aenter__(self):
            raise OSError(8, "nodename nor servname provided")
    monkeypatch.setattr(hosted.openai, "AsyncOpenAI", lambda api_key: Offline([]))
    with pytest.raises(RuntimeError, match="Couldn't reach OpenAI"):
        say("openai")


def test_a_local_service_that_is_off_is_not_blamed_on_the_connection(net):
    net.answer = offline
    with pytest.raises(RuntimeError, match="Couldn't reach Ollama. Is it running"):
        hear("ollama", "gemma4:e2b")


# ── the sound itself ─────────────────────────────────────────────────────────────────────────
def test_wav_is_read_whatever_its_header_claims():
    data = struct.pack("<4h", 1, 2, 3, 4)
    streamed = bytearray(wav())
    streamed[40:44] = b"\xff\xff\xff\xff"
    assert hosted.pcm_of(wav()) == hosted.pcm_of(bytes(streamed)) == data
    assert hosted.pcm_of(wav(samples=(1, 9, 2, 9), channels=2)) == struct.pack("<2h", 1, 2)


def test_other_sample_rates_become_24k():
    out = struct.unpack("<8h", hosted.pcm_of(wav(rate=12000, samples=(0, 100, 200, 300))))
    assert out[:7] == (0, 50, 100, 150, 200, 250, 300)
    assert len(hosted.pcm_of(wav(rate=48000, samples=tuple(range(480))))) == 480


def test_something_that_is_not_a_wav_is_refused():
    with pytest.raises(RuntimeError, match="format"):
        hosted.pcm_of(b"ID3 mp3")


def test_split_breaks_at_spaces():
    assert hosted.split("one two three", 7) == ["one two", "three"] and hosted.split("x" * 9, 4) == ["xxxx", "xxxx", "x"] and hosted.split(" ", 4) == []


# ── choosing an engine ───────────────────────────────────────────────────────────────────────
def test_a_chosen_engine_overrides_a_voice_from_another(monkeypatch):
    monkeypatch.setitem(settings["voice"], "tts", {"engine": "deepgram"})
    assert engine.engine_of("say:Daniel") == ("deepgram", "") and engine.engine_of("deepgram:aura-2-luna-en") == ("deepgram", "aura-2-luna-en")
    assert engine.engine_of("deepgram:aura-2-luna-en", "say") == ("say", "")
    monkeypatch.setitem(settings["voice"], "tts", {"engine": "auto"})
    assert engine.engine_of("openai:marin") == ("openai", "marin") and engine.engine_of("") == ("say", "")
