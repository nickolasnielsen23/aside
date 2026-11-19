"""Claude streaming for Aside.

Interface (see SPEC.md):
    a = Assistant(cfg)
    async for kind, payload in a.answer(mode, transcript, image_jpeg, typed):
        kind == "delta" -> payload is a text chunk
        kind == "done"  -> payload is a usage dict (sent exactly once, last)
"""

from __future__ import annotations

import base64
import os
from pathlib import Path

import anthropic

ROOT = Path(__file__).resolve().parent.parent
PROMPT_PATH = ROOT / "prompts" / "system.md"
CONTEXT_PATH = ROOT / "context.md"   # per-session notes from the Context box, gitignored
PROFILE_DIR = ROOT / "profile"       # resume / about-me files (*.md, *.txt), gitignored

# USD per million tokens: (input, output, cache read). Cache writes bill at 1.25x input.
PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-sonnet-5": (2.00, 10.00, 0.20),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-opus-5": (5.00, 25.00, 0.50),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-fable-5-2": (8.00, 40.00, 0.20),
}

# Models that accept the server-side `fallbacks: "default"` form.
FALLBACK_MODELS = {"claude-sonnet-5-5", "claude-opus-5-5", "claude-opus-5",
                   "claude-fable-5-2", "claude-fable-5-1"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"

MEMORY = 6            # earlier answers sent along for follow-up context
MEMORY_CHARS = 900    # per earlier answer (the latest one is sent in full for DEEPER)


class Assistant:
    def __init__(self, cfg: dict):
        llm = cfg.get("llm", {})
        self.model = llm.get("model", "claude-sonnet-5-5")
        self.effort = llm.get("effort", "low")
        self.deeper_effort = llm.get("deeper_effort", "high")
        self.max_tokens = int(llm.get("max_tokens", 4000))
        self.thinking = llm.get("thinking", "adaptive")  # "adaptive" | "off"
        self._client: anthropic.AsyncAnthropic | None = None
        self._prompt = ""
        self._prompt_mtime = 0.0
        self._ctx = ""
        self._ctx_mtime = -1.0
        self._profile = ""
        self._profile_key: tuple = ()
        # Earlier answers this session: [{"mode", "typed", "text"}], oldest first.
        self._history: list[dict] = []

    def reset(self) -> None:
        self._history = []

    # -- user context (context.md) ------------------------------------------

    def get_context(self) -> str:
        try:
            mtime = CONTEXT_PATH.stat().st_mtime
            if mtime != self._ctx_mtime:
                self._ctx = CONTEXT_PATH.read_text(encoding="utf-8")
                self._ctx_mtime = mtime
        except OSError:
            self._ctx = ""
        return self._ctx

    def get_profile(self) -> str:
        """All profile/*.md and *.txt files, concatenated (re-read when any changes)."""
        try:
            files = sorted(p for p in PROFILE_DIR.iterdir()
                           if p.suffix.lower() in (".md", ".txt") and not p.name.startswith("."))
        except OSError:
            files = []
        key = tuple((f.name, f.stat().st_mtime) for f in files)
        if key != self._profile_key:
            parts = []
            for f in files:
                try:
                    parts.append(f.read_text(encoding="utf-8").strip())
                except OSError:
                    pass
            self._profile = "\n\n".join(p for p in parts if p)
            self._profile_key = key
        return self._profile

    def profile_files(self) -> list[str]:
        self.get_profile()
        return [name for name, _ in self._profile_key]

    def set_context(self, text: str) -> None:
        CONTEXT_PATH.write_text(text.strip() + ("\n" if text.strip() else ""), encoding="utf-8")
        self._ctx_mtime = -1.0

    # -- helpers -----------------------------------------------------------

    def _client_or_raise(self) -> anthropic.AsyncAnthropic:
        if self._client is None:
            try:
                self._client = anthropic.AsyncAnthropic(timeout=90.0, max_retries=2)
            except Exception as e:  # no credentials anywhere
                raise RuntimeError(
                    "No Claude API key found. Add ANTHROPIC_API_KEY=... to the .env file "
                    "in the Aside folder, then restart."
                ) from e
        return self._client

    def _system_prompt(self) -> str:
        # Re-read when the file changes so the prompt can be tuned without a restart.
        try:
            mtime = PROMPT_PATH.stat().st_mtime
            if mtime != self._prompt_mtime:
                self._prompt = PROMPT_PATH.read_text(encoding="utf-8")
                self._prompt_mtime = mtime
        except OSError:
            if not self._prompt:
                self._prompt = "You are a concise real-time assistant during a live call."
        return self._prompt

    def _system_blocks(self) -> list[dict]:
        blocks = [{"type": "text", "text": self._system_prompt()}]
        profile = self.get_profile().strip()
        if profile:
            # Stable across the whole session: its own cache breakpoint.
            blocks.append({"type": "text", "cache_control": {"type": "ephemeral"}, "text":
                           "ABOUT THE USER (their resume and background; the only source for "
                           "anything about their own experience):\n" + profile})
        ctx = self.get_context().strip()
        if ctx:
            blocks.append({"type": "text", "text":
                           "SESSION CONTEXT (background the user wrote for this call; use it "
                           "when relevant, never read it back to them):\n" + ctx})
        # Cache the stable prefix (prompt + context); short prefixes are simply not cached.
        blocks[-1]["cache_control"] = {"type": "ephemeral"}
        return blocks

    def _memory_text(self, mode: str) -> str:
        if not self._history:
            return ""
        lines = []
        last = len(self._history) - 1
        for i, h in enumerate(self._history):
            text = h["text"].strip()
            if not (mode == "deeper" and i == last) and len(text) > MEMORY_CHARS:
                text = text[:MEMORY_CHARS].rstrip() + " ..."
            label = h["mode"] + (f' - typed: "{h["typed"]}"' if h.get("typed") else "")
            lines.append(f"[{i + 1}] ({label})\n{text}")
        return ("YOUR EARLIER ANSWERS THIS SESSION (oldest first; the other person may be "
                "following up on these):\n\n" + "\n\n".join(lines))

    def _user_content(self, mode: str, transcript: str, image_jpeg: bytes | None,
                      typed: str | None) -> list[dict]:
        content: list[dict] = []
        if image_jpeg:
            content.append({
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/jpeg",
                    "data": base64.standard_b64encode(image_jpeg).decode("ascii"),
                },
            })
        parts = [f"MODE: {mode.upper()}"]
        if mode == "deeper":
            parts.append(f"Go deeper on your most recent answer ([{len(self._history)}] below).")
        memory = self._memory_text(mode)
        if memory:
            parts.append(memory)
        if typed:
            parts.append(f"TYPED QUESTION: {typed.strip()}")
        parts.append("TRANSCRIPT (oldest first):\n" + (transcript.strip() or "(no speech captured)"))
        if not image_jpeg and mode != "deeper":
            parts.append("(No screenshot this time.)")
        content.append({"type": "text", "text": "\n\n".join(parts)})
        return content

    def _cost(self, model: str, usage) -> float:
        p_in, p_out, p_cache = PRICES.get(model, PRICES.get(self.model, (2.0, 10.0, 0.1)))
        inp = getattr(usage, "input_tokens", 0) or 0
        out = getattr(usage, "output_tokens", 0) or 0
        cread = getattr(usage, "cache_read_input_tokens", 0) or 0
        cwrite = getattr(usage, "cache_creation_input_tokens", 0) or 0
        return (inp * p_in + out * p_out + cread * p_cache + cwrite * p_in * 1.25) / 1_000_000

    # -- main entry --------------------------------------------------------

    def _build_params(self, mode: str, messages: list[dict]) -> dict:
        """Request params shared by real answers and prewarm (everything except the messages)."""
        deeper = mode == "deeper"
        params: dict = {
            "model": self.model,
            "max_tokens": max(self.max_tokens, 8000) if deeper else self.max_tokens,
            "system": self._system_blocks(),
            "messages": messages,
        }
        if self.thinking == "off":
            # Sonnet 5.5 turns thinking off this way (only valid at effort <= high).
            params["thinking"] = {"type": "between_tools"}
            effort = self.deeper_effort if deeper else self.effort
            params["output_config"] = {"effort": "high" if effort in ("xhigh", "max") else effort}
        else:
            params["thinking"] = {"type": "adaptive"}
            params["output_config"] = {"effort": self.deeper_effort if deeper else self.effort}
            if self.model in FALLBACK_MODELS:
                params["betas"] = [FALLBACK_BETA]
                params["fallbacks"] = "default"
        return params

    def remember(self, mode: str, typed: str | None, text: str) -> None:
        """Commit an answer to follow-up memory (for answer(..., remember=False) callers)."""
        if text:
            self._history.append({"mode": mode, "typed": typed, "text": text})
            self._history = self._history[-MEMORY:]

    async def prewarm(self) -> dict:
        """Write the prompt cache without generating: max_tokens=0, non-streaming, same prefix
        (model, system blocks, thinking, effort, betas) as a real ask. Returns a usage dict."""
        client = self._client_or_raise()
        params = self._build_params("ask", [{"role": "user", "content": "warm-up"}])
        params["max_tokens"] = 0
        try:
            if "betas" in params:
                final = await client.beta.messages.create(**params)
            else:
                final = await client.messages.create(**params)
        except anthropic.AuthenticationError as e:
            raise RuntimeError("Claude rejected the API key. Check ANTHROPIC_API_KEY in .env.") from e
        except anthropic.APIConnectionError as e:
            raise RuntimeError("Can't reach the Claude API. Check your internet connection.") from e
        except anthropic.APIStatusError as e:
            raise RuntimeError(f"Claude API error {e.status_code}: {_msg(e)}") from e
        served_by = getattr(final, "model", None) or self.model
        return {
            "input_tokens": final.usage.input_tokens,
            "output_tokens": final.usage.output_tokens,
            "cache_read_tokens": getattr(final.usage, "cache_read_input_tokens", 0) or 0,
            "cache_write_tokens": getattr(final.usage, "cache_creation_input_tokens", 0) or 0,
            "cost_usd": round(self._cost(served_by, final.usage), 5),
            "model": served_by,
            "stop_reason": final.stop_reason or "",
        }

    async def answer(self, mode: str, transcript: str, image_jpeg: bytes | None,
                     typed: str | None = None, remember: bool = True):
        client = self._client_or_raise()

        if mode == "deeper" and not self._history:
            mode = "ask"  # nothing to go deeper on yet
        # Every request is a fresh single turn; follow-up context comes from the transcript
        # and the earlier-answers digest, so nothing has to be replayed.
        messages = [{"role": "user", "content": self._user_content(mode, transcript, image_jpeg, typed)}]
        params = self._build_params(mode, messages)

        try:
            if "betas" in params:
                stream_ctx = client.beta.messages.stream(**params)
            else:
                stream_ctx = client.messages.stream(**params)
            got_text = False
            full: list[str] = []
            async with stream_ctx as stream:
                async for text in stream.text_stream:
                    if text:
                        got_text = True
                        full.append(text)
                        yield ("delta", text)
                final = await stream.get_final_message()
        except TypeError as e:
            if "authentication" in str(e).lower():
                raise RuntimeError(
                    "No Claude API key found. Add ANTHROPIC_API_KEY=... to the .env file "
                    "in the Aside folder, then restart."
                ) from e
            raise
        except anthropic.AuthenticationError as e:
            raise RuntimeError("Claude rejected the API key. Check ANTHROPIC_API_KEY in .env.") from e
        except anthropic.PermissionDeniedError as e:
            raise RuntimeError(f"Claude API permission error: {_msg(e)}") from e
        except anthropic.RateLimitError as e:
            raise RuntimeError("Rate limited by the Claude API. Wait a few seconds and retry.") from e
        except anthropic.APIConnectionError as e:
            raise RuntimeError("Can't reach the Claude API. Check your internet connection.") from e
        except anthropic.APIStatusError as e:
            raise RuntimeError(f"Claude API error {e.status_code}: {_msg(e)}") from e

        stop = final.stop_reason or ""
        if stop == "refusal" and not got_text:
            yield ("delta", "_Claude declined to answer this one._")
        elif stop == "max_tokens":
            yield ("delta", "\n\n_(cut off: hit the max_tokens limit)_")

        if remember and stop != "refusal" and full:
            self.remember(mode, typed, "".join(full))

        served_by = getattr(final, "model", None) or self.model
        yield ("done", {
            "input_tokens": final.usage.input_tokens,
            "output_tokens": final.usage.output_tokens,
            "cost_usd": round(self._cost(served_by, final.usage), 5),
            "model": served_by,
            "stop_reason": stop,
        })


def _msg(e: Exception) -> str:
    body = getattr(e, "body", None)
    if isinstance(body, dict):
        err = body.get("error") or {}
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])
    return str(e)[:300]


# Allow `ASIDE_FAKE_LLM=1` for UI testing without spending credits.
if os.environ.get("ASIDE_FAKE_LLM"):
    import asyncio

    class Assistant(Assistant):  # type: ignore[no-redef]
        async def prewarm(self):
            return None  # never warm the cache in fake mode

        async def answer(self, mode, transcript, image_jpeg, typed=None, remember=True):
            demo = ("**Use Dittus–Boelter for turbulent internal flow.**\n\n"
                    "$$Nu = 0.023\\,Re^{0.8}\\,Pr^{n}$$\n\n"
                    "- $n = 0.4$ heating, $0.3$ cooling\n"
                    "- then $h = \\frac{Nu\\,k}{D}$\n"
                    f"- (fake answer, mode={mode}, image={'yes' if image_jpeg else 'no'})")
            for i in range(0, len(demo), 12):
                await asyncio.sleep(0.03)
                yield ("delta", demo[i:i + 12])
            if remember:
                self.remember(mode, typed, demo)
            yield ("done", {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0,
                            "model": "fake", "stop_reason": "end_turn"})
