import time
from collections import deque


class Transcript:
    def __init__(self, keep_seconds: float = 1800):
        self.keep = keep_seconds
        self.entries: deque = deque()
        self.partials: dict = {}  # speaker -> {text, ts, covered(bytes)}; in-progress utterances only

    def add(self, speaker: str, text: str, ts: float | None = None) -> dict:
        e = {"speaker": speaker, "text": text, "ts": ts if ts is not None else time.time()}
        self.entries.append(e)
        cutoff = time.time() - self.keep
        while self.entries and self.entries[0]["ts"] < cutoff:
            self.entries.popleft()
        return e

    def set_partial(self, speaker: str, text: str, ts: float, covered: int = 0) -> dict:
        p = {"speaker": speaker, "text": text, "ts": ts, "covered": covered}
        self.partials[speaker] = p
        return p

    def clear_partial(self, speaker: str, ts: float | None = None) -> bool:
        """Drop the speaker's partial (only if it belongs to utterance `ts`, when given)."""
        p = self.partials.get(speaker)
        if p is None or (ts is not None and p["ts"] != ts):
            return False
        del self.partials[speaker]
        return True

    def recent(self, seconds: float, include_partials: bool = False) -> str:
        cutoff = time.time() - seconds
        items = sorted((e for e in self.entries if e["ts"] >= cutoff), key=lambda e: e["ts"])
        lines = [f"[{e['speaker']}] {e['text']}" for e in items]
        if include_partials:  # still-being-transcribed speech: newest, marked, not yet final
            for p in sorted(self.partials.values(), key=lambda p: p["ts"]):
                if p["text"]:
                    lines.append(f"[{p['speaker']}] {p['text']} (still speaking, transcript may be incomplete)")
        return "\n".join(lines)

    def last(self, n: int) -> list[dict]:
        return sorted(self.entries, key=lambda e: e["ts"])[-n:]
