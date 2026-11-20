import asyncio
import json
import logging
import os
import signal
import subprocess
import sys

from aiohttp import web

from .audio import AudioManager, HELPER
from .config import load_config
from .hotkeys import HOTKEY_LABELS, run as run_hotkeys
from .server import App
from .stt import STT
from .transcript import Transcript

log = logging.getLogger("aside")


def display_info(cfg) -> str:
    n = cfg["screen"]["capture_display"]
    if os.path.exists(HELPER):
        try:
            out = subprocess.run([HELPER, "displays"], capture_output=True, text=True, timeout=5).stdout
            for d in json.loads(out):
                if d.get("index") == n:
                    return f"display {n} ({d.get('name')}, {d.get('width')}x{d.get('height')})"
        except Exception:
            pass
    return f"display {n}"


def open_window(url: str):
    try:
        r = subprocess.run(["open", "-na", "Google Chrome", "--args", f"--app={url}",
                            "--window-size=900,1000"], capture_output=True)
        if r.returncode == 0:
            return
    except Exception:
        pass
    subprocess.run(["open", url])


class Overlay:
    """Runs `aside-helper overlay` and restarts it (with backoff) if it dies."""

    def __init__(self, url: str):
        self.url = url
        self.proc = None
        self.task = None
        self.stopping = False

    def start(self):
        self.task = asyncio.create_task(self._run())

    async def _pump_stderr(self, proc):
        while True:
            line = await proc.stderr.readline()
            if not line:
                return
            text = line.decode(errors="replace").rstrip()
            if text and text != "ready":
                log.info("overlay: %s", text)

    async def _run(self):
        delay = 1.0
        while not self.stopping:
            started = asyncio.get_running_loop().time()
            try:
                self.proc = await asyncio.create_subprocess_exec(
                    HELPER, "overlay", "--url", self.url, stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
                await asyncio.gather(self._pump_stderr(self.proc), self.proc.wait())
                code = self.proc.returncode
            except asyncio.CancelledError:
                raise
            except Exception as e:
                code = f"error {e}"
            if self.stopping:
                return
            if asyncio.get_running_loop().time() - started > 30:
                delay = 1.0
            log.warning("overlay exited (%s); restarting in %.0fs", code, delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30.0)

    def send(self, cmd: str):
        """show / hide / toggle the panel."""
        p = self.proc
        if p and p.returncode is None and p.stdin:
            try:
                p.stdin.write((cmd + "\n").encode())
            except Exception as e:
                log.warning("overlay %s failed: %s", cmd, e)

    async def stop(self):
        self.stopping = True
        if self.task:
            self.task.cancel()
        p = self.proc
        if p and p.returncode is None:
            try:
                p.terminate()
                await asyncio.wait_for(p.wait(), 2)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass


async def amain():
    cfg = load_config()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s",
                        datefmt="%H:%M:%S")
    transcript = Transcript()
    utterances: asyncio.Queue = asyncio.Queue()
    app = App(cfg, transcript)
    audio = AudioManager(cfg, utterances, app.set_listening)
    app.audio = audio
    stt = STT(cfg, utterances, transcript, app.on_transcript, app.set_stt_ready,
              on_partial=app.on_partial, audio=audio)

    apple = None
    if cfg["stt"].get("engine", "whisper") == "apple":
        if os.path.exists(HELPER):
            from .apple_stt import AppleSTT
            apple = AppleSTT(cfg, transcript, app.on_transcript, app.set_stt_ready, on_partial=app.on_partial)
        else:
            print("WARNING:   stt.engine = \"apple\" needs the helper binary (run ./run.sh); using whisper")

    port = cfg["server"]["port"]
    runner = web.AppRunner(app.make_web_app(), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    url = f"http://127.0.0.1:{port}"

    print("\n=== Aside ===")
    print(f"UI:        {url}")
    print("Hotkeys:   " + "  ".join(f"{v} {k}" for k, v in HOTKEY_LABELS.items()))
    print(f"Captures:  {display_info(cfg)} (keep this window on a different monitor)")
    print("Needs:     Screen Recording (system audio + screenshots), Microphone; the first run "
          "downloads the whisper model")
    if not os.path.exists(HELPER):
        print("WARNING:   helper binary missing; run ./run.sh to build it (no system audio/hotkeys)")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("WARNING:   ANTHROPIC_API_KEY not set (put it in .env)")
    print()

    test = bool(os.environ.get("ASIDE_TEST"))
    if test:
        print("TEST MODE: no hotkeys, overlay, window or audio")
        app.set_stt_ready(True)
        tasks = []
    else:
        if apple is not None:
            audio.apple = apple
            tasks = [asyncio.create_task(apple.run())]
        else:
            tasks = [asyncio.create_task(stt.run())]
        tasks.append(asyncio.create_task(run_hotkeys(app.hotkey)))
        audio.start()
    overlay = None
    overlay_on = (not test) and bool(cfg.get("overlay", {}).get("enabled")) and os.path.exists(HELPER)
    if cfg.get("overlay", {}).get("enabled") and not overlay_on:
        print("WARNING:   overlay enabled but helper binary missing; run ./run.sh to build it")
    if overlay_on:
        overlay = Overlay(f"{url}/?overlay=1")
        overlay.start()
        print("Overlay:   floating window hidden from screen sharing (ctrl+opt+H to show/hide)")
    elif cfg["server"].get("open_window") and not test:
        # An Aside window left open from an earlier run reconnects by itself within a
        # couple of seconds; only open a new one if nothing has connected.
        await asyncio.sleep(3)
        if not app.clients:
            await asyncio.get_running_loop().run_in_executor(None, open_window, url)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGHUP):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):
            pass

    async def show():
        if overlay:
            overlay.send("show")
        elif not app.clients:
            await loop.run_in_executor(None, open_window, url)

    async def window():
        await loop.run_in_executor(None, open_window, url)

    app.controls = {"show": show, "window": window, "quit": stop.set}
    if overlay:
        app.controls["toggle_overlay"] = lambda: overlay.send("toggle")
        app.controls["hide"] = lambda: overlay.send("hide")

    # Started from Aside.app: exit if the app goes away (crash, force quit).
    parent = int(os.environ.get("ASIDE_PARENT_PID") or 0)

    async def watch_parent():
        while True:
            await asyncio.sleep(2)
            try:
                os.kill(parent, 0)
            except ProcessLookupError:
                log.info("Aside.app is gone; shutting down")
                stop.set()
                return
            except PermissionError:
                pass
    if parent:
        tasks.append(asyncio.create_task(watch_parent()))

    try:
        await stop.wait()
        print("Stopping Aside...", flush=True)
    finally:
        if overlay:
            await overlay.stop()
        await audio.stop()
        if apple is not None:
            await apple.stop()
        for t in tasks:
            t.cancel()
        await runner.cleanup()


def main():
    try:
        asyncio.run(amain())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
