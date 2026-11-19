"""Apple streaming engine plumbing against a fake `aside-helper stt` (no Speech framework needed)."""
import asyncio
import sys
import textwrap

import pytest

from aside.apple_stt import AppleSTT, parse_line
from aside.audio import AudioManager
from aside.transcript import Transcript

FAKE = textwrap.dedent('''
    import json, sys
    def out(**m): sys.stdout.write(json.dumps(m) + "\\n"); sys.stdout.flush()
    out(type="ready")
    total = 0
    while True:
        b = sys.stdin.buffer.read1(4096)
        if not b: break
        total += len(b)
        if total >= 64000 and total - len(b) < 64000:   # after 2 s of audio
            out(type="volatile", text="what is", start=0.0, end=2.0)
            out(type="volatile", text="what is your name", start=0.0, end=2.0)
        if total >= 96000 and total - len(b) < 96000:
            out(type="final", text="What is your name?", start=0.0, end=3.0)
''')


def test_parse_line():
    assert parse_line('{"type":"ready"}') == {"type": "ready"}
    assert parse_line(b'{"type":"final","text":"hi","start":0,"end":1}')["text"] == "hi"
    assert parse_line("garbage") is None
    assert parse_line('{"type":"other"}') is None
    assert parse_line("") is None
    assert parse_line("[1]") is None


@pytest.fixture
def harness(tmp_path):
    script = tmp_path / "fake.py"
    script.write_text(FAKE)
    tr = Transcript()
    entries, partials, ready = [], [], []

    async def on_entry(e):
        entries.append(e)

    async def on_partial(sp, text, ts):
        partials.append((sp, text))

    a = AppleSTT({"stt": {}}, tr, on_entry, ready.append, on_partial=on_partial,
                 argv=[sys.executable, str(script)], sources=("them",))
    return a, tr, entries, partials, ready


def test_volatile_then_final(harness):
    a, tr, entries, partials, ready = harness

    async def go():
        a.start()
        for _ in range(100):
            if ready:
                break
            await asyncio.sleep(0.05)
        assert ready == [True]
        a.feed("them", b"\x00" * 64000)            # 2 s -> two volatiles
        for _ in range(100):
            if tr.partials.get("them", {}).get("text") == "what is your name":
                break
            await asyncio.sleep(0.05)
        assert tr.partials["them"]["text"] == "what is your name"
        assert partials[-1] == ("them", "what is your name")
        # still in progress: settle times out and the caller falls back to the volatile text
        assert await a.settle(0.1) is False
        assert "(still speaking" in tr.recent(60, include_partials=True)
        a.feed("them", b"\x00" * 32000)            # crosses 96000 -> final
        for _ in range(100):
            if entries:
                break
            await asyncio.sleep(0.05)
        assert entries[0]["text"] == "What is your name?" and entries[0]["speaker"] == "them"
        assert "them" not in tr.partials
        assert partials[-1] == ("them", "")        # UI line cleared
        assert await a.settle(0.1) is True
        await a.stop()

    asyncio.run(go())


def test_settle_waits_for_final(harness):
    a, tr, *_ = harness

    async def go():
        tr.set_partial("them", "hello", 1.0)
        asyncio.get_running_loop().call_later(0.1, tr.clear_partial, "them")
        assert await a.settle(0.5) is True

    asyncio.run(go())


def test_audiomanager_routes_to_apple_and_respects_pause(harness):
    a, tr, *_ = harness
    got = []
    a.feed = lambda source, data: got.append((source, len(data)))

    async def go():
        am = AudioManager({"audio": {}}, asyncio.Queue(), lambda s: None)
        am.apple = a
        am._feed("them", b"\x00" * 960)
        am.toggle("them")                           # paused: nothing flows
        am._feed("them", b"\x00" * 960)
        assert got == [("them", 960)]
        assert am.q.empty() and not am.pending     # whisper queue untouched
        tr.set_partial("them", "x", 1.0)
        am.toggle("them")
        am.toggle("them")                           # pause again -> partial dropped
        await asyncio.sleep(0.05)
        assert "them" not in tr.partials
        tr.set_partial("me", "y", 1.0)
        assert await am.settle() is False           # settle delegates to the apple engine

    asyncio.run(go())
