"""The code that operates this computer: one set of modules for macOS, one for Windows, with the same
functions in each, so the tools in apps.py and files.py don't need to know which one they're on.

  ui       reads a window as a list of controls, presses and fills them, switches apps, uses menus
  hands    the mouse and keyboard, and the guard that gives way to you (Esc twice stops everything)
  screen   screenshots
  system   starting apps, opening files and links, the clipboard, finding files, the Trash
"""

from __future__ import annotations

from .. import host

if host.WINDOWS:
    from ..windows import hands, screen, ui
    from ..windows import system as system
else:
    from . import mac_ax as ui
    from . import mac_input as hands
    from . import mac_screen as screen
    from . import mac_system as system

__all__ = ["hands", "screen", "system", "ui"]
