"""Apple on-device streaming transcription (SpeechAnalyzer) via `aside-helper stt`.

One helper process per source ("them"/"me"). Raw 16 kHz mono s16le PCM goes to its stdin; it
prints JSON lines: {"type":"ready"} | {"type":"volatile"|"final","text","start","end"} (audio
seconds from stream start) | {"type":"error","message"}.
finals -> Transcript entries (+ on_entry); volatiles -> Transcript partials (+ on_partial).
"""
import asyncio
import json
import logging
import time

log = logging.getLogger("aside.apple_stt")

BPS = 32000                 # bytes/s of 16 kHz s16le
GAP_REBASE = 0.5            # a feed gap longer than this (pause/mute) re-anchors audio-time to wall-time
SETTLE_BUDGET = 0.4         # on Ask, wait this long for an in-progress final


def parse_line(line: str | bytes) -> dict | None:
    """One helper stdout line -> message dict, or None if it isn't a valid message."""
    if isinstance(line, bytes):
        line = line.decode(errors="replace")
    line = line.strip()
    if not line:
        return None
    try:
        m = json.loads(line)
    except ValueError:
        return None
    if not isinstance(m, dict) or m.get("type") not in ("ready", "volatile", "final", "error"):
        return None
    return m


class AppleStream:
    """One `aside-helper stt` process for one source; restarts with backoff if it dies."""

    def __init__(self, source: str, argv: list[str], handler, on_state=None):
        self.source = source
        self.argv = argv
        self.handler = handler            # async callable(source, msg, ts_base)
        self.on_state = on_state          # callable(source, ready: bool)
        self.proc = None
        self.ready = False
        self.fed = 0                      # bytes written to the current process
        self.base = 0.0                   # wall time of audio-time 0
        self.last_feed = 0.0
        self._task: asyncio.Task | None = None
        self.stopping = False
        self.last_error = ""

    def start(self):
        self._task = asyncio.create_task(self._run())

    def feed(self, data: bytes):
        p = self.proc
        if not self.ready or p is None or p.returncode is not None or p.stdin is None:
            return
        now = time.time()
        if self.fed == 0 or now - self.last_feed > GAP_REBASE:
            self.base = now - self.fed / BPS - len(data) / BPS   # re-anchor after a gap
        self.last_feed = now
        try:
            p.stdin.write(data)
            self.fed += len(data)
        except Exception:
            pass

    async def _run(self):
        backoff = 1.0
        while not self.stopping:
            started = time.time()
            try:
                self.proc = p = await asyncio.create_subprocess_exec(
                    *self.argv, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE)
                self.fed = 0
                err_task = asyncio.create_task(self._drain_stderr(p))
                while True:
                    line = await p.stdout.readline()
                    if not line:
                        break
                    m = parse_line(line)
                    if m is None:
                        continue
                    if m["type"] == "ready":
                        self.ready = True
                        if self.on_state:
                            self.on_state(self.source, True)
                        continue
                    if m["type"] == "error":
                        self.last_error = str(m.get("message", ""))
                        log.error("apple stt (%s): %s", self.source, self.last_error)
                        continue
                    await self.handler(self.source, m, self.base)
                await p.wait()
                err_task.cancel()
                log.error("aside-helper stt (%s) exited (%s) %s", self.source, p.returncode, self.last_error)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.error("apple stt (%s) failed: %s", self.source, e)
            self.ready = False
            if self.on_state:
                self.on_state(self.source, False)
            if self.stopping:
                return
            backoff = 1.0 if time.time() - started > 30 else min(backoff * 2, 30.0)
            await asyncio.sleep(backoff)

    async def _drain_stderr(self, p):
        while True:
            line = await p.stderr.readline()
            if not line:
                return
            text = line.decode(errors="replace").rstrip()
            if text and text != "ready":
                log.info("stt helper (%s): %s", self.source, text)

    async def stop(self):
        self.stopping = True
        if self._task:
            self._task.cancel()
        p = self.proc
        if p and p.returncode is None:
            try:
                p.stdin.close()
                p.kill()
            except Exception:
                pass


class AppleSTT:
    def __init__(self, cfg: dict, transcript, on_entry, on_ready, on_partial=None, helper: str | None = None,
                 argv: list[str] | None = None, sources=("them", "me")):
        scfg = cfg.get("stt", {})
        if helper is None:
            from .audio import HELPER
            helper = HELPER
        locale = scfg.get("apple_locale") or "en-US"
        self.argv = argv or [helper, "stt", "--locale", locale] + ([] if scfg.get("apple_fast", True) else ["--accurate"])
        self.transcript = transcript
        self.on_entry = on_entry
        self.on_ready = on_ready
        self.on_partial = on_partial
        self.streams = {s: AppleStream(s, self.argv, self._handle, self._state) for s in sources}
        self._shown: dict = {}
        self._ready_sent: bool | None = None

    # ---- lifecycle ----
    def start(self):
        for s in self.streams.values():
            s.start()

    async def run(self):  # same shape as STT.run so __main__ can schedule either
        self.start()
        await asyncio.Event().wait()

    async def stop(self):
        for s in self.streams.values():
            await s.stop()

    def _state(self, source: str, ready: bool):
        any_ready = any(s.ready for s in self.streams.values())
        if any_ready != self._ready_sent:
            self._ready_sent = any_ready
            self.on_ready(any_ready)

    # ---- audio in ----
    def feed(self, source: str, data: bytes):
        s = self.streams.get(source)
        if s:
            s.feed(data)

    async def pause(self, source: str):
        """Source paused/muted: its audio stops flowing; drop any half-shown line."""
        await self._clear(source)

    # ---- results out ----
    async def _emit(self, speaker: str, text: str, ts: float):
        if self.on_partial and self._shown.get(speaker) != (ts, text):
            self._shown[speaker] = (ts, text)
            await self.on_partial(speaker, text, ts)

    async def _clear(self, speaker: str):
        p = self.transcript.partials.get(speaker)
        self.transcript.clear_partial(speaker)
        shown = self._shown.get(speaker)
        if shown and shown[1]:
            await self._emit(speaker, "", shown[0])
        elif p:
            self._shown.pop(speaker, None)

    async def _handle(self, speaker: str, m: dict, base: float):
        text = (m.get("text") or "").strip()
        ts = base + float(m.get("start") or 0.0)
        if m["type"] == "volatile":
            if text:
                self.transcript.set_partial(speaker, text, ts, 0)
                await self._emit(speaker, text, ts)
            return
        # final
        await self._clear(speaker)
        if text:
            entry = self.transcript.add(speaker, text, ts)
            await self.on_entry(entry)

    # ---- Ask ----
    async def settle(self, budget: float = SETTLE_BUDGET) -> bool:
        """Give an in-progress utterance up to `budget` s to become final. True if nothing is
        left in progress; False means the caller should include the latest volatile text
        (Transcript.recent(include_partials=True) marks it 'still speaking')."""
        deadline = time.monotonic() + budget
        while time.monotonic() < deadline:
            if not self.transcript.partials:
                return True
            await asyncio.sleep(0.02)
        return not self.transcript.partials
