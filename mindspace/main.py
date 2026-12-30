"""Mindspace's server: the workspace page, its live WebSocket, and the settings API.

    uv run python -m mindspace          (or ./start.sh)

Listens on 127.0.0.1 only. Every request must name this computer as its Host (stops DNS rebinding), and
writes and the WebSocket must come from the workspace page itself (stops other websites driving it
through your browser).
"""

from __future__ import annotations

import asyncio
import json
import mimetypes
import re
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import accounts, demo, host, llm, secrets, services
from .agents.runtime import mind
from .agents.team import COLORS, SUGGESTED, Profile, Team, slug
from .config import HOST, PORT, SHOTS_DIR, WEB_DIR, settings
from .events import bus
from .system import monitor
from .tools import registry
from .tools.safety import approvals
from .voice import engine as voice

if demo.ACTIVE:
    mind = demo.make_mind()
# Windows takes these from the registry, where an editor may have made .js "text/plain": the page wouldn't run.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")


@asynccontextmanager
async def lifespan(app: FastAPI):
    mind.start()
    yield
    monitor.stop()
    from .tools.browser import browser
    await browser.close()
    await asyncio.to_thread(voice.gust.stop)


app = FastAPI(title="Mindspace", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
_ORIGINS = {f"http://{h}" for h in _HOSTS}


@app.middleware("http")
async def local_only(request: Request, call_next):
    if request.headers.get("host") not in _HOSTS:
        return JSONResponse({"detail": "Forbidden host"}, status_code=403)
    if request.url.path.startswith("/api/") and request.method not in ("GET", "HEAD"):
        origin = request.headers.get("origin")
        if origin and origin not in _ORIGINS:
            return JSONResponse({"detail": "Forbidden origin"}, status_code=403)
        if not request.headers.get("content-type", "").startswith("application/json"):
            return JSONResponse({"detail": "JSON required"}, status_code=415)
        if demo.ACTIVE and request.url.path.startswith(demo.REFUSED):
            return JSONResponse({"detail": "That's switched off in the demo. Start Mindspace without --demo to use it."}, status_code=403)
    response = await call_next(request)
    if request.url.path.endswith((".js", ".css", ".html", "/")):
        response.headers["Cache-Control"] = "no-cache"
    return response


# ── the workspace's live connection ───────────────────────────────────────────────────────────
@app.websocket("/ws")
async def ws(sock: WebSocket):
    if sock.headers.get("host") not in _HOSTS or sock.headers.get("origin") not in _ORIGINS:
        await sock.close(code=4403)
        return
    await sock.accept()
    q = bus.subscribe()
    await sock.send_json({"type": "hello", **mind.snapshot(), "recent": list(bus.recent)[-250:],
                          "setup_done": settings["setup_done"] or demo.ACTIVE, "hear_team": settings["voice"]["hear_team"],
                          "address_as": settings["address_as"], "demo": demo.ACTIVE,
                          "home": "" if host.WINDOWS else str(Path.home())})

    async def pump():
        while True:
            await sock.send_json(await q.get())

    sender = asyncio.create_task(pump())
    try:
        while True:
            msg = await sock.receive_json()
            kind = msg.get("type")
            if kind == "say":
                await mind.hear(str(msg.get("text", ""))[:4000], spoken=bool(msg.get("spoken")))
            elif kind == "approve":
                approvals.resolve(int(msg.get("id", 0)), bool(msg.get("ok")))
            elif kind == "stop":
                await mind.stop_all("You pressed Stop.")
            elif kind == "barge":
                mind.barge()
    except (WebSocketDisconnect, RuntimeError, ValueError):
        pass
    finally:
        sender.cancel()
        bus.unsubscribe(q)


# ── settings, models and keys ─────────────────────────────────────────────────────────────────
def _public_settings() -> dict:
    s = json.loads(json.dumps(settings.data))
    for pid, conf in s["providers"].items():
        conf["has_key"] = conf["kind"] == "ollama" or secrets.has_key(pid)
        conf |= services.info(pid, conf)
    return s


@app.get("/api/system")
async def system():
    """Live readings for the HUD: CPU, GPU, memory, heat, network, loaded models, voice."""
    return {**await monitor.snapshot(), "voice": voice.gust.state}


@app.get("/api/settings")
async def get_settings():
    return _public_settings()


_EDITABLE = {"setup_done", "address_as", "providers", "default_model", "voice", "safety"}


@app.patch("/api/settings")
async def patch_settings(patch: dict):
    bad = set(patch) - _EDITABLE
    if bad:
        raise HTTPException(400, f"Can't change {', '.join(sorted(bad))}.")
    if "address_as" in patch:
        patch["address_as"] = " ".join(str(patch["address_as"]).split())[:40]
    for pid, conf in (patch.get("providers") or {}).items():       # keep what's a setting, not what the page was told about it
        patch["providers"][pid] = {k: v for k, v in conf.items() if k in ("kind", "label", "base_url", "num_ctx")}
    settings.update(patch)
    for pid in settings["providers"]:
        llm.forget(pid)
    return _public_settings()


class KeyBody(BaseModel):
    provider: str
    key: str = ""


@app.post("/api/keys")
async def set_key(body: KeyBody):
    if body.provider not in settings["providers"]:
        raise HTTPException(404, "Unknown provider.")
    if body.key.strip():
        secrets.set_key(body.provider, body.key.strip())
    else:
        secrets.delete_key(body.provider)
    llm.forget(body.provider)
    return {"has_key": secrets.has_key(body.provider)}


@app.get("/api/models")
async def list_models(provider: str):
    try:
        return {"models": await llm.get(provider).models()}
    except llm.ProviderError as e:      # already says what's wrong
        raise HTTPException(502, str(e)) from e
    except Exception as e:  # noqa: BLE001 — shown next to the provider
        raise HTTPException(502, f"Couldn't list models: {e}") from e


class ModelTest(BaseModel):
    provider: str
    model: str


@app.post("/api/models/test")
async def test_model(body: ModelTest):
    """One tiny tool call, timed: does this model work for Mindspace, and how fast is it?"""
    spec = llm.ToolSpec("delegate", "Hand a task to a teammate.", {"type": "object", "properties": {
        "agent": {"type": "string"}, "task": {"type": "string"}}, "required": ["agent", "task"]})
    msgs = [llm.Message("system", f"You lead a team. Jarvys operates the {host.COMPUTER}."),
            llm.Message("user", f"Ask Jarvys to open {host.EDITOR}.")]
    try:
        r = await llm.get(body.provider).chat(body.model, msgs, [spec], think="off", max_tokens=200)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    return {"ok": True, "ms": r.ms, "first_ms": r.first_token_ms, "tool_calls": len(r.tool_calls),
            "uses_tools": any(tc.name == "delegate" for tc in r.tool_calls), "text": r.content[:200]}


# ── the team ──────────────────────────────────────────────────────────────────────────────────
@app.get("/api/team")
async def get_team():
    return {"team": mind.team.public(), "suggested": [p.public() for p in SUGGESTED], "skills": registry.SKILLS,
            "colors": COLORS}


@app.put("/api/team")
async def put_team(members: list[dict]):
    known = set(Profile.__dataclass_fields__)
    profiles, ids = [], set()
    for i, m in enumerate(members):
        p = Profile(**{k: v for k, v in m.items() if k in known})
        p.id = p.id or slug(p.name)
        if p.id in ids:
            raise HTTPException(400, f"Two AIs are called {p.name}.")
        ids.add(p.id)
        p.skills = [s for s in p.skills if s in registry.SKILLS]
        p.color = p.color or COLORS[i % len(COLORS)]
        profiles.append(p)
    if sum(p.role == "lead" for p in profiles) != 1:
        raise HTTPException(400, "The team needs exactly one lead.")
    Team(profiles).save()
    mind.reload_team()
    return {"team": mind.team.public()}


class DraftBody(BaseModel):
    name: str
    role: str = "specialist"
    answer: str
    model: dict | None = None   # the model picked in setup, before it's saved


@app.post("/api/team/draft")
async def draft_profile(body: DraftBody):
    """Turn your answer to "What should <name> do for you?" into a profile you can edit."""
    skills = "\n".join(f"- {k}: {v}" for k, v in registry.SKILLS.items())
    prompt = (f'An AI assistant called {body.name} is being set up on the user\'s {host.COMPUTER} ({body.role}). '
              f'The user said what it should do:\n"""{body.answer}"""\n\nAvailable skills:\n{skills}\n\n'
              'Reply with JSON only: {"purpose": "one or two sentences in the second person about what it does for the user", '
              '"personality": "one short sentence", "skills": ["only skill names from the list that the purpose needs"]}')
    try:
        provider, model, _ = llm.resolve(body.model if body.model and body.model.get("model") else None)
        r = await provider.chat(model, [llm.Message("user", prompt)], think="off", max_tokens=400)
        m = re.search(r"\{.*\}", r.content, re.S)
        data = json.loads(m.group(0)) if m else {}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Couldn't draft it: {e}") from e
    return {"purpose": str(data.get("purpose") or body.answer)[:600],
            "personality": str(data.get("personality") or "")[:200],
            "skills": [s for s in data.get("skills", []) if s in registry.SKILLS] if body.role != "lead" else []}


# ── permissions (only macOS has them) ─────────────────────────────────────────────────────────────────────────
_PANES = {"accessibility": "Privacy_Accessibility", "screen": "Privacy_ScreenCapture", "input": "Privacy_ListenEvent",
          "automation": "Privacy_Automation", "calendars": "Privacy_Calendars", "reminders": "Privacy_Reminders"}


def _responsible_app() -> str:
    """The app macOS asks about: the outermost app that started Mindspace (Terminal, iTerm, …)."""
    import psutil
    app = ""
    for p in psutil.Process().parents():
        try:
            path = p.exe()
        except psutil.Error:
            continue
        if ".app/" in path:
            app = path.split(".app/")[0].rsplit("/", 1)[-1]
    return app or "the app you started Mindspace from (e.g. Terminal)"


@app.get("/api/permissions")
async def permissions():
    if host.WINDOWS:
        return {"needed": False, "accessibility": True, "screen": True, "input": True, "post": True, "guard": mind.guard is not None,
                "app": "", "python": sys.executable}
    import Quartz
    from .tools import mac_ax
    if mind.guard is None:
        mind.start()   # Input Monitoring may have been switched on since: try the kill switch again
    return {"needed": True, "accessibility": mac_ax.trusted(), "screen": bool(Quartz.CGPreflightScreenCaptureAccess()),
            "input": bool(Quartz.CGPreflightListenEventAccess()), "post": bool(Quartz.CGPreflightPostEventAccess()),
            "guard": mind.guard is not None, "app": _responsible_app(), "python": sys.executable}


class PermBody(BaseModel):
    kind: str


# ── Accounts: the websites Edyth is signed in to, and what she may do there ─────────────────────
class AccountsBody(BaseModel):
    mode: str = "open"
    sites: list[dict] = []


class SiteBody(BaseModel):
    domain: str


def _domain(text: str) -> str:
    try:
        return accounts.normalize(text)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.get("/api/accounts")
async def accounts_get():
    from .tools import browser as web
    data = accounts.load()
    try:
        status = await web.login_status([s["domain"] for s in data["sites"]])
    except Exception:  # noqa: BLE001 — the profile is busy or missing: show the list anyway
        status = {"sites": {}, "others": []}
    return {**data, "status": status["sites"], "others": status["others"],
            "actions": [[k, name, what] for k, name, what, _ in accounts.ACTIONS]}


@app.put("/api/accounts")
async def accounts_put(body: AccountsBody):
    try:
        return accounts.save(body.model_dump())
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/accounts/signin")
async def accounts_signin(body: SiteBody):
    """List the site (if it isn't yet) and open its sign-in page in Edyth's browser, for you to sign in."""
    from .tools import browser as web
    d = _domain(body.domain)
    data = accounts.load()
    if accounts.site_for(f"https://{d}/", data) is None:
        data["sites"].append({"domain": d})
        accounts.save(data)
    url = accounts.LOGIN_PAGES.get(d, f"https://{d}/")
    if why := await web.host_reason(url):
        raise HTTPException(400, why)
    await web.show_for_user(url)
    return {"domain": d, "url": url}


@app.post("/api/accounts/signout")
async def accounts_signout(body: SiteBody):
    from .tools import browser as web
    d = _domain(body.domain)
    await web.sign_out(d)
    return {"domain": d}


@app.post("/api/accounts/remove")
async def accounts_remove(body: SiteBody):
    """Sign out and take the site off the list (a login left behind would otherwise go unlisted)."""
    from .tools import browser as web
    d = _domain(body.domain)
    await web.sign_out(d)
    data = accounts.load()
    data["sites"] = [s for s in data["sites"] if s["domain"] != d]
    return accounts.save(data)


@app.post("/api/permissions/open")
async def open_permission(body: PermBody):
    if body.kind not in _PANES or host.WINDOWS:
        raise HTTPException(404, "Unknown permission.")
    import Quartz
    from ApplicationServices import AXIsProcessTrustedWithOptions
    if body.kind == "accessibility":
        AXIsProcessTrustedWithOptions({"AXTrustedCheckOptionPrompt": True})
    elif body.kind == "screen":
        Quartz.CGRequestScreenCaptureAccess()
    elif body.kind == "input":
        Quartz.CGRequestListenEventAccess()
    subprocess.run(["open", f"x-apple.systempreferences:com.apple.preference.security?{_PANES[body.kind]}"], check=False)
    return {"ok": True}


# ── voice ─────────────────────────────────────────────────────────────────────────────────────
@app.get("/api/voice/status")
async def voice_status():
    return await voice.status()


@app.post("/api/voice/start")
async def voice_start():
    """Get listening and speaking ready in the background (Gust takes 20-60 s); the page polls the status."""
    asyncio.create_task(_quiet(voice.warm_listening()))
    asyncio.create_task(_quiet(mind.warm()))
    if voice.gust_installed() and voice.gust.state != "ready":
        voice.gust.state = "starting"
        asyncio.create_task(_quiet(voice.gust.ensure()))
    return await voice.status()


async def _quiet(coro) -> None:
    try:
        await coro
    except Exception:  # noqa: BLE001 — the state and error are in voice.status()
        pass


class Audio(BaseModel):
    audio: str


@app.post("/api/voice/transcribe")
async def transcribe(body: Audio):
    try:
        return await voice.transcribe(body.audio)
    except (RuntimeError, ValueError, httpx.HTTPError) as e:
        raise HTTPException(502, f"Transcription failed: {e}") from e


class SpeakBody(BaseModel):
    text: str
    agent: str = ""
    voice: str = ""
    engine: str = ""       # try this engine, whatever the setting says


@app.post("/api/voice/speak")
async def speak(body: SpeakBody):
    text = body.text.strip()[:1500]
    if not text:
        raise HTTPException(400, "Nothing to say.")
    who = mind.team.find(body.agent) if body.agent else mind.team.lead
    slot = mind.team.members.index(who) if who in mind.team.members else 0
    v = body.voice or (who.voice if who else "")
    gen = voice.speak(text, v, slot, body.engine)
    try:
        first = await anext(gen)   # fail now (as JSON) rather than halfway through the stream
    except StopAsyncIteration:
        first = b""
    except (RuntimeError, httpx.HTTPError) as e:
        if voice.engine_of(v, body.engine)[0] != "gust":
            raise HTTPException(502, str(e)) from e
        gen = voice.speak(text, "", slot, "say")   # Gust failed: the computer's own voice this time
        first = await anext(gen)

    async def body_():
        yield first
        async for chunk in gen:
            yield chunk
    return StreamingResponse(body_(), media_type="audio/pcm", headers={"X-Sample-Rate": "24000", "Cache-Control": "no-store"})


@app.get("/api/voice/voices")
async def hosted_voices(engine: str):
    """The voices a hosted service offers this account."""
    try:
        return {"voices": await voice.hosted.voices(engine)}
    except (RuntimeError, httpx.HTTPError) as e:
        raise HTTPException(502, str(e)) from e


class ListenTest(BaseModel):
    provider: str
    model: str


@app.post("/api/voice/check-listening")
async def check_listening(body: ListenTest):
    try:
        return {"ok": True, **await voice.check_listening(body.provider, body.model)}
    except (RuntimeError, ValueError, httpx.HTTPError) as e:
        return {"ok": False, "error": str(e)}


class DesignBody(BaseModel):
    agent: str
    instruction: str
    text: str
    seeds: list[int] = [1, 2, 3]


@app.post("/api/voice/design")
async def design(body: DesignBody):
    if not voice.gust_installed():
        raise HTTPException(400, "Designing voices needs Gust (see the README).")
    try:
        return {"candidates": await voice.design(slug(body.agent), body.instruction[:1500], body.text[:600], body.seeds[:4])}
    except (RuntimeError, httpx.HTTPError) as e:
        raise HTTPException(502, str(e)) from e


class AdoptBody(BaseModel):
    agent: str
    candidate: str


@app.post("/api/voice/adopt")
async def adopt(body: AdoptBody):
    try:
        v = await voice.adopt(slug(body.agent), body.candidate)
    except (OSError, RuntimeError, httpx.HTTPError, ValueError) as e:
        raise HTTPException(502, str(e)) from e
    team = mind.team
    who = team.find(body.agent)
    if who:
        who.voice = v
        team.save()
        mind.reload_team()
    return {"voice": v}


@app.get("/api/voice/say-voices")
async def say_voices():
    return {"voices": await asyncio.to_thread(voice.say_voices)}


# ── files ─────────────────────────────────────────────────────────────────────────────────────
@app.get("/")
async def index():
    page = (WEB_DIR / "index.html").read_text(encoding="utf-8")      # which computer this is, so the page says "this PC" on Windows
    page = page.replace("this Mac", f"this {host.COMPUTER}")
    return HTMLResponse(page.replace("<html ", f'<html data-os="{"windows" if host.WINDOWS else "mac"}" ', 1), headers={"Cache-Control": "no-store"})


app.mount("/shots", StaticFiles(directory=SHOTS_DIR), name="shots")
app.mount("/voices", StaticFiles(directory=voice.VOICES_DIR), name="voices")
app.mount("/", StaticFiles(directory=WEB_DIR), name="web")


def main() -> None:
    import uvicorn
    if host.WINDOWS:          # so the AIs can tell this console window from your own (see safety.is_mindspace_window)
        import ctypes
        ctypes.windll.kernel32.SetConsoleTitleW("Mindspace")
    print(f"Mindspace: http://{HOST}:{PORT}", flush=True)
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning", ws_max_size=8 * 1024 * 1024)


if __name__ == "__main__":
    main()
