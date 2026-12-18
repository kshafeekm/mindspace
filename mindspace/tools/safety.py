"""The brakes. Enforced in code, because the model may not refuse anything (an abliterated model
won't) and because a web page or email can carry instructions aimed at the AI.

Three outcomes for any action:
  allow   looking around and ordinary actions; logged.
  ask     risky actions (send, delete, buy, post, submit, shell, scripts, settings...) wait for your
          OK, by click or by voice. Settings can switch a kind to "auto" (a short countdown you can
          stop) or "block".
  block   never: typing into password fields, and shell commands that can wreck the Mac.
"""

from __future__ import annotations

import asyncio
import itertools
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..config import DATA_DIR, PORT, ROOT, settings
from ..events import bus


class Blocked(Exception):
    """The action is never allowed."""


class Denied(Exception):
    """You said no (or didn't answer in time)."""


# ── recognising risky actions ─────────────────────────────────────────────────────────────
_LABELS = [
    ("purchase", r"\b(buy|purchase|pay|checkout|check out|place (your )?order|order now|subscribe|donate|add payment|confirm (payment|purchase|order)|book now|reserve)\b"),
    ("delete", r"\b(delete|remove|erase|trash|discard|empty (the )?trash|wipe|uninstall|unsubscribe|deactivate|close account)\b"),
    ("social", r"^\s*(connect|follow|unfollow|like|unlike|endorse|react|repost|retweet)\b|\binvite\b.{0,60}\bto connect\b"),
    ("send", r"\b(send|send now|forward|share|invite|post comment|tweet)\b"),
    ("publish", r"\b(post|publish|upload|go live|make public|deploy|release|submit for review)\b"),
    ("account", r"\b(sign in|log in|login|sign up|register|create account|sign out|log out|change password|reset password|two-factor|2fa|verify|authorize|allow access|grant|accept( all)?|agree)\b"),
    ("submit", r"\b(submit|confirm|transfer|continue to payment)\b"),
]
_LABEL_RES = [(cat, re.compile(rx, re.I)) for cat, rx in _LABELS]


def classify_label(label: str) -> str | None:
    """The kind of risk a button or link label suggests ("Send", "Delete account", "Buy now"...)."""
    label = (label or "").strip()
    if not label or len(label) > 80:
        return None
    for cat, rx in _LABEL_RES:
        if rx.search(label):
            return cat
    return None


# Pressing these keys can send, delete or submit by themselves.
RISKY_KEYS = {
    "cmd+delete": "delete", "cmd+backspace": "delete", "cmd+shift+delete": "delete", "cmd+shift+backspace": "delete",
    "cmd+option+delete": "delete", "cmd+option+backspace": "delete", "shift+delete": "delete",
    "cmd+shift+d": "send", "cmd+enter": "send", "cmd+return": "send", "ctrl+enter": "send", "ctrl+return": "send",
    "cmd+option+shift+q": "settings", "ctrl+cmd+q": "settings",
}
# In these apps a plain Return sends whatever is typed.
MESSAGING_APPS = {"messages", "mail", "slack", "whatsapp", "discord", "telegram", "signal", "microsoft teams",
                  "teams", "microsoft outlook", "outlook", "spark", "messenger", "skype", "zoom", "facetime", "wechat", "line"}
# In these apps a Return runs whatever is typed as a command, which is the shell skill by the back door.
TERMINAL_APPS = {"terminal", "iterm", "iterm2", "warp", "ghostty", "kitty", "alacritty", "wezterm", "hyper", "tabby"}


def return_risk(app_name: str) -> str | None:
    """What pressing Return in this app does, if it's risky: "send" (messaging) or "shell" (terminals)."""
    name = app_name.lower().removesuffix(".app")
    return "send" if name in MESSAGING_APPS else "shell" if name in TERMINAL_APPS else None

_SHELL_BLOCK = [r"\bsudo\b", r"\bsu\s", r"\brm\s+(-\w*\s+)*-\w*[rR]\w*\s+(/|~|\$HOME)\s*$", r"\brm\s+-\w*[rR]\w*f|\brm\s+-\w*f\w*[rR]",
                r"\bdiskutil\s+(erase|zero|partition|reformat|secureErase)", r"\bmkfs", r"\bdd\s+.*\bof=", r":\(\)\s*\{",
                r"\bcsrutil\b", r"\bnvram\b", r"\b(shutdown|reboot|halt)\b", r"\blaunchctl\s+(unload|bootout|remove)",
                r"\bchmod\s+(-\w+\s+)*[0-7]*7[0-7]*\s+/", r"(curl|wget)[^|;]*\|\s*(sudo\s+)?(ba|z|da)?sh\b", r"\bsecurity\s+(delete|dump|find-\w+-password|export)",
                r"\btmutil\s+(delete|disable)", r"\bkillall\b", r"\bpkill\b", r"\bfdesetup\b", r"\bspctl\s+--master-disable",
                r"\bdscl\b", r"\bsysadminctl\b", r"\bpasswd\b", r"\bcrontab\s+-r", r">\s*/dev/disk", r"\bosascript\b"]
_SHELL_BLOCK_RES = [re.compile(rx) for rx in _SHELL_BLOCK]
# Mindspace itself: its folder (settings, permissions, team, the AI browser's saved logins) and its own
# address. An AI that could change these could hand itself more power.
_SELF_SHELL = re.compile("|".join([
    re.escape(str(ROOT)), re.escape(str(ROOT).replace(" ", "\\ ")), re.escape(str(DATA_DIR)),
    r"browser-profile", r"\baccounts\.json\b", r"\bteam\.json\b", r"mindspace/data\b", r"mindspace/mindspace/",
    rf"(127\.0\.0\.1|localhost|\[::1\]|0\.0\.0\.0):{PORT}\b"]), re.I)


def check_shell(cmd: str) -> None:
    for rx in _SHELL_BLOCK_RES:
        if rx.search(cmd):
            raise Blocked(f"That shell command is never allowed here (matched {rx.pattern!r}).")
    if _SELF_SHELL.search(cmd):
        raise Blocked("That command touches Mindspace itself (its settings, permissions or saved logins). The AIs can't.")


# Paths no AI reads or writes: credentials and keys.
_SECRET_PATHS = re.compile(r"(/\.ssh/|/\.gnupg/|/\.aws/|/\.config/gcloud|/\.kube/|/Library/Keychains/|/Library/Cookies/|"
                           r"/\.netrc$|/\.npmrc$|/\.pypirc$|/\.docker/config\.json$|\.pem$|\.p12$|\.key$|id_rsa|id_ed25519|"
                           r"/Library/Application Support/(Google/Chrome|BraveSoftware|Firefox|Microsoft Edge)/|/Library/Safari/|"
                           r"/Library/Messages/|/Library/Mail/|mindspace/data/settings\.json)", re.I)


_SELF_DIRS = {ROOT.resolve(), DATA_DIR.resolve()}


def inside_mindspace(path: str) -> bool:
    try:
        p = Path(path).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return False
    return any(p == d or d in p.parents for d in _SELF_DIRS)


def check_path(path: str) -> None:
    if _SECRET_PATHS.search(path):
        raise Blocked("That file holds credentials or private data, so the AIs can't touch it.")
    if inside_mindspace(path):
        raise Blocked("That's Mindspace's own folder (its settings, permissions and saved logins). The AIs can't read or change it.")


# Browsers, and the title of Mindspace's own page in them: the AIs don't operate Mindspace itself.
BROWSER_APPS = {"google chrome", "safari", "arc", "firefox", "brave browser", "microsoft edge", "chromium", "opera",
                "vivaldi", "orion", "google chrome for testing", "zen browser", "dia", "mindspace", "mindspace browser"}


def is_mindspace_window(app_name: str, title: str) -> bool:
    return (app_name or "").lower().removesuffix(".app") in BROWSER_APPS and (title or "").strip().lower().startswith("mindspace")


def is_mindspace_url(url: str) -> bool:
    from urllib.parse import urlsplit
    try:
        parts = urlsplit(url if "://" in url else "http://" + url)
        return (parts.hostname or "") in ("127.0.0.1", "localhost", "::1", "0.0.0.0") and (parts.port or 80) == PORT
    except ValueError:
        return False


# ── approvals ─────────────────────────────────────────────────────────────────────────────
@dataclass
class Approval:
    id: int
    agent: str
    category: str
    summary: str
    detail: str
    source: str
    future: asyncio.Future = field(repr=False)

    def public(self, status: str = "pending") -> dict:
        return {"id": self.id, "agent": self.agent, "category": self.category, "summary": self.summary,
                "detail": self.detail, "source": self.source, "status": status}


class Approvals:
    def __init__(self) -> None:
        self.pending: dict[int, Approval] = {}
        self._ids = itertools.count(1)

    async def request(self, agent: str, category: str, summary: str, detail: str = "", source: str = "") -> None:
        """Return if the action may go ahead; raise Denied or Blocked if not."""
        conf = settings["safety"]
        policy = conf["policy"].get(category, "ask")
        if policy == "block":
            bus.publish("approval", id=0, agent=agent, category=category, summary=summary, detail=detail,
                        source=source, status="blocked")
            raise Blocked(f"{category} actions are switched off in Settings → Safety.")
        if policy == "auto":
            await self._countdown(agent, category, summary, float(conf.get("countdown_seconds", 3)))
            return
        loop = asyncio.get_running_loop()
        a = Approval(next(self._ids), agent, category, summary, detail, source, loop.create_future())
        self.pending[a.id] = a
        bus.publish("approval", **a.public())
        try:
            ok = await asyncio.wait_for(asyncio.shield(a.future), timeout=float(conf.get("approval_timeout", 300)))
        except TimeoutError:
            ok = None
        finally:
            self.pending.pop(a.id, None)
        bus.publish("approval", **a.public("approved" if ok else "expired" if ok is None else "denied"))
        if not ok:
            raise Denied("The user didn't approve this." if ok is False else "No answer, so it didn't happen.")

    async def _countdown(self, agent: str, category: str, summary: str, seconds: float) -> None:
        """Approved in advance by your settings, but you still get a few seconds to stop it."""
        bus.publish("countdown", agent=agent, category=category, summary=summary, seconds=seconds)
        await asyncio.sleep(seconds)   # Stop / Esc twice cancels the task while it waits here

    def resolve(self, approval_id: int, approve: bool) -> bool:
        a = self.pending.get(approval_id)
        if a is None or a.future.done():
            return False
        a.future.set_result(approve)
        return True

    def resolve_latest(self, approve: bool) -> bool:
        if not self.pending:
            return False
        return self.resolve(max(self.pending), approve)

    def deny_all(self) -> None:
        for a in list(self.pending.values()):
            if not a.future.done():
                a.future.set_result(False)


approvals = Approvals()
