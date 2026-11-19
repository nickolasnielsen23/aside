from types import SimpleNamespace

import anthropic
try:
    import httpx
except ImportError:  # newer anthropic SDKs vendor it as httpx2
    import httpx2 as httpx
import pytest

from aside import llm
from aside.llm import Assistant, MEMORY, MEMORY_CHARS


class FakeStream:
    def __init__(self, chunks, final, exc=None):
        self.chunks, self.final, self.exc = chunks, final, exc

    async def __aenter__(self):
        if self.exc:
            raise self.exc
        return self

    async def __aexit__(self, *a):
        return False

    @property
    def text_stream(self):
        async def gen():
            for c in self.chunks:
                yield c
        return gen()

    async def get_final_message(self):
        return self.final


def final_msg(stop="end_turn", model="claude-sonnet-5-5", **usage):
    u = dict(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0,
             cache_creation_input_tokens=0)
    u.update(usage)
    return SimpleNamespace(stop_reason=stop, model=model, usage=SimpleNamespace(**u))


class FakeClient:
    def __init__(self, chunks=("Hello ", "world"), final=None, exc=None):
        self.calls = []  # (api, params)
        self.chunks, self.final, self.exc = list(chunks), final or final_msg(), exc
        self.messages = SimpleNamespace(stream=self._mk("messages"), create=self._mkc("messages"))
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._mk("beta"),
                                                             create=self._mkc("beta")))
        self.creates = []  # (api, params) for non-streaming requests

    def _mkc(self, api):
        async def create(**params):
            self.creates.append((api, params))
            return final_msg(stop="max_tokens", input_tokens=5, output_tokens=0,
                             cache_creation_input_tokens=3000)
        return create

    def _mk(self, api):
        def stream(**params):
            self.calls.append((api, params))
            return FakeStream(self.chunks, self.final, self.exc)
        return stream


@pytest.fixture
def env(tmp_path, monkeypatch):
    prof = tmp_path / "profile"
    prof.mkdir()
    monkeypatch.setattr(llm, "PROFILE_DIR", prof)
    monkeypatch.setattr(llm, "CONTEXT_PATH", tmp_path / "context.md")
    monkeypatch.setattr(llm, "PROMPT_PATH", tmp_path / "system.md")
    (tmp_path / "system.md").write_text("PROMPT TEXT", encoding="utf-8")
    return tmp_path


def make(env, client=None, **llm_cfg):
    a = Assistant({"llm": llm_cfg})
    a._client = client or FakeClient()
    return a


async def run(a, mode="ask", transcript="[them] hi", image=None, typed=None):
    kinds, text, done = [], "", None
    async for k, p in a.answer(mode, transcript, image, typed):
        kinds.append(k)
        if k == "delta":
            text += p
        else:
            done = p
    return kinds, text, done


async def test_stream_yields_deltas_then_one_done(env):
    kinds, text, done = await run(make(env))
    assert kinds == ["delta", "delta", "done"]
    assert text == "Hello world"
    assert done == {"input_tokens": 1000, "output_tokens": 200, "cost_usd": 0.004,
                    "model": "claude-sonnet-5-5", "stop_reason": "end_turn"}


async def test_system_blocks_prompt_profile_context(env):
    (env / "profile" / "resume.md").write_text("I built rockets", encoding="utf-8")
    (env / "profile" / "b.txt").write_text("Second file", encoding="utf-8")
    (env / "profile" / ".hidden.md").write_text("NOPE", encoding="utf-8")
    (env / "profile" / "x.pdf").write_text("NOPE", encoding="utf-8")
    (env / "context.md").write_text("Interview at Acme\n", encoding="utf-8")
    c = FakeClient()
    await run(make(env, c))
    sysb = c.calls[0][1]["system"]
    assert len(sysb) == 3
    assert sysb[0] == {"type": "text", "text": "PROMPT TEXT"}
    assert "I built rockets" in sysb[1]["text"] and "Second file" in sysb[1]["text"]
    assert "NOPE" not in sysb[1]["text"]
    assert sysb[1]["cache_control"] == {"type": "ephemeral"}
    assert sysb[2]["text"].endswith("Interview at Acme")
    assert sysb[2]["cache_control"] == {"type": "ephemeral"}


async def test_system_blocks_minimal_cached_prompt_only(env):
    c = FakeClient()
    await run(make(env, c))
    sysb = c.calls[0][1]["system"]
    assert len(sysb) == 1 and sysb[0]["cache_control"] == {"type": "ephemeral"}


async def test_prompt_fallback_when_missing(env):
    (env / "system.md").unlink()
    c = FakeClient()
    await run(make(env, c))
    assert "concise" in c.calls[0][1]["system"][0]["text"]


def test_context_and_profile_reload_on_change(env):
    import os
    a = make(env)
    assert a.get_context() == "" and a.get_profile() == ""
    a.set_context("  notes here  ")
    assert a.get_context() == "notes here\n"
    f = env / "profile" / "r.md"
    f.write_text("v1", encoding="utf-8")
    assert a.get_profile() == "v1" and a.profile_files() == ["r.md"]
    f.write_text("v2", encoding="utf-8")
    os.utime(f, (1, 12345))
    assert a.get_profile() == "v2"
    a.set_context("")
    assert a.get_context() == ""


async def test_user_content_image_transcript_and_modes(env):
    c = FakeClient()
    a = make(env, c)
    await run(a, "screen", "[them] q", image=b"\xff\xd8jpg", typed=None)
    content = c.calls[0][1]["messages"][0]["content"]
    assert content[0]["type"] == "image" and content[0]["source"]["media_type"] == "image/jpeg"
    text = content[1]["text"]
    assert "MODE: SCREEN" in text and "[them] q" in text
    assert "No screenshot" not in text

    await run(a, "ask", "", image=None, typed="why?")
    text = c.calls[1][1]["messages"][0]["content"][0]["text"]
    assert "(no speech captured)" in text and "TYPED QUESTION: why?" in text
    assert "(No screenshot this time.)" in text


async def test_memory_digest_last_six_and_truncation(env):
    c = FakeClient()
    a = make(env, c)
    for i in range(8):
        c.chunks = [f"answer{i} " + "x" * 1500]
        await run(a, "ask", "t", typed=f"q{i}")
    assert len(a._history) == MEMORY
    await run(a, "ask", "t")
    text = c.calls[-1][1]["messages"][0]["content"][0]["text"]
    assert "YOUR EARLIER ANSWERS" in text
    assert "answer2 " in text and "answer7 " in text
    assert "answer0" not in text and "answer1 " not in text
    assert text.count(" ...") == MEMORY
    assert 'typed: "q7"' in text
    assert "x" * (MEMORY_CHARS + 50) not in text


async def test_first_request_has_no_memory(env):
    c = FakeClient()
    await run(make(env, c))
    assert "EARLIER ANSWERS" not in c.calls[0][1]["messages"][0]["content"][0]["text"]


async def test_deeper_sends_full_last_answer_and_high_effort(env):
    c = FakeClient()
    a = make(env, c, effort="medium", deeper_effort="high", max_tokens=4000)
    long = "L" * 2000
    c.chunks = [long]
    await run(a, "ask")
    await run(a, "deeper")
    api, p = c.calls[1]
    text = p["messages"][0]["content"][0]["text"]
    assert long in text and "MODE: DEEPER" in text
    assert "Go deeper on your most recent answer ([1] below)" in text
    assert p["output_config"] == {"effort": "high"}
    assert p["max_tokens"] == 8000
    assert c.calls[0][1]["output_config"] == {"effort": "medium"}
    assert c.calls[0][1]["max_tokens"] == 4000


async def test_deeper_only_latest_untruncated(env):
    c = FakeClient()
    a = make(env, c)
    c.chunks = ["A" * 2000]
    await run(a, "ask")
    c.chunks = ["B" * 2000]
    await run(a, "ask")
    await run(a, "deeper")
    text = c.calls[-1][1]["messages"][0]["content"][0]["text"]
    assert "B" * 2000 in text and "A" * 2000 not in text


async def test_deeper_without_history_becomes_ask(env):
    c = FakeClient()
    await run(make(env, c), "deeper")
    assert "MODE: ASK" in c.calls[0][1]["messages"][0]["content"][0]["text"]
    assert c.calls[0][1]["output_config"] == {"effort": "low"}


async def test_adaptive_thinking_uses_beta_fallbacks(env):
    c = FakeClient()
    await run(make(env, c, effort="medium"))
    api, p = c.calls[0]
    assert api == "beta"
    assert p["thinking"] == {"type": "adaptive"}
    assert p["betas"] == [llm.FALLBACK_BETA] and p["fallbacks"] == "default"
    assert p["output_config"] == {"effort": "medium"}
    assert p["model"] == "claude-sonnet-5-5"


async def test_adaptive_non_fallback_model_uses_plain_api(env):
    c = FakeClient()
    await run(make(env, c, model="claude-haiku-5-5"))
    api, p = c.calls[0]
    assert api == "messages" and "betas" not in p and "fallbacks" not in p
    assert p["thinking"] == {"type": "adaptive"}


async def test_thinking_off(env):
    c = FakeClient()
    a = make(env, c, thinking="off", effort="low", deeper_effort="max")
    await run(a, "ask")
    await run(a, "deeper")
    for api, p in c.calls:
        assert api == "messages"
        assert p["thinking"] == {"type": "between_tools"}
        assert "betas" not in p and "fallbacks" not in p
    assert c.calls[0][1]["output_config"] == {"effort": "low"}
    assert c.calls[1][1]["output_config"] == {"effort": "high"}  # max clamped


def test_cost_math(env):
    a = make(env)
    u = SimpleNamespace(input_tokens=1_000_000, output_tokens=1_000_000,
                        cache_read_input_tokens=1_000_000, cache_creation_input_tokens=1_000_000)
    assert a._cost("claude-sonnet-5-5", u) == pytest.approx(2.0 + 10.0 + 0.10 + 2.5)
    assert a._cost("claude-opus-5", u) == pytest.approx(5 + 25 + 0.5 + 6.25)
    # unknown model falls back to the configured model's prices
    assert a._cost("mystery", u) == pytest.approx(14.6)
    none = SimpleNamespace(input_tokens=None, output_tokens=None)
    assert a._cost("claude-sonnet-5-5", none) == 0


async def test_cost_uses_served_model(env):
    c = FakeClient(final=final_msg(model="claude-opus-5", input_tokens=1_000_000, output_tokens=0))
    _, _, done = await run(make(env, c))
    assert done["model"] == "claude-opus-5" and done["cost_usd"] == 5.0


async def test_refusal_without_text(env):
    c = FakeClient(chunks=[], final=final_msg(stop="refusal"))
    a = make(env, c)
    kinds, text, done = await run(a)
    assert "declined" in text and done["stop_reason"] == "refusal"
    assert a._history == []


async def test_refusal_with_partial_text_not_remembered(env):
    c = FakeClient(chunks=["partial"], final=final_msg(stop="refusal"))
    a = make(env, c)
    _, text, _ = await run(a)
    assert text == "partial" and a._history == []


async def test_max_tokens_notice(env):
    c = FakeClient(final=final_msg(stop="max_tokens"))
    a = make(env, c)
    _, text, done = await run(a)
    assert "max_tokens" in text and done["stop_reason"] == "max_tokens"
    assert a._history[0]["text"] == "Hello world"  # notice not stored


async def test_reset_clears_memory(env):
    a = make(env)
    await run(a)
    assert a._history
    a.reset()
    assert a._history == []


async def test_missing_credentials_message(env):
    c = FakeClient(exc=TypeError('"Could not resolve authentication method. Expected api_key"'))
    with pytest.raises(RuntimeError, match="No Claude API key"):
        await run(make(env, c))


async def test_missing_credentials_at_client_construction(env, monkeypatch):
    def boom(**kw):
        raise ValueError("no creds")
    monkeypatch.setattr(llm.anthropic, "AsyncAnthropic", boom)
    a = Assistant({"llm": {}})
    with pytest.raises(RuntimeError, match="No Claude API key"):
        await run(a)


def _status_exc(cls, code):
    req = httpx.Request("POST", "http://x")
    resp = httpx.Response(code, request=req, json={"error": {"message": "boom"}})
    return cls("boom", response=resp, body={"error": {"message": "boom"}})


@pytest.mark.parametrize("exc,match", [
    (lambda: _status_exc(anthropic.AuthenticationError, 401), "rejected the API key"),
    (lambda: _status_exc(anthropic.RateLimitError, 429), "Rate limited"),
    (lambda: _status_exc(anthropic.PermissionDeniedError, 403), "permission error: boom"),
    (lambda: _status_exc(anthropic.InternalServerError, 500), "error 500: boom"),
    (lambda: anthropic.APIConnectionError(request=httpx.Request("POST", "http://x")), "Can't reach"),
])
async def test_api_errors_mapped(env, exc, match):
    c = FakeClient(exc=exc())
    with pytest.raises(RuntimeError, match=match):
        await run(make(env, c))


async def test_unrelated_type_error_propagates(env):
    c = FakeClient(exc=TypeError("something else"))
    with pytest.raises(TypeError):
        await run(make(env, c))


def test_fake_llm_env_not_active():
    assert not hasattr(Assistant, "__wrapped__")
    import os
    assert not os.environ.get("ASIDE_FAKE_LLM")


# -- prewarm / remember ------------------------------------------------------

@pytest.mark.parametrize("cfg", [
    {},                                                    # adaptive + fallbacks beta
    {"thinking": "off", "effort": "low"},                  # between_tools, no beta
    {"model": "claude-haiku-5-5", "effort": "medium"},     # no fallback beta
])
async def test_prewarm_mirrors_real_ask_prefix(env, cfg):
    (llm.PROFILE_DIR / "me.md").write_text("I am an engineer.", encoding="utf-8")
    llm.CONTEXT_PATH.write_text("call with Acme", encoding="utf-8")
    client = FakeClient()
    a = make(env, client, **cfg)
    await run(a)
    usage = await a.prewarm()
    (api_s, real), (api_w, warm) = client.calls[0], client.creates[0]
    assert api_s == api_w and not client.calls[1:]         # same namespace, never streamed
    assert warm["max_tokens"] == 0
    assert "stream" not in warm
    for k in ("model", "system", "thinking", "output_config", "betas", "fallbacks"):
        assert warm.get(k) == real.get(k), k
    assert any("cache_control" in b for b in warm["system"])
    assert warm["messages"][0]["role"] == "user" and len(str(warm["messages"])) < 100
    assert usage["stop_reason"] == "max_tokens"
    assert usage["cache_write_tokens"] == 3000
    expect = a._cost("claude-sonnet-5-5", final_msg(
        input_tokens=5, output_tokens=0, cache_creation_input_tokens=3000).usage)
    assert usage["cost_usd"] == pytest.approx(expect, rel=1e-3)   # cache write billed at 1.25x


async def test_answer_remember_false_then_remember(env):
    a = make(env)
    await run_kw(a)
    assert a._history == []
    a.remember("ask", None, "Hello world")
    assert a._history == [{"mode": "ask", "typed": None, "text": "Hello world"}]
    await run(a)                                           # default still records
    assert len(a._history) == 2


async def run_kw(a):
    async for _ in a.answer("ask", "[them] hi", None, None, remember=False):
        pass
