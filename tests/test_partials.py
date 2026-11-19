"""Live partial transcription: snapshot cuts, partial reuse as final, no duplicates, ceiling fallback."""
import asyncio

import numpy as np
import pytest

from aside.audio import FRAME_BYTES, RATE, AudioManager, Segmenter
from aside.stt import STT
from aside.transcript import Transcript


def tone(ms, freq=300.0, amp=0.5):
    n = RATE * ms // 1000
    t = np.arange(n) / RATE
    return (amp * 32767 * np.sin(2 * np.pi * freq * t)).astype(np.int16).tobytes()


def silence(ms):
    return b"\x00\x00" * (RATE * ms // 1000)


def feed(seg_or_audio, data, source=None):
    for i in range(0, len(data), FRAME_BYTES):
        if source:
            seg_or_audio._feed(source, data[i:i + FRAME_BYTES])
        else:
            seg_or_audio.feed(data[i:i + FRAME_BYTES])


# ---------- Segmenter.snapshot ----------
def test_snapshot_none_when_idle_or_short():
    seg = Segmenter(2)
    assert seg.snapshot() is None
    feed(seg, tone(150))
    assert seg.snapshot() is None  # below MIN_SPEECH_FRAMES


def test_snapshot_cuts_before_trailing_silence_like_final():
    seg = Segmenter(2)
    feed(seg, tone(2000) + silence(400))
    pcm, ts, cut, sil = seg.snapshot()
    assert sil > 0 and len(pcm) == cut * FRAME_BYTES
    out = seg.feed(silence(600))
    assert len(out) == 1
    final_pcm, final_ts = out[0]
    assert final_ts == ts and final_pcm == pcm  # identical audio -> identical transcription


def test_snapshot_mid_speech_cuts_inside_window():
    seg = Segmenter(2)
    feed(seg, tone(2000))
    pcm, ts, cut, sil = seg.snapshot()
    assert sil == 0 and len(seg.frames) - 12 < cut <= len(seg.frames)
    assert seg.active  # snapshot doesn't consume anything


# ---------- Transcript ----------
def test_transcript_partials_and_recent():
    tr = Transcript()
    tr.add("them", "hello there")
    tr.set_partial("them", "how would you design", 123.0, 1000)
    assert tr.recent(60) == "[them] hello there"
    last = tr.recent(60, include_partials=True).splitlines()[-1]
    assert last.startswith("[them] how would you design") and "still speaking" in last
    assert not tr.clear_partial("them", 999.0)       # different utterance: kept
    assert "them" in tr.partials
    assert tr.clear_partial("them", 123.0) and not tr.partials
    assert len(tr.entries) == 1                      # partials never leak into history


# ---------- STT + AudioManager with a fake whisper ----------
class FakeSTT(STT):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.calls = []

    def _transcribe(self, audio):
        self.calls.append(len(audio) / RATE)
        return f"text{len(self.calls)}", 0.0


def make(partials=True):
    cfg = {"stt": {"model": "x", "partials": partials}, "audio": {"mic": False}}
    q: asyncio.Queue = asyncio.Queue()
    tr = Transcript()
    audio = AudioManager(cfg, q, lambda l: None)
    entries, shown = [], []

    async def on_entry(e): entries.append(e)
    async def on_partial(sp, t, ts): shown.append((sp, t, ts))

    s = FakeSTT(cfg, q, tr, on_entry, lambda r: None, on_partial=on_partial, audio=audio)
    return s, audio, tr, entries, shown


@pytest.mark.asyncio
async def test_partial_reused_as_final_when_it_covers_everything():
    s, audio, tr, entries, shown = make()
    feed(audio, tone(2500) + silence(400), "them")
    await s._partial_tick()
    assert [c for c in s.calls] == [pytest.approx(2.5, abs=0.25)]
    assert shown and shown[-1][1] == "text1" and tr.partials["them"]["text"] == "text1"
    ts = tr.partials["them"]["ts"]
    task = asyncio.create_task(s.run())
    await asyncio.sleep(0.05)
    s.calls.clear()  # drop the warm-up call
    assert await audio.settle()
    task.cancel()
    assert s.calls == []                       # no second whisper pass
    assert [e["text"] for e in entries] == ["text1"] and entries[0]["ts"] == ts
    assert not tr.partials                     # superseded, not duplicated
    assert len(tr.entries) == 1


@pytest.mark.asyncio
async def test_uncovered_audio_triggers_full_retranscription():
    s, audio, tr, entries, shown = make()
    feed(audio, tone(2000) + silence(400), "them")
    await s._partial_tick()
    feed(audio, tone(900), "them")             # speaker continued after the partial
    task = asyncio.create_task(s.run())
    await asyncio.sleep(0.05)
    s.calls.clear()
    assert await audio.settle()
    task.cancel()
    assert len(s.calls) == 1 and s.calls[0] > 2.5   # whole utterance again
    assert len(entries) == 1 and not tr.partials


@pytest.mark.asyncio
async def test_no_partial_while_busy_or_queued_or_disabled():
    s, audio, tr, entries, shown = make()
    feed(audio, tone(2500) + silence(400), "them")
    await s._lock.acquire()
    await s._partial_tick()
    assert not s.calls                          # whisper busy: partials never queue
    s._lock.release()
    audio.pending.add(("them", 1.0))
    await s._partial_tick()
    assert not s.calls                          # a final is waiting
    audio.pending.clear()
    s.partials_enabled = False
    s2, audio2, *_ = make(partials=False)
    assert not s2.partials_enabled


@pytest.mark.asyncio
async def test_short_utterance_gets_no_partial():
    s, audio, tr, entries, shown = make()
    feed(audio, tone(1000) + silence(100), "them")
    await s._partial_tick()
    assert not s.calls and not shown


@pytest.mark.asyncio
async def test_partial_cadence_needs_new_audio():
    s, audio, tr, entries, shown = make()
    feed(audio, tone(2000) + silence(400), "them")
    await s._partial_tick()
    await s._partial_tick()                     # nothing new yet
    assert len(s.calls) == 1
    feed(audio, tone(1500) + silence(400), "them")
    await s._partial_tick()
    assert len(s.calls) == 2 and shown[-1][1] == "text2"


@pytest.mark.asyncio
async def test_stale_partial_cleared_and_broadcast_empty():
    s, audio, tr, entries, shown = make()
    feed(audio, tone(2500) + silence(400), "them")
    await s._partial_tick()
    assert tr.partials
    audio.toggle("them")                        # mute/reset: utterance vanishes
    await s._partial_tick()
    assert not tr.partials and shown[-1][1] == ""


@pytest.mark.asyncio
async def test_settle_ceiling_returns_false(monkeypatch):
    s, audio, tr, entries, shown = make()
    feed(audio, tone(1000) + silence(100), "them")   # queued but no worker running
    assert await audio.settle(timeout=0.05) is False


@pytest.mark.asyncio
async def test_unbroken_speech_gets_a_partial_after_step():
    s, audio, tr, entries, shown = make()
    feed(audio, tone(2000), "them")
    await s._partial_tick()
    assert not s.calls                          # no pause and not enough unbroken speech yet
    feed(audio, tone(1300), "them")
    await s._partial_tick()
    assert len(s.calls) == 1
