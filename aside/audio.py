"""Audio sources -> VAD segmenter -> utterance queue."""
import asyncio
import collections

import numpy as np
import logging
import os
import time

import webrtcvad

log = logging.getLogger("aside.audio")

RATE = 16000
FRAME_MS = 30
FRAME_BYTES = RATE * FRAME_MS // 1000 * 2  # 960
PREROLL_FRAMES = 5          # ~150 ms
END_SILENCE_FRAMES = 23     # ~700 ms
MAX_UTT_FRAMES = 15000 // FRAME_MS  # past 15 s, split at the quietest point (long chunks make whisper loop)
SPLIT_WINDOW = 2500 // FRAME_MS     # look for that quiet point in the last 2.5 s
MIN_SPEECH_FRAMES = 14      # ~420 ms of speech
QUIET_WINDOW = 12           # partial snapshots cut at the quietest frame of the last ~360 ms

HELPER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "helper", ".build", "release", "aside-helper")


class Segmenter:
    """Feed raw s16le 16 kHz mono bytes; returns finished (pcm, start_ts) utterances."""

    def __init__(self, aggressiveness: int = 2, end_silence_frames: int | None = None):
        self.end_silence = end_silence_frames or END_SILENCE_FRAMES
        self.vad = webrtcvad.Vad(aggressiveness)
        self.buf = b""
        self.preroll = collections.deque(maxlen=PREROLL_FRAMES)
        self.reset_utt()

    def reset_utt(self):
        self.active = False
        self.frames: list[bytes] = []
        self.speech = 0
        self.silence = 0
        self.start_ts = 0.0

    def reset(self):
        self.buf = b""
        self.preroll.clear()
        self.reset_utt()

    def _finish(self, out: list):
        if self.speech >= MIN_SPEECH_FRAMES:
            tail = self.silence
            frames = self.frames[:-tail] if 0 < tail < len(self.frames) else self.frames
            out.append((b"".join(frames), self.start_ts))
        self.reset_utt()

    def _split_quietest(self, out: list):
        """Long utterance: cut at the lowest-energy frame near the end instead of mid-word,
        and keep the remainder as the start of the next utterance."""
        win = self.frames[-SPLIT_WINDOW:]
        energy = [int(np.abs(np.frombuffer(f, dtype=np.int16)).mean()) for f in win]
        cut = len(self.frames) - len(win) + int(np.argmin(energy)) + 1
        head, tail = self.frames[:cut], self.frames[cut:]
        out.append((b"".join(head), self.start_ts))
        start = self.start_ts + cut * FRAME_MS / 1000
        self.reset_utt()
        self.active = True
        self.frames = tail
        self.start_ts = start
        self.speech = len(tail)

    def snapshot(self):
        """In-progress utterance so far as (pcm, start_ts, n_frames), cut where the final
        transcription would cut (before trailing silence) or else at the quietest recent
        frame so a partial doesn't end mid-word. None if nothing worth transcribing."""
        if not self.active or self.speech < MIN_SPEECH_FRAMES:
            return None
        n = len(self.frames)
        if self.silence > 0:
            cut = n - self.silence
        else:
            win = self.frames[-QUIET_WINDOW:]
            energy = [int(np.abs(np.frombuffer(f, dtype=np.int16)).mean()) for f in win]
            cut = n - len(win) + int(np.argmin(energy)) + 1
        if cut <= 0:
            return None
        return b"".join(self.frames[:cut]), self.start_ts, cut, self.silence

    def flush(self) -> list:
        """Close the in-progress utterance now (used when a hotkey is pressed)."""
        out: list = []
        if self.active:
            self._finish(out)
        return out

    def feed(self, data: bytes) -> list:
        out: list = []
        self.buf += data
        while len(self.buf) >= FRAME_BYTES:
            frame, self.buf = self.buf[:FRAME_BYTES], self.buf[FRAME_BYTES:]
            is_speech = self.vad.is_speech(frame, RATE)
            if not self.active:
                if is_speech:
                    self.active = True
                    self.frames = list(self.preroll) + [frame]
                    self.start_ts = time.time() - len(self.frames) * FRAME_MS / 1000
                    self.speech = 1
                    self.silence = 0
                    self.preroll.clear()
                else:
                    self.preroll.append(frame)
                continue
            self.frames.append(frame)
            if is_speech:
                self.speech += 1
                self.silence = 0
            else:
                self.silence += 1
            if self.silence >= self.end_silence:
                self._finish(out)
            elif len(self.frames) >= MAX_UTT_FRAMES:
                self._split_quietest(out)
        return out


class AudioManager:
    def __init__(self, cfg: dict, utterances: asyncio.Queue, on_status):
        self.cfg = cfg
        self.q = utterances
        self.on_status = on_status  # callable(listening: dict)
        self.listening = {"them": False, "me": False}
        self.paused = {"them": False, "me": False}
        ms = int(cfg.get("stt", {}).get("them_end_silence_ms", 0) or 0)  # 0 = default (700 ms); 500 saved only ~0.1 s
        self.segs = {"them": Segmenter(2, round(ms / FRAME_MS) if ms else None),
                     "me": Segmenter(3)}  # stricter VAD on the room mic
        self._tasks: list[asyncio.Task] = []
        self._proc = None
        self.transcript = None   # set by STT (partials live on the Transcript)
        self.pending: set = set()  # (source, ts) of utterances queued/being transcribed
        self.apple = None          # AppleSTT when [stt] engine = "apple" (replaces VAD + whisper queue)

    def start(self):
        self._tasks.append(asyncio.create_task(self._system_loop()))
        if self.cfg["audio"].get("mic", True):
            self._tasks.append(asyncio.create_task(self._mic_loop()))

    async def stop(self):
        for t in self._tasks:
            t.cancel()
        if self._proc and self._proc.returncode is None:
            self._proc.kill()

    def toggle(self, source: str):
        if source not in self.paused:
            return
        self.paused[source] = not self.paused[source]
        self.segs[source].reset()
        self._apple_paused(source)
        self._publish()

    def set_paused(self, paused: bool):
        for source in self.paused:
            self.paused[source] = paused
            self.segs[source].reset()
            self._apple_paused(source)
        self._publish()

    def _apple_paused(self, source: str):
        if self.apple is not None and self.paused[source]:
            asyncio.create_task(self.apple.pause(source))

    def muted(self) -> bool:
        return all(self.paused.values())

    def effective(self) -> dict:
        return {k: self.listening[k] and not self.paused[k] for k in self.listening}

    def _publish(self):
        self.on_status(self.effective())

    def _set(self, source: str, val: bool):
        if self.listening[source] != val:
            self.listening[source] = val
            self._publish()

    async def settle(self, timeout: float = 4.0) -> bool:
        """Flush half-finished speech and wait (briefly) until it's transcribed,
        so a hotkey pressed right after a question still includes that question.
        Returns False if the wait hit the ceiling. Utterances that already have a partial
        transcript only need their short tail transcribed (see STT._finalize)."""
        if self.apple is not None:  # streaming engine: just give the in-progress final a moment
            return await self.apple.settle()
        for source, seg in self.segs.items():
            if not self.paused[source]:
                for pcm, ts in seg.flush():
                    self._enqueue(source, pcm, ts)
        try:
            await asyncio.wait_for(self.q.join(), timeout)
            return True
        except asyncio.TimeoutError:
            return False  # caller may fall back to the latest partial text

    def _enqueue(self, source: str, pcm: bytes, ts: float):
        self.pending.add((source, ts))
        self.q.put_nowait((source, pcm, ts))

    def _feed(self, source: str, data: bytes):
        if self.paused[source]:
            return
        if self.apple is not None:
            self.apple.feed(source, data)
            return
        for pcm, ts in self.segs[source].feed(data):
            self._enqueue(source, pcm, ts)

    async def _system_loop(self):
        backoff = 2.0
        while True:
            if not os.path.exists(HELPER):
                log.warning("helper binary not found at %s (run ./run.sh to build); retrying", HELPER)
                self._set("them", False)
                await asyncio.sleep(10)
                continue
            args = [HELPER, "audio"]
            for app in self.cfg["audio"].get("system_apps", []) or []:
                args += ["--app", app]
            started = time.time()
            try:
                self._proc = proc = await asyncio.create_subprocess_exec(
                    *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                err_task = asyncio.create_task(self._drain_stderr(proc))
                got = False
                while True:
                    data = await proc.stdout.read(8192)
                    if not data:
                        break
                    if not got:
                        got = True
                        self._set("them", True)
                    self._feed("them", data)
                await proc.wait()
                err = await err_task
                if "No display found" in (err or ""):
                    log.warning("call audio paused: screen is locked or displays are asleep; "
                                "it resumes automatically after you unlock")
                else:
                    log.error("aside-helper audio exited (%s): %s", proc.returncode, err or "no stderr")
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.error("system audio error: %s", e)
            self._set("them", False)
            self.segs["them"].reset()
            backoff = 2.0 if time.time() - started > 30 else min(backoff * 2, 30)
            await asyncio.sleep(backoff)

    async def _drain_stderr(self, proc) -> str:
        lines: collections.deque = collections.deque(maxlen=10)
        while True:
            line = await proc.stderr.readline()
            if not line:
                break
            lines.append(line.decode(errors="replace").rstrip())
        return " | ".join(lines)

    async def _mic_loop(self):
        import sounddevice as sd
        loop = asyncio.get_running_loop()
        dev = self.cfg["audio"].get("mic_device") or None
        while True:
            try:
                def cb(indata, frames, t, status):
                    loop.call_soon_threadsafe(self._feed, "me", bytes(indata))
                stream = sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16",
                                           blocksize=480, device=dev, callback=cb)
                stream.start()
                self._set("me", True)
                try:
                    while stream.active:
                        await asyncio.sleep(1)
                finally:
                    stream.stop()
                    stream.close()
                log.error("mic stream stopped")
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.error("mic error: %s (check Microphone permission / audio.mic_device)", e)
            self._set("me", False)
            await asyncio.sleep(10)
