"""The "shell" skill: terminal commands. Off by default in setup; every command waits for your OK,
and some (sudo, rm -rf, disk erase, killing processes...) are never allowed at all."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from .registry import Ctx, Result, tool
from .safety import check_shell


@tool("shell", "shell", "Run a terminal command (zsh) in your home folder or a given folder. The user approves each one.",
      {"command": {"type": "string"}, "folder": {"type": "string"}}, ["command"])
async def shell(args: dict, ctx: Ctx) -> Result:
    cmd = args["command"].strip()
    check_shell(cmd)
    cwd = Path(os.path.expanduser(args.get("folder") or "~")).resolve()
    await ctx.approve("shell", f"Run: {cmd[:300]}", detail=f"in {cwd}")
    proc = await asyncio.create_subprocess_exec("/bin/zsh", "-c", cmd, cwd=str(cwd), stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 120)
    except TimeoutError:
        proc.kill()
        return Result("The command took over 2 minutes and was stopped.", ok=False)
    text = out.decode(errors="replace")
    if len(text) > 12000:
        text = text[:6000] + f"\n…[{len(text) - 12000:,} characters cut]…\n" + text[-6000:]
    return Result(f"Exit code {proc.returncode}\n{text}", ok=proc.returncode == 0)
