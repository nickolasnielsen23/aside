"""Single-worker whisper transcription."""
import asyncio
import logging
import re
from concurrent.futures import ThreadPoolExecutor

import numpy as np

log = logging.getLogger("aside.stt")

PHANTOMS = {"thank you", "thanks for watching", "you", "bye", "thank you for watching",
            "thanks", "okay", "so", "uh", "um", "hmm"}
RMS_QUIET = 0.008
BPS = 32000                      # bytes per second of 16 kHz s16le
PARTIAL_MIN_FRAMES = 50          # start partials once the utterance is ~1.5 s
PARTIAL_PAUSE_FRAMES = 8         # a ~240 ms pause: likely sentence end, the best moment for a partial
PARTIAL_STEP_FRAMES = 90         # ... else after ~2.7 s of unbroken new speech (a call takes ~1.2 s)
TAIL_SKIP_BYTES = int(0.09 * BPS)  # reuse a partial as the final if at most this much audio is uncovered


def _norm(t: str) -> str:
    return re.sub(r"[^a-z ]", "", t.lower()).strip()


_SENT = re.compile(r"(?<=[.!?])\s+")
_REPEAT = re.compile(r"\b((?:\S+\s+){0,9}?\S+?)[.,!?]?(?:\s+\1[.,!?]?){2,}", re.IGNORECASE)


def collapse_repeats(text: str) -> str:
    """Whisper sometimes loops ("I like the first one. I like the first one. ...").
    Drop consecutive duplicate sentences, then any phrase repeated 3+ times in a row."""
    out: list[str] = []
    for s in _SENT.split(text.strip()):
        if s and (not out or _norm(s) != _norm(out[-1])):
            out.append(s)
    return _REPEAT.sub(r"\1", " ".join(out)).strip()


PROFILE_DIR = __import__("pathlib").Path(__file__).resolve().parent.parent / "profile"
_TERM = re.compile(r"\b(?:[A-Z][A-Za-z0-9]*[A-Z0-9][A-Za-z0-9]*|[A-Z][a-z]{2,}(?:[A-Z][a-z]+)*)\b")
_COMMON = {"The", "And", "For", "With", "From", "This", "That", "Led", "Built", "Wrote", "Owned",
           "Designed", "Managed", "Directed", "Executed", "Extended", "Defined", "Conducted",
           "Authored", "Software", "Hardware", "Languages", "Tools", "Expected", "Present",
           "Education", "Professional", "Experience", "Technical", "Projects", "Skills", "Resume"}


def build_glossary(extra: str = "", limit_chars: int = 600) -> str:
    """Proper nouns and acronyms from profile/*.md|*.txt plus config vocabulary, as a whisper
    initial_prompt so jargon ("CAD viewer", "KiCad", "LOX") is spelled right."""
    terms: list[str] = [t.strip() for t in re.split(r"[,\n]", extra or "") if t.strip()]
    try:
        for f in sorted(PROFILE_DIR.iterdir()):
            if f.suffix.lower() in (".md", ".txt"):
                terms += [t for t in _TERM.findall(f.read_text(encoding="utf-8")) if t not in _COMMON]
    except OSError:
        pass
    months = {"Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Sept", "Oct", "Nov",
              "Dec", "January", "February", "March", "April", "June", "July", "August",
              "September", "October", "November", "December"}

    def jargon(t: str) -> bool:  # acronyms, CamelCase, digits: what whisper gets wrong
        upper = sum(c.isupper() for c in t)
        return any(c.isdigit() for c in t) or (upper >= 2 and not (t.isupper() and len(t) >= 6))

    terms = [t for t in terms if t not in months and not (t.isalpha() and t.isupper() and len(t) >= 6)]
    terms = [t for t in terms if jargon(t)] + [t for t in terms if not jargon(t)]
    seen, out, size = set(), [], 0
    for t in terms:
        if t.lower() in seen:
            continue
        seen.add(t.lower())
        if size + len(t) + 2 > limit_chars:
            break
        out.append(t)
        size += len(t) + 2
    return ", ".join(out)


class STT:
    def __init__(self, cfg: dict, utterances: asyncio.Queue, transcript, on_entry, on_ready,
                 on_partial=None, audio=None):
        self.model = cfg["stt"]["model"]
        self.language = cfg["stt"].get("language") or None
        self.vocab = cfg["stt"].get("vocabulary", "")
        self.glossary = build_glossary(self.vocab)
        self._gloss_words = set(_norm(self.glossary).split())
        self.q = utterances
        self.transcript = transcript
        self.on_entry = on_entry
        self.on_ready = on_ready
        self.stt_ready = False
        self.on_partial = on_partial      # async callable(speaker, text, ts); text "" clears
        self.audio = audio
        self.partials_enabled = bool(cfg["stt"].get("partials", False)) and audio is not None
        self._lock = asyncio.Lock()       # one whisper call at a time; partials only take it when free
        self._pool = ThreadPoolExecutor(1, thread_name_prefix="whisper")
        self._attempt: dict = {}          # source -> (ts, frames) of the last partial tried
        self._shown: dict = {}            # source -> (ts, text) last broadcast
        if audio is not None:
            audio.transcript = transcript

    def _transcribe(self, audio: np.ndarray) -> tuple[str, float]:
        """Returns (text, worst avg_logprob among kept segments)."""
        import mlx_whisper
        r = mlx_whisper.transcribe(audio, path_or_hf_repo=self.model, language=self.language,
                                   condition_on_previous_text=False, verbose=None,
                                   compression_ratio_threshold=2.0, no_speech_threshold=0.5,
                                   initial_prompt=(self.glossary or None))
        kept, worst = [], 0.0
        for s in r.get("segments") or []:
            t = (s.get("text") or "").strip()
            lp = float(s.get("avg_logprob", 0.0))
            if not t:
                continue
            if s.get("no_speech_prob", 0.0) > 0.6 and lp < -0.7:
                continue  # probably noise, not speech
            if lp < -1.2:
                continue  # very low confidence: usually a hallucination
            kept.append(t)
            worst = min(worst, lp)
        if not r.get("segments"):
            kept = [(r.get("text") or "").strip()]
        return collapse_repeats(" ".join(kept)), worst

    async def transcribe_pcm(self, pcm: bytes) -> str:
        audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        rms = float(np.sqrt(np.mean(audio ** 2))) if len(audio) else 0.0
        text, worst = await asyncio.get_running_loop().run_in_executor(self._pool, self._transcribe, audio)
        if not text:
            return ""
        n = _norm(text)
        if not n:
            return ""
        # Whisper sometimes "transcribes" its glossary prompt on noise; drop that.
        words = n.split()
        if self._gloss_words and len(words) >= 3 and \
                sum(w in self._gloss_words for w in words) / len(words) > 0.8:
            return ""
        if rms < RMS_QUIET and (n in PHANTOMS or len(n) < 4):
            return ""
        # Short low-confidence fragments ("cuál You") are almost always noise.
        if len(n.split()) <= 3 and (worst < -0.6 or n in PHANTOMS):
            return ""
        return text

    async def warm(self):
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(self._pool, self._transcribe, np.zeros(16000, dtype=np.float32))
            self.stt_ready = True
            log.info("whisper model ready")
        except Exception as e:
            log.error("whisper warm-up failed: %s", e)
        self.on_ready(self.stt_ready)

    async def _finalize(self, speaker: str, pcm: bytes, ts: float) -> str:
        """Final text for an utterance. A whisper call costs ~1.2 s whatever the length, so
        transcribing only a tail doesn't help; but if the latest partial already covers all
        the audio (up to ~90 ms), it IS the final text (same audio, same model), so reuse it."""
        p = self.transcript.partials.get(speaker) if self.partials_enabled else None
        if p and p["ts"] == ts and p["text"] and 0 < p["covered"] <= len(pcm) \
                and len(pcm) - p["covered"] <= TAIL_SKIP_BYTES:
            return p["text"]
        return await self.transcribe_pcm(pcm)

    async def _emit_partial(self, speaker: str, text: str, ts: float):
        if self.on_partial and self._shown.get(speaker) != (ts, text):
            self._shown[speaker] = (ts, text)
            await self.on_partial(speaker, text, ts)

    async def _clear_partial(self, speaker: str, ts: float | None = None):
        p = self.transcript.partials.get(speaker)
        self.transcript.clear_partial(speaker, ts)
        shown = self._shown.get(speaker)
        if shown and shown[1] and (ts is None or shown[0] == ts):
            await self._emit_partial(speaker, "", shown[0])
        elif p and ts is None:
            self._shown.pop(speaker, None)

    async def _partial_tick(self):
        audio = self.audio
        for source, seg in audio.segs.items():  # drop partials whose utterance vanished
            p = self.transcript.partials.get(source)
            if p and (source, p["ts"]) not in audio.pending \
                    and not (seg.active and seg.start_ts == p["ts"]):
                await self._clear_partial(source, p["ts"])
        if self._lock.locked() or audio.pending or not self.q.empty():
            return  # whisper busy: never queue partials behind real work
        for source, seg in audio.segs.items():
            if audio.paused[source]:
                continue
            snap = seg.snapshot()
            if snap is None:
                continue
            pcm, ts, cut, silence = snap
            last = self._attempt.get(source, (None, 0))
            done = last[1] if last[0] == ts else 0
            if cut < PARTIAL_MIN_FRAMES:
                continue
            if not (cut - done >= PARTIAL_STEP_FRAMES or (silence >= PARTIAL_PAUSE_FRAMES and cut - done > 3)):
                continue
            self._attempt[source] = (ts, cut)
            async with self._lock:  # lock is free (checked above), so this doesn't wait
                text = await self.transcribe_pcm(pcm)
                if text:
                    self.transcript.set_partial(source, text, ts, len(pcm))
            if text:
                await self._emit_partial(source, text, ts)
            return  # one partial per tick; re-check idleness

    async def _partial_loop(self):
        while True:
            await asyncio.sleep(0.25)
            try:
                await self._partial_tick()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.error("partial transcription failed: %s", e)

    async def run(self):
        await self.warm()
        if self.partials_enabled:
            self._partial_task = asyncio.create_task(self._partial_loop())
        while True:
            speaker, pcm, ts = (await self.q.get())[:3]
            try:
                async with self._lock:  # waits for an in-flight partial (<~1 s)
                    text = await self._finalize(speaker, pcm, ts)
                if text:
                    entry = self.transcript.add(speaker, text, ts)
                    self.transcript.clear_partial(speaker, ts)
                    await self.on_entry(entry)
                else:
                    await self._clear_partial(speaker, ts)
            except Exception as e:
                log.error("transcription failed: %s", e)
                self.transcript.clear_partial(speaker, ts)
            finally:
                if self.audio is not None:
                    self.audio.pending.discard((speaker, ts))
                self.q.task_done()
