"""The kill switch, fed events directly (nothing is posted to the Mac)."""

import asyncio
import time

import Quartz

from mindspace.tools.mac_input import MAGIC, Guard

KEY_DOWN = Quartz.kCGEventKeyDown


def esc(ours=False):
    ev = Quartz.CGEventCreateKeyboardEvent(None, 53, True)
    if ours:
        Quartz.CGEventSetIntegerValueField(ev, Quartz.kCGEventSourceUserData, MAGIC)
    return ev


def test_double_esc_kills_and_own_events_are_ignored():
    async def go():
        kills = []
        g = Guard()
        g._loop, g._on_kill = asyncio.get_running_loop(), lambda: kills.append(1)
        g._seen(None, KEY_DOWN, esc(ours=True), None)          # the AI's own Esc presses don't count
        g._seen(None, KEY_DOWN, esc(ours=True), None)
        await asyncio.sleep(0.01)
        assert kills == [] and g.last_real == 0.0
        g._seen(None, KEY_DOWN, esc(), None)                    # yours do
        await asyncio.sleep(0.8)                                # too slow: not a double press
        g._seen(None, KEY_DOWN, esc(), None)
        await asyncio.sleep(0.01)
        assert kills == [] and g.last_real > 0
        g._seen(None, KEY_DOWN, esc(), None)                    # quick second press: stop everything
        await asyncio.sleep(0.01)
        assert kills == [1]
    asyncio.run(go())


def test_ai_waits_while_you_use_the_mouse():
    async def go():
        g = Guard()
        g.last_real = time.monotonic()
        t = time.perf_counter()
        await g.wait_until_idle("Jarvys", idle=0.4)
        assert time.perf_counter() - t >= 0.35
        t = time.perf_counter()
        await g.wait_until_idle("Jarvys", idle=0.4)            # you've been still: no wait
        assert time.perf_counter() - t < 0.05
    asyncio.run(go())
