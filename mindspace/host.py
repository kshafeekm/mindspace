"""Which computer Mindspace is running on, and what things are called there.

Everything that differs between macOS and Windows starts from this module: tools/desktop.py picks the
code that operates apps, and the words below go into prompts, messages and the page.
"""

from __future__ import annotations

import sys

WINDOWS = MAC = False
COMPUTER = SYSTEM = TRASH = KEYSTORE = FILE_MANAGER = EDITOR = MOD = SHELL = ""


def use(platform: str) -> None:
    """Set everything for a platform. Called once below; the tests call it to check the other one's words."""
    global WINDOWS, MAC, COMPUTER, SYSTEM, TRASH, KEYSTORE, FILE_MANAGER, EDITOR, MOD, SHELL
    WINDOWS, MAC = platform == "win32", platform == "darwin"
    if WINDOWS:
        COMPUTER, SYSTEM, TRASH, KEYSTORE = "PC", "Windows", "Recycle Bin", "Windows Credential Manager"
        FILE_MANAGER, EDITOR, MOD, SHELL = "File Explorer", "Notepad", "ctrl", "PowerShell"
    else:
        COMPUTER, SYSTEM, TRASH, KEYSTORE = "Mac", "macOS", "Trash", "macOS Keychain"
        FILE_MANAGER, EDITOR, MOD, SHELL = "Finder", "TextEdit", "cmd", "zsh"


use(sys.platform)
