import time
from collections import deque


class Transcript:
    def __init__(self, keep_seconds: float = 1800):
        self.keep = keep_seconds
        self.entries: deque = deque()

    def add(self, speaker: str, text: str, ts: float | None = None) -> dict:
        e = {"speaker": speaker, "text": text, "ts": ts if ts is not None else time.time()}
        self.entries.append(e)
        cutoff = time.time() - self.keep
        while self.entries and self.entries[0]["ts"] < cutoff:
            self.entries.popleft()
        return e

    def recent(self, seconds: float) -> str:
        cutoff = time.time() - seconds
        items = sorted((e for e in self.entries if e["ts"] >= cutoff), key=lambda e: e["ts"])
        return "\n".join(f"[{e['speaker']}] {e['text']}" for e in items)

    def last(self, n: int) -> list[dict]:
        return sorted(self.entries, key=lambda e: e["ts"])[-n:]
