"""/status and /control/<action>, used by the menu-bar app (no network)."""
import pytest
from aiohttp.test_utils import TestClient, TestServer

from aside import screen, server
from aside.server import App
from aside.transcript import Transcript


@pytest.fixture
async def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "SESSIONS", tmp_path)
    monkeypatch.setattr(screen, "capture", lambda display: None)
    monkeypatch.setenv("ASIDE_TEST", "1")
    cfg = {"llm": {"model": "m", "effort": "low", "transcript_seconds": 60},
           "screen": {"capture_display": 1}, "server": {"port": 0}, "stt": {}, "audio": {}}
    app = App(cfg, Transcript())
    calls = []
    app.controls = {"show": lambda: calls.append("show"), "quit": lambda: calls.append("quit")}

    async def toggle():
        calls.append("toggle_overlay")
    app.controls["toggle_overlay"] = toggle
    c = TestClient(TestServer(app.make_web_app()))
    await c.start_server()
    c.calls = calls
    yield c
    await c.close()


async def test_status(client):
    r = await client.get("/status")
    assert r.status == 200
    d = await r.json()
    assert d["ok"] is True and d["stt_ready"] is False
    assert d["overlay"] is True and "today_usd" in d


async def test_control_needs_header(client):
    r = await client.post("/control/quit")
    assert r.status == 403
    assert client.calls == []


async def test_control_runs_sync_and_async_actions(client):
    for action in ("show", "toggle_overlay", "quit"):
        r = await client.post(f"/control/{action}", headers={"X-Aside": "1"})
        assert r.status == 200, action
    assert client.calls == ["show", "toggle_overlay", "quit"]


async def test_control_unknown_action(client):
    r = await client.post("/control/nope", headers={"X-Aside": "1"})
    assert r.status == 404
