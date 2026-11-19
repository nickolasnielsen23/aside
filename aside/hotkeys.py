"""Spawn `aside-helper hotkeys` and dispatch the action lines."""
import asyncio
import logging
import os

from .audio import HELPER

log = logging.getLogger("aside.hotkeys")

HOTKEY_LABELS = {"ask": "⌃⌥A", "screen": "⌃⌥S", "deeper": "⌃⌥D", "clear": "⌃⌥X", "mute": "⌃⌥M",
                  "ui_scroll_up": "⌃⌥↑", "ui_scroll_down": "⌃⌥↓", "ui_prev": "⌃⌥←", "ui_next": "⌃⌥→"}


async def run(dispatch):
    """dispatch: async callable(action: str)."""
    backoff = 2.0
    while True:
        if not os.path.exists(HELPER):
            await asyncio.sleep(10)
            continue
        try:
            proc = await asyncio.create_subprocess_exec(
                HELPER, "hotkeys", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            backoff = 2.0
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                action = line.decode().strip()
                if action in HOTKEY_LABELS:
                    asyncio.create_task(dispatch(action))
            await proc.wait()
            err = (await proc.stderr.read()).decode(errors="replace").strip()
            log.error("aside-helper hotkeys exited (%s): %s", proc.returncode, err[-300:])
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.error("hotkeys error: %s", e)
        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, 30)
