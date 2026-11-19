import numpy as np
import pytest

from aside import audio
from aside.audio import FRAME_BYTES, FRAME_MS, RATE, Segmenter


def tone(ms, freq=300.0, amp=0.5, start=0):
    n = RATE * ms // 1000
    t = (np.arange(n) + start) / RATE
    return (amp * 32767 * np.sin(2 * np.pi * freq * t)).astype(np.int16).tobytes()


def silence(ms):
    return b"\x00\x00" * (RATE * ms // 1000)


def feed_chunks(seg, data, chunk=1600):
    out = []
    for i in range(0, len(data), chunk):
        out += seg.feed(data[i:i + chunk])
    return out


def test_tone_is_detected_as_speech():
    seg = Segmenter(2)
    out = feed_chunks(seg, silence(300) + tone(1000) + silence(1000))
    assert len(out) == 1


def test_utterance_boundary_after_700ms_silence():
    seg = Segmenter(2)
    # 600 ms of silence is shorter than END_SILENCE (~690 ms): still one utterance
    out = feed_chunks(seg, tone(600) + silence(600) + tone(600) + silence(1000))
    assert len(out) == 1
    # 900 ms gap: two utterances
    seg = Segmenter(2)
    out = feed_chunks(seg, tone(600) + silence(900) + tone(600) + silence(1000))
    assert len(out) == 2
    for pcm, ts in out:
        assert len(pcm) % 2 == 0
        assert ts > 0


def test_no_utterance_emitted_until_silence_elapses():
    seg = Segmenter(2)
    assert feed_chunks(seg, tone(1000) + silence(300)) == []
    assert len(feed_chunks(seg, silence(600))) == 1


def test_trailing_silence_trimmed():
    seg = Segmenter(2)
    (pcm, _), = feed_chunks(seg, tone(1000) + silence(1500))
    assert len(pcm) // 2 / RATE < 1.3  # ~1 s speech + preroll, not the 0.7 s tail


def test_short_blips_filtered():
    seg = Segmenter(2)
    assert feed_chunks(seg, silence(300) + tone(150) + silence(1000)) == []
    assert not seg.active


def test_just_above_min_speech_kept():
    seg = Segmenter(2)
    ms = (audio.MIN_SPEECH_FRAMES + 3) * FRAME_MS
    assert len(feed_chunks(seg, tone(ms) + silence(1000))) == 1


def test_partial_frames_buffered():
    seg = Segmenter(2)
    data = tone(1000) + silence(1000)
    out = []
    for i in range(0, len(data), 333):  # not a frame multiple, odd-ish
        out += seg.feed(data[i:i + 333])
    assert len(out) == 1


def test_long_utterance_splits_without_losing_samples():
    seg = Segmenter(2)
    # 20 s of continuous speech-like signal, quiet dip (low amplitude, still speech-ish) at 13.5 s
    data = tone(13000) + tone(300, amp=0.002, start=0) + tone(6700)
    # the quiet 300 ms is below VAD threshold; use a tiny gap shorter than END_SILENCE
    out = feed_chunks(seg, data)
    assert len(out) >= 1  # split fired at >15 s
    out += seg.flush() or []
    # feed trailing silence to close
    out += feed_chunks(seg, silence(1000))
    total = sum(len(p) for p, _ in out)
    # everything fed except the leading preroll nothing and trailing silence trimmed
    assert total <= len(data)
    assert total >= len(data) - 2 * FRAME_BYTES * 2
    # no chunk may exceed the max utterance length
    for p, _ in out:
        assert len(p) <= (audio.MAX_UTT_FRAMES + 1) * FRAME_BYTES


def test_split_cuts_at_quietest_frame_and_is_lossless():
    seg = Segmenter(2)
    seg.active = True
    frames = [np.full(FRAME_BYTES // 2, 1000, dtype=np.int16).tobytes() for _ in range(audio.MAX_UTT_FRAMES)]
    q = audio.MAX_UTT_FRAMES - 20
    frames[q] = np.full(FRAME_BYTES // 2, 3, dtype=np.int16).tobytes()  # quietest, inside the window
    seg.frames = list(frames)
    seg.start_ts = 1000.0
    out = []
    seg._split_quietest(out)
    (head, ts), = out
    assert ts == 1000.0
    assert len(head) == (q + 1) * FRAME_BYTES
    assert head + b"".join(seg.frames) == b"".join(frames)  # no sample lost or duplicated
    assert seg.active and len(seg.frames) == audio.MAX_UTT_FRAMES - q - 1
    assert seg.start_ts == pytest.approx(1000.0 + (q + 1) * FRAME_MS / 1000)


def test_flush_closes_in_progress_utterance():
    seg = Segmenter(2)
    assert feed_chunks(seg, silence(200) + tone(1000)) == []
    out = seg.flush()
    assert len(out) == 1 and len(out[0][0]) > 0
    assert not seg.active
    assert seg.flush() == []


def test_flush_drops_too_short():
    seg = Segmenter(2)
    feed_chunks(seg, tone(150))
    assert seg.flush() == []


def test_reset_clears_state():
    seg = Segmenter(2)
    feed_chunks(seg, tone(500))
    seg.reset()
    assert not seg.active and seg.buf == b"" and seg.frames == []
