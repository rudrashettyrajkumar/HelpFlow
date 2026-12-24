"""`llm/gateway.py` — the BYOK-aware chokepoint (spec E4 Req 2/6, ARCHITECTURE
§4.6): BYOK gets exactly one deployment and NO server fallback; demo mode
fails over Groq<->OpenRouter; the demo daily budget is checked BEFORE any
demo-mode provider call and never touched by BYOK requests.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from backend.llm import factory, gateway
from backend.llm.runconfig import RunConfig, Selection
from backend.services import demo_budget
from backend.services.demo_budget import DemoBudgetExceeded


class _FakeChatModel:
    """Stand-in for a LangChain chat model: `.content` on the invoke result,
    an async-iterator of chunks for `.astream`."""

    def __init__(self, *, invoke_result=None, invoke_exc=None, stream_tokens=None, stream_exc=None):
        self._invoke_result = invoke_result
        self._invoke_exc = invoke_exc
        self._stream_tokens = stream_tokens or []
        self._stream_exc = stream_exc

    async def ainvoke(self, messages):
        if self._invoke_exc:
            raise self._invoke_exc
        return SimpleNamespace(content=self._invoke_result)

    async def astream(self, messages):
        for token in self._stream_tokens:
            yield SimpleNamespace(content=token)
        if self._stream_exc:
            raise self._stream_exc


@pytest.fixture(autouse=True)
def _no_demo_budget_limit(monkeypatch):
    """Most tests here aren't about the budget — let demo-mode calls through
    by default; specific tests override this."""
    monkeypatch.setattr(demo_budget, "check_and_increment", AsyncMock(return_value=None))


def _byok_cfg(provider="openrouter", model="nvidia/nemotron-3.5-lightning:free"):
    return RunConfig(chat=Selection(provider=provider, model=model, api_key="user-key"))


# --------------------------------------------------------------------------- BYOK: no fallback


async def test_byok_chat_failure_raises_after_exactly_one_attempt(monkeypatch):
    calls: list[Selection] = []

    def fake_build(selection, *, timeout, streaming=False):
        calls.append(selection)
        return _FakeChatModel(invoke_exc=RuntimeError("bad key"))

    monkeypatch.setattr(factory, "build_chat_model", fake_build)
    cfg = _byok_cfg()

    with pytest.raises(gateway.LLMUnavailable) as exc_info:
        await gateway.complete("answer", [{"role": "user", "content": "hi"}], cfg)

    assert len(calls) == 1  # BYOK: no server-side fallback
    assert calls[0] == cfg.chat
    assert "nemotron-3.5-lightning" in exc_info.value.user_detail


async def test_byok_never_touches_the_demo_budget(monkeypatch):
    budget_mock = AsyncMock(return_value=None)
    monkeypatch.setattr(demo_budget, "check_and_increment", budget_mock)
    monkeypatch.setattr(
        factory, "build_chat_model", lambda selection, **kw: _FakeChatModel(invoke_result="hi")
    )

    await gateway.complete("answer", [{"role": "user", "content": "hi"}], _byok_cfg())

    budget_mock.assert_not_awaited()


# --------------------------------------------------------------------------- demo: failover chain


async def test_demo_mode_fails_over_to_the_second_deployment(monkeypatch):
    primary = Selection(provider="groq", model="openai/gpt-oss-120b", api_key="groq-key")
    fallback = Selection(
        provider="openrouter", model="google/gemma-4-31b-it:free", api_key="or-key"
    )
    monkeypatch.setattr(factory, "demo_chain", lambda role: [primary, fallback])

    def fake_build(selection, *, timeout, streaming=False):
        if selection == primary:
            return _FakeChatModel(invoke_exc=RuntimeError("groq down"))
        return _FakeChatModel(invoke_result="served by fallback")

    monkeypatch.setattr(factory, "build_chat_model", fake_build)

    result = await gateway.complete("answer", [{"role": "user", "content": "hi"}])
    assert result == "served by fallback"


async def test_demo_mode_all_deployments_failing_raises_unavailable(monkeypatch):
    chain = [
        Selection(provider="groq", model="openai/gpt-oss-120b", api_key="groq-key"),
        Selection(
            provider="openrouter", model="google/gemma-4-31b-it:free", api_key="or-key"
        ),
    ]
    monkeypatch.setattr(factory, "demo_chain", lambda role: chain)
    monkeypatch.setattr(
        factory,
        "build_chat_model",
        lambda selection, **kw: _FakeChatModel(invoke_exc=RuntimeError("down")),
    )

    with pytest.raises(gateway.LLMUnavailable):
        await gateway.complete("answer", [{"role": "user", "content": "hi"}])


# --------------------------------------------------------------------------- demo: budget gate


async def test_demo_budget_checked_before_any_deployment_is_built(monkeypatch):
    build_mock = AsyncMock()
    monkeypatch.setattr(factory, "build_chat_model", build_mock)
    monkeypatch.setattr(
        demo_budget, "check_and_increment", AsyncMock(side_effect=DemoBudgetExceeded("chat"))
    )

    with pytest.raises(DemoBudgetExceeded):
        await gateway.complete("answer", [{"role": "user", "content": "hi"}])

    build_mock.assert_not_called()  # exhausted BEFORE any provider is touched


async def test_stream_holds_semaphore_and_raises_stream_interrupted_mid_stream(monkeypatch):
    monkeypatch.setattr(
        factory,
        "build_chat_model",
        lambda selection, **kw: _FakeChatModel(
            stream_tokens=["hel", "lo"], stream_exc=RuntimeError("dropped")
        ),
    )
    monkeypatch.setattr(factory, "demo_chain", lambda role: [
        Selection(provider="groq", model="openai/gpt-oss-120b", api_key="k")
    ])

    tokens = []
    with pytest.raises(gateway.StreamInterrupted) as exc_info:
        async for token in gateway.stream("answer", [{"role": "user", "content": "hi"}]):
            tokens.append(token)

    assert tokens == ["hel", "lo"]
    assert exc_info.value.partial_tokens == ["hel", "lo"]


# ----------------------------------------------------------- provider errors never carry a key

_SECRET = "sk-proj-AbCdEfGh0123456789"


@pytest.mark.parametrize("echo", [_SECRET, "sk-proj-********6789", "gsk_abcd****wxyz"])
@pytest.mark.parametrize("streaming", [False, True])
async def test_a_key_echoed_by_the_provider_is_not_logged_or_shown(
    monkeypatch, caplog, echo, streaming
):
    """Regression: the raw provider exception, which can quote the key, was logged."""
    error = RuntimeError(f"401 Incorrect API key provided: {echo}. Check your account.")
    monkeypatch.setattr(
        factory, "build_chat_model", lambda *a, **k: _FakeChatModel(invoke_exc=error)
    )
    if streaming:

        class _Failing:
            async def astream(self, messages):
                raise error
                yield  # pragma: no cover — makes this an async generator

        monkeypatch.setattr(factory, "build_chat_model", lambda *a, **k: _Failing())
    cfg = RunConfig(chat=Selection(provider="openai", model="m", api_key=_SECRET))
    messages = [{"role": "user", "content": "hi"}]

    with pytest.raises(gateway.LLMUnavailable) as caught:
        if streaming:
            [token async for token in gateway.stream("answer", messages, cfg)]
        else:
            await gateway.complete("answer", messages, cfg)

    logged = " ".join(repr(record.__dict__) for record in caplog.records)
    for text in (logged, str(caught.value), caught.value.user_detail, repr(cfg)):
        assert echo not in text
        assert _SECRET not in text
    assert "401 Incorrect API key" in caught.value.user_detail  # still useful


# --------------------------------------------------------------------------- rate limits


class _RateLimited(RuntimeError):
    def __init__(self, seconds):
        super().__init__("429")
        self.response = SimpleNamespace(headers={"retry-after": seconds})


def _limited_once(monkeypatch, seconds):
    """Two demo models that are both rate-limited on the first round."""
    chain = [Selection(provider="groq", model=m, api_key="k") for m in ("a", "b")]
    calls: list[str] = []
    sleeps: list[float] = []

    def build(selection, **kw):
        calls.append(selection.model)
        if len(calls) <= 2:
            return _FakeChatModel(stream_exc=_RateLimited(seconds))
        return _FakeChatModel(stream_tokens=["ok"])

    async def sleep(duration):
        sleeps.append(duration)

    monkeypatch.setattr(factory, "demo_chain", lambda role: chain)
    monkeypatch.setattr(factory, "build_chat_model", build)
    monkeypatch.setattr(gateway.asyncio, "sleep", sleep)
    return calls, sleeps


async def test_a_short_rate_limit_is_waited_out_once(monkeypatch):
    calls, sleeps = _limited_once(monkeypatch, "7")
    assert [t async for t in gateway.stream("answer", [])] == ["ok"]
    assert (calls, sleeps) == (["a", "b", "a"], [7.0])


async def test_a_long_rate_limit_fails_at_once(monkeypatch):
    calls, sleeps = _limited_once(monkeypatch, "900")
    with pytest.raises(gateway.LLMUnavailable):
        [t async for t in gateway.stream("answer", [])]
    assert (calls, sleeps) == (["a", "b"], [])


async def test_byok_is_never_retried(monkeypatch):
    calls, sleeps = _limited_once(monkeypatch, "1")
    with pytest.raises(gateway.LLMUnavailable):
        [t async for t in gateway.stream("answer", [], _byok_cfg())]
    assert (len(calls), sleeps) == (1, [])
