import asyncio
import io
import os
import subprocess
import tempfile

from PIL import Image

MAX_EDGE = 2576  # Sonnet 5.x reads up to 2576 px; keeps small code text legible


class ScreenError(RuntimeError):
    pass


def capture(display_index: int) -> bytes:
    fd, path = tempfile.mkstemp(suffix=".jpg", prefix="aside_")
    os.close(fd)
    try:
        r = subprocess.run(["screencapture", "-x", "-t", "jpg", "-D", str(display_index), path],
                           capture_output=True, text=True, timeout=15)
        if r.returncode != 0 or not os.path.exists(path) or os.path.getsize(path) == 0:
            msg = (r.stderr or "").strip() or "screencapture produced no image"
            raise ScreenError(
                f"Screen capture of display {display_index} failed ({msg}). Grant Screen Recording "
                "permission to your terminal in System Settings > Privacy & Security, and check "
                "screen.capture_display in config.toml.")
        img = Image.open(path)
        img.load()
        img = img.convert("RGB")
        w, h = img.size
        scale = MAX_EDGE / max(w, h)
        if scale < 1:
            img = img.resize((round(w * scale), round(h * scale)), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85)
        return buf.getvalue()
    except subprocess.TimeoutExpired:
        raise ScreenError("screencapture timed out")
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


async def capture_async(display_index: int) -> bytes:
    return await asyncio.get_running_loop().run_in_executor(None, capture, display_index)
