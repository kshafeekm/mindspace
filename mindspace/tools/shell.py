"""The "shell" skill: terminal commands. Off by default in setup; every command waits for your OK,
and some (sudo, rm -rf, disk erase, changing security settings, killing processes...) are never allowed at all."""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

import psutil

from .. import host
from .registry import Ctx, Result, tool
from .safety import check_path, check_shell, plain_path


def _command(cmd: str) -> tuple[list[str], dict]:
    if host.WINDOWS:
        utf8 = "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
        return (["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", utf8 + cmd],
                {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0), "stdin": asyncio.subprocess.DEVNULL})
    return ["/bin/zsh", "-c", cmd], {}


def _kill(pid: int) -> None:
    """Stop the command and everything it started."""
    try:
        parent = psutil.Process(pid)
        for p in [*parent.children(recursive=True), parent]:
            p.kill()
    except psutil.Error:
        pass


@tool("shell", "shell", f"Run a terminal command ({host.SHELL}) in your home folder or a given folder. The user approves each one.",
      {"command": {"type": "string"}, "folder": {"type": "string"}}, ["command"])
async def shell(args: dict, ctx: Ctx) -> Result:
    cmd = args["command"].strip()
    check_shell(cmd)
    cwd = plain_path(args.get("folder") or str(Path.home())).resolve()
    check_path(str(cwd))
    await ctx.approve("shell", f"Run: {cmd[:300]}", detail=f"{cmd}\n\nin {cwd}" if len(cmd) > 300 else f"in {cwd}")
    argv, extra = _command(cmd)
    proc = await asyncio.create_subprocess_exec(*argv, cwd=str(cwd), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, **extra)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 120)
    except TimeoutError:
        _kill(proc.pid)
        return Result("The command took over 2 minutes and was stopped.", ok=False)
    except asyncio.CancelledError:       # Stop, or Esc twice
        _kill(proc.pid)
        raise
    text = out.decode(errors="replace")
    if len(text) > 12000:
        text = text[:6000] + f"\n…[{len(text) - 12000:,} characters cut]…\n" + text[-6000:]
    return Result(f"Exit code {proc.returncode}\n{text}", ok=proc.returncode == 0)
