"""The Win32 calls Mindspace needs, through ctypes: no compiled add-ons to install.

Everything here is a thin wrapper that returns plain Python values. The module can be imported on any
system (the tests do); the calls only work on Windows.
"""

from __future__ import annotations

import ctypes
import struct
import sys
import time
from ctypes import POINTER, Structure, Union, byref, c_int32, c_size_t, c_uint16, c_uint32, c_void_p, c_wchar_p, sizeof

HWND = c_void_p
BOOL = c_int32


class RECT(Structure):
    _fields_ = [("left", c_int32), ("top", c_int32), ("right", c_int32), ("bottom", c_int32)]


class POINT(Structure):
    _fields_ = [("x", c_int32), ("y", c_int32)]


class LASTINPUTINFO(Structure):
    _fields_ = [("cbSize", c_uint32), ("dwTime", c_uint32)]


class MOUSEINPUT(Structure):
    _fields_ = [("dx", c_int32), ("dy", c_int32), ("mouseData", c_uint32), ("dwFlags", c_uint32), ("time", c_uint32), ("dwExtraInfo", c_size_t)]


class KEYBDINPUT(Structure):
    _fields_ = [("wVk", c_uint16), ("wScan", c_uint16), ("dwFlags", c_uint32), ("time", c_uint32), ("dwExtraInfo", c_size_t)]


class _INPUTUNION(Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", c_uint32), ("u", _INPUTUNION)]


class SHFILEOPSTRUCTW(Structure):
    _fields_ = [("hwnd", HWND), ("wFunc", c_uint32), ("pFrom", c_void_p), ("pTo", c_void_p), ("fFlags", c_uint16),
                ("fAnyOperationsAborted", BOOL), ("hNameMappings", c_void_p), ("lpszProgressTitle", c_wchar_p)]


INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOVE, LEFT_DOWN, LEFT_UP, RIGHT_DOWN, RIGHT_UP, WHEEL, HWHEEL = 0x1, 0x2, 0x4, 0x8, 0x10, 0x800, 0x1000
KEY_EXTENDED, KEY_UP, KEY_UNICODE = 0x1, 0x2, 0x4
SW_RESTORE = 9
WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = 0x80, 0x40000

if sys.platform == "win32":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    dwmapi = ctypes.WinDLL("dwmapi")
    version = ctypes.WinDLL("version", use_last_error=True)
    _ENUM = ctypes.WINFUNCTYPE(BOOL, HWND, c_size_t)

    def _sig(fn, res, *args) -> None:
        fn.restype, fn.argtypes = res, args

    _sig(user32.GetForegroundWindow, HWND)
    _sig(user32.SetForegroundWindow, BOOL, HWND)
    _sig(user32.EnumWindows, BOOL, _ENUM, c_size_t)
    _sig(user32.EnumChildWindows, BOOL, HWND, _ENUM, c_size_t)
    _sig(user32.FindWindowExW, HWND, HWND, HWND, c_wchar_p, c_wchar_p)
    _sig(user32.GetWindowTextW, c_int32, HWND, c_wchar_p, c_int32)
    _sig(user32.GetClassNameW, c_int32, HWND, c_wchar_p, c_int32)
    _sig(user32.GetWindowThreadProcessId, c_uint32, HWND, POINTER(c_uint32))
    _sig(user32.GetWindowRect, BOOL, HWND, POINTER(RECT))
    _sig(user32.GetWindowLongW, c_int32, HWND, c_int32)
    _sig(user32.GetWindow, HWND, HWND, c_uint32)
    _sig(user32.GetAncestor, HWND, HWND, c_uint32)
    _sig(user32.WindowFromPoint, HWND, POINT)
    _sig(user32.IsWindow, BOOL, HWND)
    _sig(user32.IsWindowVisible, BOOL, HWND)
    _sig(user32.IsIconic, BOOL, HWND)
    _sig(user32.ShowWindow, BOOL, HWND, c_int32)
    _sig(user32.SendInput, c_uint32, c_uint32, POINTER(INPUT), c_int32)
    _sig(user32.GetCursorPos, BOOL, POINTER(POINT))
    _sig(user32.SetCursorPos, BOOL, c_int32, c_int32)
    _sig(user32.GetAsyncKeyState, ctypes.c_int16, c_int32)
    _sig(user32.VkKeyScanW, ctypes.c_int16, ctypes.c_wchar)
    _sig(user32.GetLastInputInfo, BOOL, POINTER(LASTINPUTINFO))
    _sig(user32.OpenClipboard, BOOL, HWND)
    _sig(user32.CloseClipboard, BOOL)
    _sig(user32.EmptyClipboard, BOOL)
    _sig(user32.GetClipboardData, c_void_p, c_uint32)
    _sig(user32.SetClipboardData, c_void_p, c_uint32, c_void_p)
    _sig(kernel32.GlobalAlloc, c_void_p, c_uint32, c_size_t)
    _sig(kernel32.GlobalFree, c_void_p, c_void_p)
    _sig(kernel32.GlobalLock, c_void_p, c_void_p)
    _sig(kernel32.GlobalUnlock, BOOL, c_void_p)
    _sig(kernel32.GlobalSize, c_size_t, c_void_p)
    _sig(shell32.SHFileOperationW, c_int32, POINTER(SHFILEOPSTRUCTW))
    _sig(dwmapi.DwmGetWindowAttribute, c_int32, HWND, c_uint32, c_void_p, c_uint32)
    _sig(version.GetFileVersionInfoSizeW, c_uint32, c_wchar_p, c_void_p)
    _sig(version.GetFileVersionInfoW, BOOL, c_wchar_p, c_uint32, c_uint32, c_void_p)
    _sig(version.VerQueryValueW, BOOL, c_void_p, c_wchar_p, POINTER(c_void_p), POINTER(c_uint32))

    # Real pixels on every screen, however each one is scaled. Without this, clicks land beside their target
    # on any display that isn't at 100 %. Must happen before the first call that involves a position.
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [c_void_p]
        user32.SetProcessDpiAwarenessContext(c_void_p(-4))      # per monitor, version 2
    except AttributeError:                                       # before Windows 10 1703
        user32.SetProcessDPIAware()


# ── windows ──────────────────────────────────────────────────────────────────────────────
def foreground() -> int:
    return user32.GetForegroundWindow() or 0


def top_windows() -> list[int]:
    """Every top-level window, front to back."""
    out: list[int] = []

    def add(hwnd, _):
        out.append(hwnd or 0)
        return 1
    user32.EnumWindows(_ENUM(add), 0)
    return out


def child_windows(hwnd: int) -> list[int]:
    out: list[int] = []

    def add(child, _):
        out.append(child or 0)
        return 1
    user32.EnumChildWindows(hwnd, _ENUM(add), 0)
    return out


def direct_child(hwnd: int, class_name: str) -> int:
    return user32.FindWindowExW(hwnd, None, class_name, None) or 0


def root_at(x: float, y: float) -> int:
    """The top-level window at a point on screen."""
    hwnd = user32.WindowFromPoint(POINT(int(x), int(y)))
    return (user32.GetAncestor(hwnd, 2) or hwnd or 0) if hwnd else 0


def title(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def pid_of(hwnd: int) -> int:
    pid = c_uint32()
    user32.GetWindowThreadProcessId(hwnd, byref(pid))
    return pid.value


def exists(hwnd: int) -> bool:
    return bool(hwnd and user32.IsWindow(hwnd))


def shown(hwnd: int) -> bool:
    """Visible for real: Windows keeps suspended Store apps and windows on other desktops "visible" but cloaked."""
    if not user32.IsWindowVisible(hwnd):
        return False
    cloaked = c_uint32()
    return dwmapi.DwmGetWindowAttribute(hwnd, 14, byref(cloaked), 4) != 0 or cloaked.value == 0


def minimized(hwnd: int) -> bool:
    return bool(user32.IsIconic(hwnd))


def owner(hwnd: int) -> int:
    return user32.GetWindow(hwnd, 4) or 0


def ex_style(hwnd: int) -> int:
    return user32.GetWindowLongW(hwnd, -20)


def bounds(hwnd: int) -> tuple[int, int, int, int]:
    """(left, top, right, bottom) of what you see, without the invisible border Windows adds for resizing."""
    r = RECT()
    if dwmapi.DwmGetWindowAttribute(hwnd, 9, byref(r), sizeof(r)) != 0:
        user32.GetWindowRect(hwnd, byref(r))
    return (r.left, r.top, r.right, r.bottom)


def restore(hwnd: int) -> None:
    user32.ShowWindow(hwnd, SW_RESTORE)


def set_foreground(hwnd: int) -> bool:
    return bool(user32.SetForegroundWindow(hwnd))


def description_of(exe: str) -> str:
    """A program's own name for itself ("Google Chrome"), from its file details."""
    size = version.GetFileVersionInfoSizeW(exe, None)
    if not size:
        return ""
    data, at, n = ctypes.create_string_buffer(size), c_void_p(), c_uint32()
    if not version.GetFileVersionInfoW(exe, 0, size, data):
        return ""
    if not version.VerQueryValueW(data, "\\VarFileInfo\\Translation", byref(at), byref(n)) or n.value < 4:
        return ""
    lang, page = struct.unpack("<HH", ctypes.string_at(at, 4))
    if not version.VerQueryValueW(data, f"\\StringFileInfo\\{lang:04x}{page:04x}\\FileDescription", byref(at), byref(n)) or not n.value:
        return ""
    return ctypes.wstring_at(at).strip()


# ── input ────────────────────────────────────────────────────────────────────────────────
def mouse(flags: int, data: int = 0) -> INPUT:
    return INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, 0))


def keyboard(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    return INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(vk, scan, flags, 0, 0))


def send(events: list[INPUT]) -> int:
    """Post events; returns how many Windows accepted (0 when the app in front has more rights than we do)."""
    return user32.SendInput(len(events), (INPUT * len(events))(*events), sizeof(INPUT))


def cursor() -> tuple[int, int]:
    p = POINT()
    user32.GetCursorPos(byref(p))
    return (p.x, p.y)


def set_cursor(x: float, y: float) -> None:
    user32.SetCursorPos(round(x), round(y))


def key_state(vk: int) -> int:
    """Bit 0x8000: down right now. Bit 1: pressed since the last time we asked."""
    return user32.GetAsyncKeyState(vk) & 0xFFFF


def key_for(char: str) -> int:
    """The key that types this character on the current keyboard layout (0 if none does)."""
    code = user32.VkKeyScanW(char)
    return 0 if code == -1 else code & 0xFF


def last_input() -> int:
    """When the last mouse or keyboard event arrived, in Windows' own milliseconds. Ours count too."""
    info = LASTINPUTINFO(sizeof(LASTINPUTINFO), 0)
    user32.GetLastInputInfo(byref(info))
    return info.dwTime


# ── clipboard ────────────────────────────────────────────────────────────────────────────
_UNICODE_TEXT = 13


def _open_clipboard() -> None:
    for _ in range(20):          # another program may be using it this instant
        if user32.OpenClipboard(None):
            return
        time.sleep(0.025)
    raise RuntimeError("Another program is using the clipboard. Try again.")


def read_clipboard() -> str:
    _open_clipboard()
    try:
        handle = user32.GetClipboardData(_UNICODE_TEXT)
        at = kernel32.GlobalLock(handle) if handle else None
        if not at:
            return ""
        try:
            raw = ctypes.string_at(at, kernel32.GlobalSize(handle))
        finally:
            kernel32.GlobalUnlock(handle)
        return raw.decode("utf-16-le", errors="replace").split("\0", 1)[0].replace("\r\n", "\n")
    finally:
        user32.CloseClipboard()


def write_clipboard(text: str) -> None:
    data = (text.replace("\r\n", "\n").replace("\n", "\r\n") + "\0").encode("utf-16-le")
    _open_clipboard()
    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(0x2, len(data))        # movable memory, which the clipboard then owns
        at = kernel32.GlobalLock(handle) if handle else None
        if not at:
            raise MemoryError("No memory for the clipboard.")
        ctypes.memmove(at, data, len(data))
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(_UNICODE_TEXT, handle):
            kernel32.GlobalFree(handle)
            raise RuntimeError("Windows didn't accept the text for the clipboard.")
    finally:
        user32.CloseClipboard()


# ── files ────────────────────────────────────────────────────────────────────────────────
_DELETE = 3
_SILENT, _YES_TO_ALL, _TO_RECYCLE_BIN, _NO_ERROR_WINDOW, _WARN_IF_PERMANENT = 0x4, 0x10, 0x40, 0x400, 0x4000


def recycle(path: str) -> str:
    """Move a file or folder to the Recycle Bin. Returns what went wrong, or "". If it can't go to the bin
    (too big for it, or a drive without one), Windows asks you before deleting it for good."""
    names = ctypes.create_unicode_buffer(path + "\0")       # a list of names, ended by an empty one
    op = SHFILEOPSTRUCTW(wFunc=_DELETE, pFrom=ctypes.cast(names, c_void_p),
                         fFlags=_TO_RECYCLE_BIN | _YES_TO_ALL | _SILENT | _NO_ERROR_WINDOW | _WARN_IF_PERMANENT)
    code = shell32.SHFileOperationW(byref(op))
    if op.fAnyOperationsAborted:
        return "it was cancelled."
    return f"Windows refused (error {code}). The file may be open in an app." if code else ""
