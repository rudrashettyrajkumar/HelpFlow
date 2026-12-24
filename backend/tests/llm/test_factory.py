"""`build_chat_model`/`demo_chain` provider wiring — real LangChain construction
(no network). Regression coverage for DocChat's highest-impact live finding
(ARCHITECTURE §4.6, spec E4 Req 1): OpenRouter's free "reasoning" models
(Nemotron, gpt-oss, Qwen3) burn an unbounded hidden thinking budget before the
first visible token — measured 70+s of silence — so every OpenRouter call
binds `reasoning.enabled=false`. That field is OpenRouter-only: Groq 400s on
it (confirmed live), so it must never leak to Groq/OpenAI/Anthropic/Gemini
calls.
"""

from __future__ import annotations

import pytest

from backend.llm import factory
from backend.llm.factory import build_chat_model, demo_chain
from backend.llm.gateway import ROLE_TIMEOUTS
from backend.llm.runconfig import Selection
from backend.utils.config import Settings


def _settings(**over) -> Settings:
    return Settings(OPENROUTER_API_KEY="or-key", GROQ_API_KEY="groq-key", **over)


def _use(monkeypatch, **over):
    monkeypatch.setattr(factory, "get_settings", lambda: _settings(**over))


def test_demo_chain_is_the_primary_then_the_configured_fallbacks_in_order(monkeypatch):
    _use(
        monkeypatch,
        DEMO_ANSWERER_MODEL="groq/primary",
        DEMO_FALLBACK_MODELS="openrouter/vendor/second:free, groq/third",
    )
    assert [(s.provider, s.model, s.api_key) for s in demo_chain("answer")] == [
        ("groq", "primary", "groq-key"),
        ("openrouter", "vendor/second:free", "or-key"),
        ("groq", "third", "groq-key"),
    ]


def test_demo_chain_never_tries_the_same_model_twice(monkeypatch):
    _use(monkeypatch, DEMO_ANSWERER_MODEL="groq/a", DEMO_FALLBACK_MODELS="groq/a,groq/b")
    assert [s.model for s in demo_chain("answer")] == ["a", "b"]


def test_demo_chain_drops_provider_with_no_key(monkeypatch):
    """A missing fallback key drops that deployment rather than crashing."""
    monkeypatch.setattr(
        factory, "get_settings", lambda: Settings(OPENROUTER_API_KEY=None, GROQ_API_KEY="k")
    )
    assert {s.provider for s in demo_chain("answer")} == {"groq"}


@pytest.mark.parametrize("role", sorted(ROLE_TIMEOUTS))
def test_every_gateway_role_has_a_demo_chain_across_two_providers(monkeypatch, role):
    """Regression: `gap_cluster` had a timeout but no model, so the Gap Report
    batch job always failed. Two providers, so one outage is survivable."""
    _use(monkeypatch)
    assert {s.provider for s in demo_chain(role)} == {"groq", "openrouter"}


def test_rewrite_role_uses_its_own_env_field(monkeypatch):
    _use(monkeypatch, DEMO_REWRITER_MODEL="openrouter/nvidia/nemotron-3.5-lightning:free")
    chain = demo_chain("rewrite")
    assert chain[0].provider == "openrouter"
    assert chain[0].model == "nvidia/nemotron-3.5-lightning:free"


# --------------------------------------------------------------------------- reasoning-off


def test_openrouter_binds_reasoning_disabled():
    sel = Selection(provider="openrouter", model="nvidia/nemotron-3.5-lightning:free", api_key="k")
    model = build_chat_model(sel, timeout=5.0)
    assert getattr(model, "kwargs", None) == {"reasoning": {"enabled": False}}


def test_groq_gpt_oss_uses_low_reasoning_effort():
    sel = Selection(provider="groq", model="openai/gpt-oss-120b", api_key="k")
    assert build_chat_model(sel, timeout=5.0)._default_params["reasoning_effort"] == "low"


def test_other_groq_models_do_not_get_reasoning_effort():
    """Groq rejects the parameter on models that do not support it."""
    sel = Selection(provider="groq", model="some/other-model", api_key="k")
    assert "reasoning_effort" not in build_chat_model(sel, timeout=5.0)._default_params


def test_groq_does_not_bind_reasoning():
    sel = Selection(provider="groq", model="openai/gpt-oss-120b", api_key="k")
    model = build_chat_model(sel, timeout=5.0)
    assert not hasattr(model, "kwargs")


def test_openai_does_not_bind_reasoning():
    sel = Selection(provider="openai", model="gpt-6-luna", api_key="k")
    model = build_chat_model(sel, timeout=5.0)
    assert not hasattr(model, "kwargs")


def test_anthropic_does_not_bind_reasoning():
    sel = Selection(provider="anthropic", model="claude-haiku-5-5", api_key="k")
    model = build_chat_model(sel, timeout=5.0)
    assert not hasattr(model, "kwargs")


def test_gemini_does_not_bind_reasoning():
    sel = Selection(provider="gemini", model="gemini-3.5-flash-lite", api_key="k")
    model = build_chat_model(sel, timeout=5.0)
    assert not hasattr(model, "kwargs")
