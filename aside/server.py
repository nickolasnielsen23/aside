"""aiohttp server: static UI + websocket protocol, answer orchestration."""
import asyncio
import json
import logging
import os
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path

from aiohttp import web, WSMsgType

from . import screen
from .audio import HELPER
from .config import SETTINGS_MAP, SETTINGS_PATH, apply_settings, load_settings
from .hotkeys import HOTKEY_LABELS

log = logging.getLogger("aside.server")
ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
SESSIONS = ROOT / "sessions"
MODELS = ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"]
EFFORTS = ["low", "medium", "high"]
THINKINGS = ["adaptive", "off"]
QUESTION_START = re.compile(
    r"^(what|why|how|when|where|which|who|whom|whose|can|could|would|should|is|are|do|does|did|will|"
    r"explain|walk me through|tell me about)\b", re.I)


def looks_like_question(text: str) -> bool:
    t = text.strip()
    if len(t.split()) < 4:
        return False
    return t.endswith("?") or bool(QUESTION_START.match(t))


def list_displays() -> list[dict]:
    try:
        if os.path.exists(HELPER):
            out = subprocess.run([HELPER, "displays"], capture_output=True, text=True, timeout=5).stdout
            return json.loads(out)
    except Exception:
        pass
    return []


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
        self.test = bool(os.environ.get("ASIDE_TEST"))
        self.last_start = 0.0
        self.displays = [] if self.test else list_displays()
        SESSIONS.mkdir(exist_ok=True)
        self.notes_path = SESSIONS / (datetime.now().strftime("%Y-%m-%d_%H%M") + ".md")
        self.spend_path = SESSIONS / "spend.json"
        self._note(f"# Aside session {datetime.now():%Y-%m-%d %H:%M}\n\n")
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
                "hotkeys": dict(HOTKEY_LABELS), "stt_ready": self.stt_ready,
                "muted": bool(self.audio and self.audio.muted())}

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
        who = "Me" if entry["speaker"] == "me" else "Them"
        self._note(f"{datetime.fromtimestamp(entry['ts']):%H:%M:%S} [{who}] {entry['text']}\n")
        await self.broadcast({"type": "transcript", **entry})
        if entry["speaker"] == "them" and looks_like_question(entry["text"]):
            await self.broadcast({"type": "question_cue", "text": entry["text"]})
            streaming = bool(self.task and not self.task.done())
            if (self.cfg.get("ui", {}).get("auto_ask") and not streaming
                    and time.monotonic() - self.last_start >= 10):
                await self.trigger("ask")

    async def on_partial(self, speaker: str, text: str, ts: float):
        """Live text of an utterance still in progress (text "" = discard); superseded by `transcript`."""
        await self.broadcast({"type": "transcript_partial", "speaker": speaker, "text": text, "ts": ts})

    # ---------- notes / spend / settings ----------
    def _note(self, text: str):
        try:
            with open(self.notes_path, "a", encoding="utf-8") as f:
                f.write(text)
        except Exception as e:
            log.warning("notes write failed: %s", e)

    def _spend(self) -> dict:
        try:
            d = json.loads(self.spend_path.read_text())
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def today_spend(self) -> float:
        return float(self._spend().get(datetime.now().strftime("%Y-%m-%d"), 0) or 0)

    def add_spend(self, usd: float):
        d = self._spend()
        k = datetime.now().strftime("%Y-%m-%d")
        d[k] = round(float(d.get(k, 0) or 0) + usd, 6)
        try:
            self.spend_path.write_text(json.dumps(d, indent=1))
        except Exception as e:
            log.warning("spend write failed: %s", e)

    def cost_msg(self) -> dict:
        return {"type": "session_cost", "cost_usd": self.session_cost, "today_usd": self.today_spend()}

    def settings_values(self) -> dict:
        c = self.cfg
        return {"model": c["llm"]["model"], "effort": c["llm"]["effort"],
                "thinking": c["llm"].get("thinking", "adaptive"),
                "transcript_seconds": int(c["llm"]["transcript_seconds"]),
                "daily_cap_usd": float(c.get("limits", {}).get("daily_cap_usd", 0) or 0),
                "auto_ask": bool(c.get("ui", {}).get("auto_ask", False)),
                "capture_display": int(c["screen"]["capture_display"])}

    def settings_msg(self) -> dict:
        disp = [d.get("index") for d in self.displays if d.get("index") is not None]
        cur = self.cfg["screen"]["capture_display"]
        if cur not in disp:
            disp.append(cur)
        names = {d.get("index"): f"{d.get('index')}: {d.get('name')} ({d.get('width')}x{d.get('height')})"
                 for d in self.displays}
        return {"type": "settings", "values": self.settings_values(),
                "options": {"model": MODELS, "effort": EFFORTS, "thinking": THINKINGS,
                            "transcript_seconds": {"min": 60, "max": 900},
                            "capture_display": [{"value": i, "label": names.get(i, str(i))} for i in sorted(disp)]}}

    def validate_settings(self, v: dict) -> dict:
        out = {}
        try:
            if v.get("model") in MODELS: out["model"] = v["model"]
            if v.get("effort") in EFFORTS: out["effort"] = v["effort"]
            if v.get("thinking") in THINKINGS: out["thinking"] = v["thinking"]
            if "transcript_seconds" in v:
                out["transcript_seconds"] = max(60, min(900, int(v["transcript_seconds"])))
            if "daily_cap_usd" in v:
                out["daily_cap_usd"] = max(0.0, round(float(v["daily_cap_usd"]), 2))
            if "auto_ask" in v: out["auto_ask"] = bool(v["auto_ask"])
            if "capture_display" in v:
                n = int(v["capture_display"])
                if n >= 1 and (not self.displays or any(d.get("index") == n for d in self.displays)):
                    out["capture_display"] = n
        except (TypeError, ValueError):
            pass
        return out

    async def set_settings(self, values: dict):
        ok = self.validate_settings(values if isinstance(values, dict) else {})
        if ok:
            apply_settings(self.cfg, ok)
            a = self.assistant
            if a is not None:
                for k in ("model", "effort", "thinking"):
                    if k in ok:
                        setattr(a, k, ok[k])
            saved = load_settings()
            saved.update(ok)
            try:
                tmp = SETTINGS_PATH.with_suffix(".tmp")
                tmp.write_text(json.dumps(saved, indent=1))
                os.replace(tmp, SETTINGS_PATH)
            except Exception as e:
                log.warning("settings write failed: %s", e)
        await self.broadcast(self.settings_msg())
        await self.broadcast(self.status_msg())
        await self.broadcast(self.cost_msg())

    async def toggle_mute(self):
        if self.audio:
            self.audio.set_paused(not self.audio.muted())
        await self.broadcast(self.status_msg())

    # ---------- answers ----------
    async def trigger(self, mode: str, typed: str | None = None):
        if self.task and not self.task.done():
            self.task.cancel()
        self.answer_id += 1
        self.task = asyncio.create_task(self._answer(self.answer_id, mode, typed))

    async def _answer(self, aid: int, mode: str, typed: str | None):
        rec = {"id": aid, "mode": mode, "typed": typed, "text": "", "usage": None, "error": None}
        self.last_answer = rec
        t0 = self.last_start = time.monotonic()
        ttft = None
        await self.broadcast({"type": "answer_start", "id": aid, "mode": mode, "typed": typed})
        try:
            cap = float(self.cfg.get("limits", {}).get("daily_cap_usd", 0) or 0)
            if cap > 0 and self.today_spend() >= cap:
                raise RuntimeError(f"Daily cap reached (${self.today_spend():.2f} of ${cap:.2f}). "
                                   "Raise it in Settings.")
            if self.assistant is None:
                raise RuntimeError(self.llm_error or "llm.py missing")
            loop = asyncio.get_running_loop()
            image = None
            shot = None
            if mode != "deeper":
                shot = loop.run_in_executor(
                    None, screen.capture, self.cfg["screen"]["capture_display"])
            settled = True
            if self.audio is not None:
                settled = await self.audio.settle(float(self.cfg.get("stt", {}).get("settle_timeout", 4.0)))  # finish transcribing the last thing said
                log.info("settle: %.2fs%s", time.monotonic() - t0, "" if settled else " (hit ceiling)")
            if shot is not None:
                image = await shot
            tr = self.transcript.recent(self.cfg["llm"]["transcript_seconds"], include_partials=not settled)
            async for kind, payload in self.assistant.answer(mode, tr, image, typed):
                if kind == "delta":
                    if ttft is None:
                        ttft = time.monotonic() - t0
                    rec["text"] += payload
                    await self.broadcast({"type": "answer_delta", "id": aid, "text": payload})
                elif kind == "done":
                    payload["ttft_s"] = round(ttft if ttft is not None else time.monotonic() - t0, 2)
                    payload["elapsed_s"] = round(time.monotonic() - t0, 2)
                    rec["usage"] = payload
                    if os.environ.get("ASIDE_FAKE_COST"):
                        payload["cost_usd"] = float(os.environ["ASIDE_FAKE_COST"])
                    cost = float(payload.get("cost_usd", 0) or 0)
                    self.session_cost += cost
                    self.add_spend(cost)
                    self._note_answer(rec, cost)
                    await self.broadcast({"type": "answer_end", "id": aid, "usage": payload})
                    await self.broadcast(self.cost_msg())
        except asyncio.CancelledError:
            raise
        except Exception as e:
            msg = str(e) or type(e).__name__
            log.error("answer failed: %s", msg)
            rec["error"] = msg
            await self.broadcast({"type": "answer_error", "id": aid, "message": msg})

    def _note_answer(self, rec: dict, cost: float):
        q = f"**Question:** {rec['typed']}\n\n" if rec.get("typed") else ""
        self._note(f"\n---\n### {datetime.now():%H:%M:%S} Answer ({rec['mode']})\n\n{q}"
                   f"{rec['text']}\n\n_cost: ${cost:.4f}_\n\n---\n\n")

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
        elif action == "mute":
            await self.toggle_mute()
        elif action.startswith("ui_"):
            # Pure UI actions (scroll / flip answers) are handled by the page.
            await self.broadcast({"type": "ui", "action": action[3:]})
        elif action in ("ask", "screen", "deeper"):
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
        for p in list(self.transcript.partials.values()):
            await ws.send_str(json.dumps({"type": "transcript_partial", "speaker": p["speaker"],
                                          "text": p["text"], "ts": p["ts"]}))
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
        await ws.send_str(json.dumps(self.settings_msg()))
        await ws.send_str(json.dumps(self.cost_msg()))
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
                elif t == "set_settings":
                    await self.set_settings(d.get("values"))
                elif t == "debug_transcript" and self.test and d.get("speaker") in ("them", "me") \
                        and str(d.get("text", "")).strip():
                    await self.on_transcript(self.transcript.add(d["speaker"], str(d["text"]).strip()))
                elif t == "set_context" and self.assistant is not None:
                    self.assistant.set_context(str(d.get("text", ""))[:200_000])
                    await self.broadcast({"type": "context", "text": self.get_context()})
        finally:
            self.clients.discard(ws)
        return ws

    async def notes(self, request):
        try:
            body = self.notes_path.read_text(encoding="utf-8")
        except Exception:
            body = ""
        return web.Response(text=body, content_type="text/markdown", charset="utf-8", headers={
            "Content-Disposition": f'attachment; filename="aside-{self.notes_path.stem}.md"'})

    def make_web_app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/", self.index)
        app.router.add_get("/ws", self.ws)
        app.router.add_get("/notes", self.notes)
        if STATIC.exists():
            app.router.add_static("/static", STATIC)
        return app
