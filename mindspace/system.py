"""Live readings of the computer the team runs on, for the workspace HUD.

CPU, GPU, memory, heat, network, and which AI models are loaded and how much memory they hold: the
numbers that decide how fast the team can think. Sampled every 1.5 s, and only while a workspace page
is asking (it stops 30 s after the last request), with a short history for the sparklines.
"""

from __future__ import annotations

import asyncio
import collections
import platform
import re
import socket
import subprocess
import time
from datetime import datetime
from pathlib import Path

import httpx
import psutil

from . import host
from .config import settings

if host.WINDOWS:
    from .windows import readings

HISTORY = 80          # samples kept: two minutes at 1.5 s
INTERVAL = 1.5
IDLE_STOP = 30.0      # stop sampling this long after the last page asked

_THERMAL = {0: "nominal", 1: "fair", 2: "serious", 3: "critical"}
_PRESSURE = {1: "normal", 2: "warning", 4: "critical"}


def _sysctl(name: str) -> str:
    try:
        return subprocess.run(["sysctl", "-n", name], capture_output=True, text=True, timeout=2).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _gpu() -> dict:
    """GPU use, from the graphics driver's own statistics (no admin rights needed)."""
    if host.WINDOWS:
        return readings.gpu()
    try:
        out = subprocess.run(["ioreg", "-r", "-d", "1", "-w", "0", "-c", "IOAccelerator"],
                             capture_output=True, text=True, timeout=2).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}
    num = lambda key: int(m.group(1)) if (m := re.search(rf'"{re.escape(key)}"\s*=\s*(\d+)', out)) else None
    return {"util": num("Device Utilization %"), "renderer": num("Renderer Utilization %"),
            "mem": num("In use system memory"), "cores": num("gpu-core-count")}


def _pressure(percent: float) -> str:
    if host.WINDOWS:
        return readings.pressure(percent)
    return _PRESSURE.get(int(_sysctl("kern.memorystatus_vm_pressure_level") or 1), "normal")


def _thermal() -> str:
    if host.WINDOWS:          # programs without admin rights can't read it there
        return "unknown"
    try:
        from Foundation import NSProcessInfo
        return _THERMAL.get(int(NSProcessInfo.processInfo().thermalState()), "unknown")
    except Exception:  # noqa: BLE001 — not on a Mac, or no Foundation
        return "unknown"


class Monitor:
    def __init__(self) -> None:
        self.hist = {k: collections.deque(maxlen=HISTORY) for k in ("cpu", "gpu", "mem", "net_in", "net_out")}
        self.latest: dict = {}
        self.models: list[dict] = []
        self.static: dict | None = None
        self.started = time.time()
        self._task: asyncio.Task | None = None
        self._wanted = 0.0
        self._net: tuple[float, int, int] | None = None
        self._models_at = 0.0

    # ── the API ─────────────────────────────────────────────────────────────────────────────
    async def snapshot(self) -> dict:
        self._wanted = time.monotonic()
        if self.static is None:
            self.static = await asyncio.to_thread(self._static)
        if not self.latest:
            psutil.cpu_percent(None)
            psutil.cpu_percent(None, percpu=True)
            await asyncio.sleep(0.25)
            await self._sample()
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run())
        prov = settings["default_model"].get("provider", "")
        conf = settings["providers"].get(prov, {})
        return {**self.static, **self.latest, "models": self.models,
                "history": {k: list(v) for k, v in self.hist.items()},
                "ctx_limit": int(conf.get("num_ctx", 32768)) if conf.get("kind") == "ollama" else None,
                "server_up_s": round(time.time() - self.started)}

    def stop(self) -> None:
        if self._task:
            self._task.cancel()

    # ── sampling ────────────────────────────────────────────────────────────────────────────
    async def _run(self) -> None:
        while time.monotonic() - self._wanted < IDLE_STOP:
            await asyncio.sleep(INTERVAL)
            try:
                await self._sample()
            except Exception:  # noqa: BLE001 — a reading failed; try again next time
                pass

    def _static(self) -> dict:
        if host.WINDOWS:
            return {"host": socket.gethostname(), "chip": readings.chip() or platform.processor(), "p_cores": psutil.cpu_count(logical=False) or 0,
                    "e_cores": 0, "gpu_cores": None, "mem_total": psutil.virtual_memory().total, "os": readings.version(),
                    "boot_time": psutil.boot_time()}
        gpu = _gpu()
        name = (subprocess.run(["scutil", "--get", "ComputerName"], capture_output=True, text=True).stdout.strip()
                or socket.gethostname())
        return {"host": name, "chip": _sysctl("machdep.cpu.brand_string") or platform.processor(),
                "p_cores": int(_sysctl("hw.perflevel0.physicalcpu") or 0), "e_cores": int(_sysctl("hw.perflevel1.physicalcpu") or 0),
                "gpu_cores": gpu.get("cores"), "mem_total": psutil.virtual_memory().total,
                "os": f"macOS {platform.mac_ver()[0]}", "boot_time": psutil.boot_time()}

    async def _sample(self) -> None:
        cpu = psutil.cpu_percent(None)
        per = psutil.cpu_percent(None, percpu=True)
        vm, sw = psutil.virtual_memory(), psutil.swap_memory()
        gpu, pressure = await asyncio.gather(asyncio.to_thread(_gpu), asyncio.to_thread(_pressure, vm.percent))
        now = time.monotonic()
        io = psutil.net_io_counters()
        rx = tx = 0.0
        if self._net:
            dt = max(0.1, now - self._net[0])
            rx, tx = max(0, io.bytes_recv - self._net[1]) / dt, max(0, io.bytes_sent - self._net[2]) / dt
        self._net = (now, io.bytes_recv, io.bytes_sent)
        team = self._team_memory()
        disk = psutil.disk_usage(Path.home().anchor)
        used = vm.total - vm.available
        self.latest = {
            "cpu": round(cpu, 1), "per_core": [round(x) for x in per], "load": [round(x, 2) for x in psutil.getloadavg()],
            "gpu": gpu.get("util"), "gpu_mem": gpu.get("mem"),
            "mem_used": used, "mem_pct": round(used / vm.total * 100, 1), "swap_used": sw.used,
            "pressure": pressure, "thermal": _thermal(),
            "net_in": round(rx), "net_out": round(tx), "disk_free": disk.free, "disk_total": disk.total,
            "team_mem": team, "at": time.time(),
        }
        for k, v in (("cpu", cpu), ("gpu", gpu.get("util") or 0), ("mem", self.latest["mem_pct"]), ("net_in", rx), ("net_out", tx)):
            self.hist[k].append(round(v, 1))
        if now - self._models_at > 5:
            self._models_at = now
            self.models = await self._loaded_models()

    def _team_memory(self) -> int:
        """Memory used by Mindspace itself and what it started (its browser, the voice server)."""
        try:
            me = psutil.Process()
            procs = [me, *me.children(recursive=True)]
            return sum(p.memory_info().rss for p in procs if p.is_running())
        except (psutil.Error, OSError):
            return 0

    async def _loaded_models(self) -> list[dict]:
        """The models Ollama holds in memory right now, and for how much longer."""
        conf = next((c for c in settings["providers"].values() if c.get("kind") == "ollama"), None)
        if not conf:
            return []
        try:
            async with httpx.AsyncClient(timeout=1.5) as c:
                r = await c.get(conf.get("base_url", "http://127.0.0.1:11434").rstrip("/") + "/api/ps")
            out = []
            for m in r.json().get("models", []):
                left = None
                if m.get("expires_at"):
                    try:
                        left = max(0, round(datetime.fromisoformat(m["expires_at"]).timestamp() - time.time()))
                    except ValueError:
                        pass
                d = m.get("details") or {}
                out.append({"name": m.get("name", ""), "size": m.get("size", 0), "vram": m.get("size_vram", 0),
                            "params": d.get("parameter_size", ""), "quant": d.get("quantization_level", ""), "expires_in": left})
            return out
        except (httpx.HTTPError, ValueError):
            return self.models


monitor = Monitor()
