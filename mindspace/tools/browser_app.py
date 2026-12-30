"""Mindspace Browser: the AI's browser as an app of its own.

It's the Chromium build Playwright downloads, made into "Mindspace Browser.app" next to Mindspace.app:
its own name (menu bar, Dock, app switcher, Activity Monitor), its own icon, Mindspace's colours (a
theme) and its own start page. The engine is unchanged, so sites, sign-ins and the browser checks in
browser.py work exactly as before.

It's built on first use and rebuilt when Playwright updates the browser or the icon changes. The copy
is an APFS clone, so it takes no extra disk space. If it can't be built, the plain browser is used.
A few strings compiled into the browser (deep in its menus) still name the original.
"""

from __future__ import annotations

import hashlib
import logging
import plistlib
import shutil
import subprocess
from pathlib import Path

from ..config import ROOT

NAME = "Mindspace Browser"
BUNDLE_ID = "local.mindspace.browser"
APP = ROOT / f"{NAME}.app"
ASSETS = ROOT / "macos" / "browser"
ICON = ROOT / "macos" / "icon.icns"                    # shared with Mindspace.app
EXTENSIONS = [ASSETS / "theme", ASSETS / "start"]      # Mindspace's colours; the start page
BUILD = 1                                               # bump to rebuild everyone's copy after changing how it's made
_LSREGISTER = ("/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/"
               "Support/lsregister")
log = logging.getLogger(__name__)


def _source_app(executable: str) -> Path | None:
    return next((p for p in Path(executable).parents if p.suffix == ".app"), None)


def _stamp(src: Path) -> str:
    info = plistlib.loads((src / "Contents" / "Info.plist").read_bytes())
    icon = hashlib.sha1(ICON.read_bytes()).hexdigest()[:12] if ICON.exists() else "-"
    return f"{src}|{info.get('CFBundleShortVersionString')}|{icon}|{BUILD}"


def ensure(executable: str) -> str | None:
    """The Mindspace Browser's executable, building it first if needed; None to use the plain browser."""
    src = _source_app(executable)
    if src is None or not src.exists():
        return None
    exe = APP / "Contents" / "MacOS" / NAME
    stamp = APP / "Contents" / "Resources" / "mindspace-build.txt"
    try:
        want = _stamp(src)
        if exe.exists() and stamp.exists() and stamp.read_text(encoding="utf-8") == want:
            return str(exe)
        _build(src, want)
        return str(exe)
    except Exception as e:  # noqa: BLE001 — never stop the AI browsing over a cosmetic step
        log.warning("Couldn't build %s, using the plain browser: %s", NAME, e)
        return None


def _build(src: Path, stamp: str) -> None:
    tmp = APP.with_name(f"{NAME}.building.app")
    shutil.rmtree(tmp, ignore_errors=True)
    subprocess.run(["cp", "-cR", str(src), str(tmp)], check=True, capture_output=True)   # an APFS clone
    plist = tmp / "Contents" / "Info.plist"
    info = plistlib.loads(plist.read_bytes())
    old_exe = info["CFBundleExecutable"]
    info.update(CFBundleName=NAME, CFBundleDisplayName=NAME, CFBundleIdentifier=BUNDLE_ID, CFBundleExecutable=NAME)
    info.pop("CFBundleIconName", None)          # so macOS shows app.icns rather than the original's asset icon
    plist.write_bytes(plistlib.dumps(info))
    (tmp / "Contents" / "MacOS" / old_exe).rename(tmp / "Contents" / "MacOS" / NAME)
    if ICON.exists():
        shutil.copyfile(ICON, tmp / "Contents" / "Resources" / "app.icns")
    (tmp / "Contents" / "Resources" / "mindspace-build.txt").write_text(stamp, encoding="utf-8")
    # The changes break the original's (ad-hoc) signature; sign the outer app again the same way.
    subprocess.run(["codesign", "--force", "--sign", "-", "--identifier", BUNDLE_ID, str(tmp)],
                   check=True, capture_output=True)
    shutil.rmtree(APP, ignore_errors=True)
    tmp.rename(APP)
    subprocess.run([_LSREGISTER, "-f", str(APP)], capture_output=True)   # so the Dock and Finder pick up the name and icon


def launch_args() -> list[str]:
    """Chrome switches for the theme and start page."""
    exts = ",".join(str(p) for p in EXTENSIONS if (p / "manifest.json").exists())
    return [f"--disable-extensions-except={exts}", f"--load-extension={exts}"] if exts else []
