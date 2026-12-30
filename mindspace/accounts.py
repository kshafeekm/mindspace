"""Websites Edyth is signed in to, and what she may do on each.

You sign in yourself, in her browser window (the AIs never type passwords). Her browser keeps the
login like any browser does, in data/browser-profile on this computer. Here you list those sites and set,
for each kind of action, Allow / Ask me / Never; or make a site Read only.

How the rules are applied (in the browser tools, not just the AI's instructions):
- On a listed site, an action is recognised from the wording of what's clicked ("Send", "Post",
  "Connect", "Delete"…), then that site's rule for it applies. Settings → Safety still wins when it
  says Never for that kind of action everywhere.
- Read only doesn't depend on wording: only links and tabs can be clicked, only search boxes typed
  into, and nothing else (no buttons, no dropdowns, no forms).
- Unlisted sites follow Settings → Safety as before.
- Strict mode: Edyth can only open the listed sites, and web search is off.
"""

from __future__ import annotations

import ipaddress
import json
import re
from urllib.parse import urlsplit

from .config import DATA_DIR, settings

FILE = DATA_DIR / "accounts.json"

# (key, name, what it covers, the risk category from tools.safety it answers to)
ACTIONS = [
    ("read", "Read and search", "pages, profiles, feeds, inboxes, the site's own search", None),
    ("message", "Send messages", "messages, replies, invitations, sharing", "send"),
    ("post", "Post or comment", "posts, comments, uploads, anything public", "publish"),
    ("social", "Connect, follow, like", "connection requests, follows, likes, reactions, reposts", "social"),
    ("forms", "Submit forms", "any other form or confirmation", "submit"),
    ("delete", "Delete", "posts, messages, connections, anything", "delete"),
    ("purchase", "Buy or pay", "checkout, subscriptions, premium", "purchase"),
    ("account", "Account and settings", "settings, passwords, privacy, signing in or out", "account"),
]
RULES = ("allow", "ask", "never")
DEFAULT_PERMS = {"message": "ask", "post": "ask", "social": "ask", "forms": "ask",
                 "delete": "never", "purchase": "never", "account": "never"}
KEY_OF = {cat: key for key, _, _, cat in ACTIONS if cat}
NAME_OF = {key: name for key, name, _, _ in ACTIONS}

# Where to sign in, for sites that don't put it on the home page.
LOGIN_PAGES = {
    "linkedin.com": "https://www.linkedin.com/login", "github.com": "https://github.com/login",
    "x.com": "https://x.com/login", "twitter.com": "https://x.com/login", "reddit.com": "https://www.reddit.com/login/",
    "facebook.com": "https://www.facebook.com/login", "instagram.com": "https://www.instagram.com/accounts/login/",
    "google.com": "https://accounts.google.com/", "youtube.com": "https://accounts.google.com/",
    "medium.com": "https://medium.com/m/signin", "notion.so": "https://www.notion.so/login",
}
# The cookie that means "signed in", for sites where it's known. Elsewhere we can only say cookies are saved.
SESSION_COOKIES = {
    "linkedin.com": "li_at", "github.com": "user_session", "x.com": "auth_token", "twitter.com": "auth_token",
    "reddit.com": "reddit_session", "facebook.com": "c_user", "instagram.com": "sessionid",
    "google.com": "SID", "youtube.com": "SID", "medium.com": "sid", "notion.so": "token_v2",
}

_LOCAL = (".localhost", ".local", ".internal", ".lan", ".home", ".home.arpa", ".intranet", ".corp")
_HOST = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$")


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def normalize(text: str) -> str:
    """'https://www.LinkedIn.com/feed' -> 'linkedin.com'. Raises ValueError for anything that isn't a public site."""
    t = (text or "").strip().lower()
    if not t:
        raise ValueError("Type a website, like linkedin.com.")
    host = urlsplit(t if "://" in t else "https://" + t).hostname or ""
    host = host.rstrip(".").removeprefix("www.")
    if _is_ip(host):
        raise ValueError("Use the site's name, not an IP address.")
    if host == "localhost" or host.endswith(_LOCAL) or not _HOST.match(host):
        raise ValueError(f"{text.strip()!r} isn't a public website's name.")
    return host


def _clean_site(raw: dict) -> dict:
    perms = {k: (raw.get("perms") or {}).get(k, v) for k, v in DEFAULT_PERMS.items()}
    perms = {k: v if v in RULES else DEFAULT_PERMS[k] for k, v in perms.items()}
    return {"domain": normalize(raw["domain"]), "level": "read_only" if raw.get("level") == "read_only" else "custom",
            "perms": perms}


def load() -> dict:
    try:
        raw = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    sites, seen = [], set()
    for s in raw.get("sites", []):
        try:
            c = _clean_site(s)
        except (KeyError, ValueError):
            continue
        if c["domain"] not in seen:
            seen.add(c["domain"])
            sites.append(c)
    return {"mode": "strict" if raw.get("mode") == "strict" else "open", "sites": sites}


def save(data: dict) -> dict:
    """Check and store what the Accounts page sends; returns the cleaned version."""
    clean = {"mode": "strict" if data.get("mode") == "strict" else "open", "sites": []}
    seen = set()
    for s in data.get("sites", []):
        c = _clean_site(s)
        if c["domain"] not in seen:
            seen.add(c["domain"])
            clean["sites"].append(c)
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(clean, indent=2), encoding="utf-8")
    return clean


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").rstrip(".").lower()
    except ValueError:
        return ""


def site_for(url: str, data: dict | None = None) -> dict | None:
    """The listed site a web address belongs to (www.linkedin.com and m.linkedin.com are linkedin.com)."""
    host = _host(url)
    if not host:
        return None
    for s in (data or load())["sites"]:
        d = s["domain"]
        if host == d or host.endswith("." + d):
            return s
    return None


def rule(url: str, category: str | None, data: dict | None = None) -> tuple[str, dict | None]:
    """What may happen for this kind of action on this page: ("allow" | "ask" | "never" | "default", site).
    "default" means the page isn't on a listed site, so Settings → Safety decides as usual."""
    site = site_for(url, data)
    if site is None:
        return "default", None
    if category is None:
        return "allow", site                        # reading
    if settings["safety"]["policy"].get(category) == "block":
        return "never", site                        # switched off everywhere wins
    if site["level"] == "read_only":
        return "never", site
    return site["perms"].get(KEY_OF.get(category, "forms"), "ask"), site


def submit_rule(url: str, data: dict | None = None) -> tuple[str, dict | None]:
    """Pressing Enter in a field that isn't a search box: it may send a message, post or submit a form, and
    we can't tell which, so the strictest of those three rules applies."""
    site = site_for(url, data)
    if site is None:
        return "default", None
    if site["level"] == "read_only":
        return "never", site
    order = {"never": 0, "ask": 1, "allow": 2}
    worst = min((site["perms"][k] for k in ("message", "post", "forms")), key=order.get)
    return worst, site


def read_only_refusal(url: str, kind: str, item: dict | None = None, data: dict | None = None) -> str:
    """Why this can't be done on a Read only site ("" if it can). kind: click / type / select."""
    site = site_for(url, data)
    if site is None or site["level"] != "read_only":
        return ""
    from .tools.safety import classify_label
    item = item or {}
    why = f"{site['domain']} is Read only (Settings → Accounts)"
    if kind == "click":
        if item.get("result") or (item.get("role") in ("link", "tab", "summary") and not classify_label(item.get("name", ""))):
            return ""
        return f"{why}: only links and tabs can be clicked there, not buttons or actions."
    if kind == "type":
        return "" if item.get("search") else f"{why}: only its search box can be typed into."
    return f"{why}: forms and choices there can't be changed."


def strict_refusal(url: str, data: dict | None = None) -> str:
    """In strict mode, why this page can't be opened ("" if it can)."""
    data = data or load()
    if data["mode"] != "strict" or not url.lower().startswith(("http://", "https://")):
        return ""
    if site_for(url, data) is None:
        return (f"{_host(url) or url} isn't one of the sites in Settings → Accounts, and browsing is set to strict, "
                "so only those sites can be opened")
    return ""


def prompt_text(data: dict | None = None) -> str:
    """What Edyth is told about her accounts (the tools enforce the same rules)."""
    data = data or load()
    lines = []
    if data["mode"] == "strict":
        lines.append("Browsing is strict: you can only open the sites below, and web search is off.")
    if not data["sites"]:
        return "\n".join(lines)
    lines.append("Websites you're signed in to (the user signed in for you; you never sign in, sign out or change settings):")
    for s in data["sites"]:
        if s["level"] == "read_only":
            lines.append(f"- {s['domain']}: read only. Read, follow links and use its search; nothing else.")
            continue
        by = {r: [NAME_OF[k].lower() for k, v in s["perms"].items() if v == r] for r in RULES}
        bits = ["read and search freely"]
        if by["allow"]:
            bits.append("go ahead with " + ", ".join(by["allow"]))
        if by["ask"]:
            bits.append("the app asks the user before you " + ", ".join(by["ask"]))
        if by["never"]:
            bits.append("never " + ", ".join(by["never"]) + " (don't try; say it's switched off)")
        lines.append(f"- {s['domain']}: " + "; ".join(bits) + ".")
    return "\n".join(lines)
