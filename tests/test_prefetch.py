"""Prefetch-on-cue and cache warm-up orchestration in aside.server (no network)."""
import asyncio
import json

import pytest

from aside import screen, server
from aside.server import App
from aside.transcript import Transcript

Q = "what is the Nusselt number for pipe flow"


class StubAssistant:
    """Scripted assistant. `gate` (if set) holds the stream open after the first delta."""

    def __init__(self):
        self.calls = []        # (mode, typed, remember)
        self.remembered = []
        self.gate = None
        self.cancelled = 0
        self.prewarms = 0
        self.model = "m"; self.effort = "low"; self.thinking = "adaptive"

    def get_context(self): return ""
    def reset(self): pass
    def _system_blocks(self): return [{"text": "sys"}]
    def remember(self, mode, typed, text): self.remembered.append((mode, typed, text))

    async def prewarm(self):
        self.prewarms += 1
        return {"cost_usd": 0.01}

    async def answer(self, mode, transcript, image, typed=None, remember=True):
        self.calls.append((mode, typed, remember))
        try:
            yield ("delta", "Hello ")
            if self.gate is not None:
                await self.gate.wait()
            yield ("delta", "world")
            if remember:
                self.remember(mode, typed, "Hello world")
            yield ("done", {"input_tokens": 1, "output_tokens": 1, "cost_usd": 0.02,
                            "model": "m", "stop_reason": "end_turn"})
        except asyncio.CancelledError:
            self.cancelled += 1
            raise


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "SESSIONS", tmp_path)
    monkeypatch.setattr(screen, "capture", lambda display: None)
    monkeypatch.delenv("ASIDE_FAKE_COST", raising=False)
    cfg = {"llm": {"model": "m", "effort": "low", "transcript_seconds": 60},
           "screen": {"capture_display": 1}, "ui": {"prefetch_on_cue": True},
           "limits": {"daily_cap_usd": 0}, "stt": {}}
    a = App(cfg, Transcript())
    a.assistant = StubAssistant()
    a.sent = []

    async def bc(msg): a.sent.append(msg)
    a.broadcast = bc
    return a


async def them(app, text):
    await app.on_transcript(app.transcript.add("them", text))


async def settle_tasks():
    for _ in range(5):
        await asyncio.sleep(0)


def types(app):
    return [m["type"] for m in app.sent]


async def test_adopt_replays_buffer_then_streams_live(app):
    a = app.assistant
    a.gate = asyncio.Event()
    await them(app, Q)
    await settle_tasks()
    assert app.prefetch is not None and app.prefetch["buf"] == ["Hello "]
    assert "answer_start" not in types(app)          # hidden
    await app.trigger("ask")
    await settle_tasks()
    assert [m["text"] for m in app.sent if m["type"] == "answer_delta"] == ["Hello "]
    a.gate.set()
    await app.task
    deltas = [m["text"] for m in app.sent if m["type"] == "answer_delta"]
    assert deltas == ["Hello ", "world"]
    starts = [m for m in app.sent if m["type"] == "answer_start"]
    assert len(starts) == 1 and starts[0]["mode"] == "ask"
    end = [m for m in app.sent if m["type"] == "answer_end"][0]
    assert "ttft_s" in end["usage"]
    assert a.calls == [("ask", None, False)]          # only the prefetch hit the model
    assert a.remembered == [("ask", None, "Hello world")]   # recorded once
    assert app.session_cost == pytest.approx(0.02)    # counted once
    assert app.today_spend() == pytest.approx(0.02)
    assert app.last_answer["text"] == "Hello world"
    assert "Answer (ask)" in app.notes_path.read_text()


async def test_adopt_after_prefetch_finished(app):
    await them(app, Q)
    await asyncio.sleep(0.05)
    assert app.prefetch["finished"]
    await app.trigger("ask")
    await app.task
    assert [m["text"] for m in app.sent if m["type"] == "answer_delta"] == ["Hello world"]
    assert len(app.assistant.calls) == 1
    assert app.assistant.remembered == [("ask", None, "Hello world")]
    assert app.session_cost == pytest.approx(0.02)


async def test_new_them_entry_discards_and_ask_runs_normally(app):
    a = app.assistant
    a.gate = asyncio.Event()
    await them(app, Q)
    await settle_tasks()
    await them(app, "okay thanks")                    # not a question; stale the prefetch
    await settle_tasks()
    assert app.prefetch is None and a.cancelled == 1
    assert "prefetch discarded" in app.notes_path.read_text()
    a.gate.set()
    await app.trigger("ask")
    await app.task
    assert a.calls[-1] == ("ask", None, True)         # normal ask, remembers itself
    assert a.remembered == [("ask", None, "Hello world")]
    assert [m["text"] for m in app.sent if m["type"] == "answer_delta"] == ["Hello ", "world"]


async def test_me_entry_does_not_discard(app):
    await them(app, Q)
    await asyncio.sleep(0.05)
    await app.on_transcript(app.transcript.add("me", "good question"))
    assert app.prefetch is not None
    await app.trigger("ask")
    await app.task
    assert len(app.assistant.calls) == 1


async def test_stale_prefetch_not_adopted(app):
    await them(app, Q)
    await asyncio.sleep(0.05)
    app.prefetch["started"] -= 31
    await app.trigger("ask")
    await app.task
    assert [c[2] for c in app.assistant.calls] == [False, True]
    assert app.session_cost == pytest.approx(0.04)    # prefetch spend still counted
    assert "prefetch discarded" in app.notes_path.read_text()


async def test_other_modes_and_newer_cue_cancel(app):
    a = app.assistant
    a.gate = asyncio.Event()
    await them(app, Q)
    await settle_tasks()
    first = app.prefetch
    await them(app, "why does the boundary layer thicken downstream")
    await settle_tasks()
    assert app.prefetch is not first and a.cancelled == 1
    await app.trigger("screen")
    await settle_tasks()
    assert app.prefetch is None and a.cancelled == 2
    a.gate.set()
    await app.task


async def test_no_prefetch_when_off_auto_ask_streaming_or_capped(app):
    app.cfg["ui"]["prefetch_on_cue"] = False
    await them(app, Q)
    assert app.prefetch is None
    app.cfg["ui"]["prefetch_on_cue"] = True
    app.cfg["limits"]["daily_cap_usd"] = 0.01
    app.add_spend(0.5)
    await them(app, Q)
    assert app.prefetch is None
    app.cfg["limits"]["daily_cap_usd"] = 0
    app.task = asyncio.create_task(asyncio.sleep(1))
    await them(app, Q)
    assert app.prefetch is None
    app.task.cancel()
    app.cfg["ui"]["auto_ask"] = True
    app.task = None
    await them(app, Q)
    assert app.prefetch is None


async def test_settings_validation(app):
    v = app.validate_settings({"prefetch_on_cue": 1, "prewarm": True})
    assert v == {"prefetch_on_cue": True, "prewarm": True}
    sv = app.settings_values()
    assert sv["prefetch_on_cue"] is True and sv["prewarm"] is False


async def test_prewarm_once_gating_and_cost(app, monkeypatch):
    assert await app.prewarm_once() is None           # setting off
    app.cfg["llm"]["prewarm"] = True
    assert await app.prewarm_once() == {"cost_usd": 0.01}
    assert app.session_cost == pytest.approx(0.01) and app.today_spend() == pytest.approx(0.01)
    app.cfg["limits"]["daily_cap_usd"] = 0.005        # now over the cap
    assert await app.prewarm_once() is None
    app.cfg["limits"]["daily_cap_usd"] = 0
    monkeypatch.setenv("ASIDE_FAKE_LLM", "1")
    assert await app.prewarm_once() is None
    assert app.assistant.prewarms == 1


async def test_warm_loop_startup_change_and_keepalive(app, monkeypatch):
    app.cfg["llm"]["prewarm"] = True
    monkeypatch.setattr(server, "WARM_KEEPALIVE", 0.2)
    t = asyncio.create_task(app._warm_loop())
    await asyncio.sleep(0.05)
    assert app.assistant.prewarms == 1                # startup
    app.assistant.model = "other"; app._warm_kick.set()
    await asyncio.sleep(0.05)
    assert app.assistant.prewarms == 2                # prefix changed
    app._warm_kick.set(); await asyncio.sleep(0.05)
    assert app.assistant.prewarms == 2                # nothing changed, not idle long enough
    app.last_warm -= 1; app._warm_kick.set(); await asyncio.sleep(0.05)
    assert app.assistant.prewarms == 3                # idle keep-alive
    t.cancel()
