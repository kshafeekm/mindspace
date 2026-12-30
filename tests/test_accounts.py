"""Settings → Accounts: the websites Edyth is signed in to, and what she may do on each."""

import pytest

from mindspace import accounts
from mindspace.config import settings


@pytest.fixture(autouse=True)
def fresh():
    accounts.FILE.unlink(missing_ok=True)
    yield
    accounts.FILE.unlink(missing_ok=True)


def _with(*sites, mode="open"):
    return accounts.save({"mode": mode, "sites": list(sites)})


def test_only_public_site_names_are_accepted():
    assert accounts.normalize("https://www.LinkedIn.com/feed/") == "linkedin.com"
    assert accounts.normalize("github.com") == "github.com"
    for bad in ["", "localhost", "192.168.1.1", "printer.local", "router", "http://[::1]/", "not a site"]:
        with pytest.raises(ValueError):
            accounts.normalize(bad)


def test_a_site_covers_its_subdomains_and_nothing_else():
    data = _with({"domain": "linkedin.com"})
    assert accounts.site_for("https://www.linkedin.com/in/someone", data)["domain"] == "linkedin.com"
    assert accounts.site_for("https://m.linkedin.com/", data)
    for other in ["https://evil-linkedin.com/", "https://linkedin.com.evil.example/", "https://example.com/"]:
        assert accounts.site_for(other, data) is None


def test_each_kind_of_action_gets_the_sites_rule():
    data = _with({"domain": "linkedin.com", "perms": {"social": "allow"}})
    u = "https://www.linkedin.com/feed/"
    assert accounts.rule(u, None, data)[0] == "allow"            # reading
    assert accounts.rule(u, "send", data)[0] == "ask"            # messages: ask by default
    assert accounts.rule(u, "social", data)[0] == "allow"
    assert accounts.rule(u, "delete", data)[0] == "never"
    assert accounts.rule(u, "purchase", data)[0] == "never"
    assert accounts.rule(u, "account", data)[0] == "never"
    assert accounts.rule("https://example.com/", "send", data)[0] == "default"   # unlisted: Settings → Safety


def test_safety_page_never_wins_over_a_sites_allow(monkeypatch):
    data = _with({"domain": "linkedin.com", "perms": {"message": "allow"}})
    monkeypatch.setitem(settings["safety"]["policy"], "send", "block")
    assert accounts.rule("https://www.linkedin.com/messaging/", "send", data)[0] == "never"


def test_enter_in_a_field_takes_the_strictest_of_message_post_and_forms():
    data = _with({"domain": "x.com", "perms": {"message": "allow", "post": "never", "forms": "allow"}})
    assert accounts.submit_rule("https://x.com/home", data)[0] == "never"


def test_read_only_allows_links_tabs_and_search_only():
    data = _with({"domain": "linkedin.com", "level": "read_only"})
    u = "https://www.linkedin.com/feed/"
    assert accounts.read_only_refusal(u, "click", {"role": "link", "name": "Jobs"}, data) == ""
    assert accounts.read_only_refusal(u, "click", {"role": "tab", "name": "Posts"}, data) == ""
    assert "only links and tabs" in accounts.read_only_refusal(u, "click", {"role": "button", "name": "See more"}, data)
    assert accounts.read_only_refusal(u, "click", {"role": "link", "name": "Like"}, data)        # an action dressed as a link
    assert accounts.read_only_refusal(u, "type", {"search": True}, data) == ""
    assert "search box" in accounts.read_only_refusal(u, "type", {"search": False}, data)
    assert accounts.read_only_refusal(u, "select", None, data)
    assert accounts.rule(u, "social", data)[0] == "never"
    assert accounts.read_only_refusal("https://example.com/", "click", {"role": "button", "name": "Go"}, data) == ""


def test_strict_mode_keeps_to_the_listed_sites():
    data = _with({"domain": "linkedin.com"}, mode="strict")
    assert accounts.strict_refusal("https://www.linkedin.com/feed/", data) == ""
    assert "strict" in accounts.strict_refusal("https://en.wikipedia.org/wiki/Kochi", data)
    assert accounts.strict_refusal("about:blank", data) == ""
    assert accounts.strict_refusal("https://en.wikipedia.org/", _with({"domain": "linkedin.com"})) == ""   # open web


def test_what_edyth_is_told():
    data = _with({"domain": "linkedin.com", "perms": {"social": "allow"}}, {"domain": "github.com", "level": "read_only"},
                 mode="strict")
    text = accounts.prompt_text(data)
    assert "Browsing is strict" in text
    assert "linkedin.com: read and search freely; go ahead with connect, follow, like" in text
    assert "the app asks the user before you send messages, post or comment, submit forms" in text
    assert "never delete, buy or pay, account and settings" in text
    assert "github.com: read only" in text
    assert accounts.prompt_text({"mode": "open", "sites": []}) == ""


def test_saving_cleans_up():
    out = _with({"domain": "WWW.LinkedIn.com", "perms": {"message": "whenever", "post": "allow"}}, {"domain": "linkedin.com"})
    assert out["sites"] == [{"domain": "linkedin.com", "level": "custom",
                             "perms": {**accounts.DEFAULT_PERMS, "post": "allow"}}]
    assert accounts.load() == out
    with pytest.raises(ValueError):
        _with({"domain": "localhost"})


def test_the_api_refuses_local_addresses():
    from fastapi.testclient import TestClient
    from mindspace.main import app
    c = TestClient(app, base_url="http://127.0.0.1:8790")
    hdr = {"Origin": "http://127.0.0.1:8790"}
    assert c.put("/api/accounts", json={"mode": "open", "sites": [{"domain": "192.168.1.1"}]}, headers=hdr).status_code == 400
    r = c.put("/api/accounts", json={"mode": "strict", "sites": [{"domain": "https://www.github.com/x"}]}, headers=hdr)
    assert r.status_code == 200 and r.json()["sites"][0]["domain"] == "github.com" and r.json()["mode"] == "strict"
    assert c.post("/api/accounts/signin", json={"domain": "localhost"}, headers=hdr).status_code == 400


# ── the AIs can't change what they're allowed to do ───────────────────────────────────────────

def test_mindspace_itself_is_off_limits_to_the_ais():
    from mindspace.config import DATA_DIR, ROOT
    from mindspace.tools.safety import Blocked, check_path, check_shell, is_mindspace_url, is_mindspace_window
    for p in [DATA_DIR / "accounts.json", DATA_DIR / "browser-profile" / "Default" / "Cookies", ROOT / "mindspace" / "tools" / "safety.py"]:
        with pytest.raises(Blocked):
            check_path(str(p))
    check_path("~/Documents/notes.txt")
    for cmd in [f"cat '{DATA_DIR}/accounts.json'", "cat ~/My\\ Projects/mindspace/data/team.json",
                "curl -X PUT http://127.0.0.1:8790/api/accounts -d '{}'", "sqlite3 browser-profile/Default/Cookies .dump"]:
        with pytest.raises(Blocked):
            check_shell(cmd)
    check_shell("ls ~/Documents")
    assert is_mindspace_url("http://127.0.0.1:8790/") and is_mindspace_url("localhost:8790/#settings")
    assert not is_mindspace_url("http://127.0.0.1:3000/") and not is_mindspace_url("https://example.com/")
    assert is_mindspace_window("Google Chrome", "Mindspace") and is_mindspace_window("Safari", "Mindspace — Settings")
    assert not is_mindspace_window("TextEdit", "Mindspace notes") and not is_mindspace_window("Google Chrome", "Inbox")


def test_mindspace_browser_falls_back_quietly_and_loads_its_look():
    from mindspace.tools import browser_app
    assert browser_app.ensure("/nowhere/Missing.app/Contents/MacOS/Missing") is None     # plain browser then
    args = [a.replace("\\", "/") for a in browser_app.launch_args()]     # Windows writes paths with backslashes
    assert any(a.startswith("--load-extension=") and "macos/browser/theme" in a and "macos/browser/start" in a for a in args)
    assert browser_app.ICON.exists()
