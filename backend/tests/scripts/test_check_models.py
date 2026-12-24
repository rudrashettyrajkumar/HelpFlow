"""`check_models` logic, offline. The live comparison runs on a schedule in CI."""

from backend.scripts.check_models import configured_models, missing_models
from backend.utils.config import Settings


def test_covers_demo_settings_fallbacks_and_the_byok_catalog():
    configured = configured_models(Settings(DEMO_FALLBACK_MODELS="openrouter/x/fallback:free"))
    assert configured[("openrouter", "x/fallback:free")] == {"DEMO_FALLBACK_MODELS"}
    assert "DEMO_ANSWERER_MODEL" in configured[("groq", "openai/gpt-oss-120b")]
    assert "DEMO_EMBED_MODEL" in configured[("openrouter", "nvidia/nemotron-3.5-embed-1b:free")]
    assert "catalog" in configured[("openrouter", "qwen/qwen3-embedding-4b")]


def test_reports_a_retired_model_and_skips_providers_it_could_not_check():
    configured = {
        ("openrouter", "alive"): {"catalog"},
        ("openrouter", "retired"): {"catalog", "DEMO_ANSWERER_MODEL"},
        ("groq", "unknown"): {"catalog"},
    }
    assert missing_models(configured, {"openrouter": {"alive"}}) == [
        "openrouter/retired (used by DEMO_ANSWERER_MODEL, catalog)"
    ]
