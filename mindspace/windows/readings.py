"""Readings only Windows has: the processor's name, and NVIDIA graphics cards."""

from __future__ import annotations

import shutil
import subprocess
import sys


def chip() -> str:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            return " ".join(str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).split())
    except OSError:
        return ""


def version() -> str:
    build = sys.getwindowsversion().build
    return f"Windows {11 if build >= 22000 else 10} ({build})"


_smi: str | None = None       # "" once we know there isn't one


def gpu() -> dict:
    """An NVIDIA card's use and memory, from the tool its driver installs. Other makes have no such tool."""
    global _smi
    if _smi is None:
        _smi = shutil.which("nvidia-smi") or ""
    if not _smi:
        return {}
    try:
        out = subprocess.run([_smi, "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader,nounits"], capture_output=True,
                             text=True, timeout=3, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return parse_gpu(out)
    except (OSError, subprocess.TimeoutExpired):
        return {}


def parse_gpu(out: str) -> dict:
    """With several cards: the busiest one's use, and all the memory in use."""
    use, memory = [], 0
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 2 and parts[0].isdigit():
            use.append(int(parts[0]))
            memory += int(parts[1]) * 1024 * 1024 if parts[1].isdigit() else 0
    return {"util": max(use), "mem": memory or None} if use else {}


def pressure(percent: float) -> str:
    """Windows doesn't rate memory pressure like macOS does; how full it is says much the same."""
    return "critical" if percent >= 95 else "warning" if percent >= 88 else "normal"
