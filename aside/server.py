"""aiohttp server: static UI + websocket protocol, answer orchestration."""
import asyncio
import json
import logging
import os
from pathlib import Path

from aiohttp import web, WSMsgType

from . import screen
from .hotkeys import HOTKEY_LABELS

log = logging.getLogger("aside.server")
ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
PLACEHOLDER = ("<!doctype html><title>Aside</title><body style='font:16px system-ui;padding:2em'>"
               "<h1>Aside</h1><p>static/index.html not found yet.</p>")


class App:
    def __init__(self, cfg: dict, transcript, audio=None):
        self.cfg = cfg
        self.transcript = transcript
        self.audio = audio
        self.clients: set[web.WebSocketResponse] = set()
        self.stt_ready = False
        self.listening = {"them": False, "me": False}
        self.answer_id = 0
        self.task: asyncio.Task | None = None
        self.session_cost = 0.0
        self.last_answer: dict | None = None  # {id, mode, typed, text, usage|error}
        self.assistant = None
        self.llm_error: str | None = None
        try:
            from aside.llm import Assistant  # lazy/defensive
            self.assistant = Assistant(cfg)
        except Exception as e:
            self.llm_error = f"llm.py unavailable: {type(e).__name__}: {e}"
            log.warning(self.llm_error)

    # ---------- broadcast ----------
    def status_msg(self) -> dict:
        return {"type": "status", "listening": dict(self.listening), "model": self.cfg["llm"]["model"],
                "capture_display": self.cfg["screen"]["capture_display"],
                "hotkeys": dict(HOTKEY_LABELS), "stt_ready": self.stt_ready}

    async def broadcast(self, msg: dict):
        data = json.dumps(msg)
        for ws in list(self.clients):
            try:
                await ws.send_str(data)
            except Exception:
                self.clients.discard(ws)

    def set_listening(self, listening: dict):
        self.listening = dict(listening)
        asyncio.create_task(self.broadcast(self.status_msg()))

    def set_stt_ready(self, ready: bool):
        self.stt_ready = ready
        asyncio.create_task(self.broadcast(self.status_msg()))

    def get_context(self) -> str:
        if self.assistant is None or not hasattr(self.assistant, "get_context"):
            return ""
        return self.assistant.get_context()

    async def on_transcript(self, entry: dict):
        await self.broadcast({"type": "transcript", **entry})

    # ---------- answers ----------
    async def trigger(self, mode: str, typed: str | None = None):
        if self.task and not self.task.done():
            self.task.cancel()
        self.answer_id += 1
        self.task = asyncio.create_task(self._answer(self.answer_id, mode, typed))

    async def _answer(self, aid: int, mode: str, typed: str | None):
        rec = {"id": aid, "mode": mode, "typed": typed, "text": "", "usage": None, "error": None}
        self.last_answer = rec
        await self.broadcast({"type": "answer_start", "id": aid, "mode": mode, "typed": typed})
        try:
            if self.assistant is None:
                raise RuntimeError(self.llm_error or "llm.py missing")
            loop = asyncio.get_running_loop()
            image = None
            shot = None
            if mode != "deeper":
                shot = loop.run_in_executor(
                    None, screen.capture, self.cfg["screen"]["capture_display"])
            if self.audio is not None:
                await self.audio.settle()  # finish transcribing the last thing said
            if shot is not None:
                image = await shot
            tr = self.transcript.recent(self.cfg["llm"]["transcript_seconds"])
            async for kind, payload in self.assistant.answer(mode, tr, image, typed):
                if kind == "delta":
                    rec["text"] += payload
                    await self.broadcast({"type": "answer_delta", "id": aid, "text": payload})
                elif kind == "done":
                    rec["usage"] = payload
                    self.session_cost += float(payload.get("cost_usd", 0) or 0)
                    await self.broadcast({"type": "answer_end", "id": aid, "usage": payload})
                    await self.broadcast({"type": "session_cost", "cost_usd": self.session_cost})
        except asyncio.CancelledError:
            raise
        except Exception as e:
            msg = str(e) or type(e).__name__
            log.error("answer failed: %s", msg)
            rec["error"] = msg
            await self.broadcast({"type": "answer_error", "id": aid, "message": msg})

    async def clear(self):
        if self.task and not self.task.done():
            self.task.cancel()
        if self.assistant:
            try:
                self.assistant.reset()
            except Exception as e:
                log.warning("assistant.reset failed: %s", e)
        self.last_answer = None
        await self.broadcast({"type": "clear"})

    async def hotkey(self, action: str):
        if action == "clear":
            await self.clear()
        else:
            await self.trigger(action)

    # ---------- http ----------
    async def index(self, request):
        p = STATIC / "index.html"
        if p.exists():
            return web.FileResponse(p, headers={"Cache-Control": "no-store"})
        return web.Response(text=PLACEHOLDER, content_type="text/html")

    async def ws(self, request):
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        await ws.send_str(json.dumps(self.status_msg()))
        for e in self.transcript.last(50):
            await ws.send_str(json.dumps({"type": "transcript", **e}))
        la = self.last_answer
        if la:
            await ws.send_str(json.dumps({"type": "answer_start", "id": la["id"], "mode": la["mode"],
                                          "typed": la["typed"]}))
            if la["text"]:
                await ws.send_str(json.dumps({"type": "answer_delta", "id": la["id"], "text": la["text"]}))
            if la["usage"]:
                await ws.send_str(json.dumps({"type": "answer_end", "id": la["id"], "usage": la["usage"]}))
            if la["error"]:
                await ws.send_str(json.dumps({"type": "answer_error", "id": la["id"], "message": la["error"]}))
        await ws.send_str(json.dumps({"type": "session_cost", "cost_usd": self.session_cost}))
        await ws.send_str(json.dumps({"type": "context", "text": self.get_context()}))
        self.clients.add(ws)
        try:
            async for m in ws:
                if m.type != WSMsgType.TEXT:
                    continue
                try:
                    d = json.loads(m.data)
                except ValueError:
                    continue
                t = d.get("type")
                if t == "trigger" and d.get("mode") in ("ask", "screen", "deeper"):
                    await self.trigger(d["mode"])
                elif t == "typed" and str(d.get("text", "")).strip():
                    await self.trigger("typed", str(d["text"]).strip())
                elif t == "clear":
                    await self.clear()
                elif t == "toggle" and self.audio:
                    self.audio.toggle(d.get("source"))
                elif t == "set_context" and self.assistant is not None:
                    self.assistant.set_context(str(d.get("text", ""))[:200_000])
                    await self.broadcast({"type": "context", "text": self.get_context()})
        finally:
            self.clients.discard(ws)
        return ws

    def make_web_app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/", self.index)
        app.router.add_get("/ws", self.ws)
        if STATIC.exists():
            app.router.add_static("/static", STATIC)
        return app
