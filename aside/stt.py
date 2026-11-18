"""Single-worker whisper transcription."""
import asyncio
import logging
import re

import numpy as np

log = logging.getLogger("aside.stt")

PHANTOMS = {"thank you", "thanks for watching", "you", "bye", "thank you for watching",
            "thanks", "okay", "so", "uh", "um", "hmm"}
RMS_QUIET = 0.008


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


class STT:
    def __init__(self, cfg: dict, utterances: asyncio.Queue, transcript, on_entry, on_ready):
        self.model = cfg["stt"]["model"]
        self.language = cfg["stt"].get("language") or None
        self.q = utterances
        self.transcript = transcript
        self.on_entry = on_entry
        self.on_ready = on_ready
        self.stt_ready = False

    def _transcribe(self, audio: np.ndarray) -> tuple[str, float]:
        """Returns (text, worst avg_logprob among kept segments)."""
        import mlx_whisper
        r = mlx_whisper.transcribe(audio, path_or_hf_repo=self.model, language=self.language,
                                   condition_on_previous_text=False, verbose=None,
                                   compression_ratio_threshold=2.0, no_speech_threshold=0.5)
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
        text, worst = await asyncio.get_running_loop().run_in_executor(None, self._transcribe, audio)
        if not text:
            return ""
        n = _norm(text)
        if not n:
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
            await loop.run_in_executor(None, self._transcribe, np.zeros(16000, dtype=np.float32))
            self.stt_ready = True
            log.info("whisper model ready")
        except Exception as e:
            log.error("whisper warm-up failed: %s", e)
        self.on_ready(self.stt_ready)

    async def run(self):
        await self.warm()
        while True:
            speaker, pcm, ts = await self.q.get()
            try:
                text = await self.transcribe_pcm(pcm)
                if text:
                    entry = self.transcript.add(speaker, text, ts)
                    await self.on_entry(entry)
            except Exception as e:
                log.error("transcription failed: %s", e)
            finally:
                self.q.task_done()
