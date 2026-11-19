"""Aside self-test: checks the local setup without calling the Claude API.

Run:  uv run python -m aside.selftest      (or ./run.sh --selftest)
Exit code 0 when every critical check passes.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HELPER = ROOT / "helper" / ".build" / "release" / "aside-helper"

results: list[tuple[str, str, str, str]] = []  # (status, name, detail, fix)


def record(status: str, name: str, detail: str = "", fix: str = ""):
    results.append((status, name, detail, fix))
    mark = {"ok": "✓", "fail": "✗", "warn": "!"}[status]
    print(f"  {mark} {name}" + (f"  {detail}" if detail else ""))
    if status != "ok" and fix:
        print(f"      fix: {fix}")
    sys.stdout.flush()


def check(name: str, critical: bool = True):
    """Decorator: fn returns (detail, fix) on success or raises Problem(msg, fix)."""
    def deco(fn):
        try:
            detail = fn() or ""
            record("ok", name, detail)
        except Problem as p:
            record("fail" if critical else "warn", name, str(p), p.fix)
        except Exception as e:  # noqa: BLE001
            record("fail" if critical else "warn", name, f"{type(e).__name__}: {e}")
        return fn
    return deco


class Problem(Exception):
    def __init__(self, msg: str, fix: str = ""):
        super().__init__(msg)
        self.fix = fix


def _run_helper(*args, timeout=10):
    return subprocess.run([str(HELPER), *args], capture_output=True, text=True, timeout=timeout)


def _load_config() -> dict:
    path = ROOT / "config.toml"
    if not path.exists():
        path = ROOT / "config.example.toml"
    with open(path, "rb") as f:
        return tomllib.load(f)


def _displays() -> list[dict]:
    r = _run_helper("displays")
    if r.returncode != 0:
        raise Problem(f"exit {r.returncode}: {r.stderr.strip()[:120]}", "rebuild: swift build -c release --package-path helper")
    return json.loads(r.stdout)


def main() -> int:
    print(f"Aside self-test ({ROOT})\n")

    @check("Python dependencies import")
    def _():
        missing = []
        for mod in ["anthropic", "aiohttp", "numpy", "sounddevice", "mlx_whisper", "webrtcvad", "PIL", "dotenv"]:
            try:
                __import__(mod)
            except Exception as e:  # noqa: BLE001
                missing.append(f"{mod} ({type(e).__name__})")
        if missing:
            raise Problem("cannot import: " + ", ".join(missing), "run: uv sync")
        return "all importable"

    helper_ok = False

    @check("Swift helper binary built")
    def _():
        nonlocal helper_ok
        if not HELPER.exists() or not os.access(HELPER, os.X_OK):
            raise Problem("helper/.build/release/aside-helper not found",
                          "build it: swift build -c release --package-path helper  (./run.sh also builds it)")
        helper_ok = True
        return "found"

    displays: list[dict] = []

    @check("aside-helper displays works")
    def _():
        if not helper_ok:
            raise Problem("skipped (no helper binary)", "build the helper first")
        displays.extend(_displays())
        if not displays:
            raise Problem("no displays reported", "rebuild the helper")
        return "; ".join(f"{d['index']}={d.get('name', '?')} {d.get('width')}x{d.get('height')}"
                         + (" (main)" if d.get("main") else "") for d in displays)

    cfg: dict = {}

    @check("config.toml parses")
    def _():
        try:
            cfg.update(_load_config())
        except tomllib.TOMLDecodeError as e:
            raise Problem(f"syntax error: {e}", "fix config.toml, or delete it to restore config.example.toml")
        src = "config.toml" if (ROOT / "config.toml").exists() else "config.example.toml (config.toml is created on first run)"
        return src

    @check("capture_display is valid")
    def _():
        n = (cfg.get("screen") or {}).get("capture_display", 1)
        if not displays:
            raise Problem(f"capture_display={n}, cannot verify without the display list",
                          "fix the displays check above")
        if not isinstance(n, int) or not 1 <= n <= len(displays):
            raise Problem(f"capture_display={n} but only {len(displays)} display(s) found",
                          f"set [screen] capture_display to 1..{len(displays)} in config.toml")
        return f"display {n} of {len(displays)}"

    @check("Screen capture works (Screen Recording permission)")
    def _():
        n = (cfg.get("screen") or {}).get("capture_display", 1)
        fd, path = tempfile.mkstemp(suffix=".jpg", prefix="aside_selftest_")
        os.close(fd)
        try:
            r = subprocess.run(["screencapture", "-x", "-t", "jpg", "-D", str(n), path],
                               capture_output=True, text=True, timeout=15)
            size = os.path.getsize(path) if os.path.exists(path) else 0
            if r.returncode != 0 or size == 0:
                raise Problem((r.stderr or "no image produced").strip()[:120],
                              "System Settings > Privacy & Security > Screen Recording: enable your terminal, then restart it")
            from PIL import Image
            with Image.open(path) as im:
                return f"{im.size[0]}x{im.size[1]}, {size // 1024} KB"
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass

    @check("Microphone opens")
    def _():
        import numpy as np
        import sounddevice as sd
        dev = (cfg.get("audio") or {}).get("mic_device") or None
        try:
            data = sd.rec(int(0.5 * 16000), samplerate=16000, channels=1, dtype="int16", device=dev)
            sd.wait()
        except Exception as e:  # noqa: BLE001
            raise Problem(str(e)[:120], "grant Microphone permission to your terminal (System Settings > Privacy & Security > Microphone) or set audio.mic_device")
        peak = int(np.abs(data).max())
        pct = peak / 32768 * 100
        if peak == 0:
            raise Problem("opened but the signal is all zeros (permission denied?)",
                          "grant Microphone permission to your terminal and restart it")
        return f"peak level {pct:.1f}%" + (" (very quiet: check input volume)" if pct < 0.1 else "")

    @check("System audio helper produces data")
    def _():
        if not helper_ok:
            raise Problem("skipped (no helper binary)", "build the helper first")
        proc = subprocess.Popen([str(HELPER), "audio"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        total = 0
        try:
            import selectors
            sel = selectors.DefaultSelector()
            sel.register(proc.stdout, selectors.EVENT_READ)
            deadline = time.time() + 3.5
            while time.time() < deadline and total == 0:
                if proc.poll() is not None:
                    break
                if sel.select(0.2):
                    total += len(os.read(proc.stdout.fileno(), 65536))
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                _, err = proc.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                _, err = proc.communicate()
        if total == 0:
            msg = (err or b"").decode(errors="replace").strip().splitlines()
            raise Problem((msg[-1] if msg else "no bytes within 3 s")[:140],
                          "grant Screen Recording permission to your terminal (System Settings > Privacy & Security), restart it")
        return f"{total} bytes received"

    @check("Whisper model in Hugging Face cache")
    def _():
        repo = (cfg.get("stt") or {}).get("model", "mlx-community/whisper-large-v3-turbo")
        hub = Path(os.environ.get("HF_HUB_CACHE") or
                   Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub")
        d = hub / ("models--" + repo.replace("/", "--"))
        snaps = list((d / "snapshots").glob("*/*")) if d.exists() else []
        if not snaps:
            raise Problem(f"{repo} not cached in {hub}",
                          "it downloads on first run (~1.6 GB); start Aside once with internet on, or: uv run python -c \"import mlx_whisper\"")
        return repo

    @check("ANTHROPIC_API_KEY set")
    def _():
        from dotenv import dotenv_values
        key = os.environ.get("ANTHROPIC_API_KEY") or dotenv_values(ROOT / ".env").get("ANTHROPIC_API_KEY") or ""
        key = key.strip()
        if not key:
            raise Problem("missing", "add ANTHROPIC_API_KEY=sk-ant-... to the .env file in the Aside folder")
        shown = key[:7] + "…" if key.startswith("sk-ant") else "…"
        return f"set ({shown}, {len(key)} chars)"

    @check("profile/ files", critical=False)
    def _():
        d = ROOT / "profile"
        files = sorted(p.name for p in d.iterdir() if p.suffix.lower() in (".md", ".txt")) if d.is_dir() else []
        if not files:
            raise Problem("none found", "optional: put your resume as profile/resume.md so answers can reference your background")
        return ", ".join(files)

    failed = [r for r in results if r[0] == "fail"]
    warned = [r for r in results if r[0] == "warn"]
    print()
    if failed:
        print(f"{len(failed)} critical check(s) failed, {len(warned)} warning(s).")
    else:
        print(f"All critical checks passed ({len(warned)} warning(s)).")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
