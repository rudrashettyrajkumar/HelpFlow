"""Report configured models that their provider no longer offers.

Providers retire models at short notice, and a retired demo model breaks every
answer or crawl. This compares the demo settings and the BYOK catalog with the
live lists, so it is noticed on a schedule and not by a visitor.

OpenRouter's lists are public. Groq's needs GROQ_API_KEY; without it, Groq models
are reported as not checked. The direct OpenAI, Anthropic and Gemini catalogs are
not checked: their lists need a paid key.

Run: python -m backend.scripts.check_models   (exit code 1 if any model is gone)
"""

from __future__ import annotations

import asyncio
import sys

import httpx

from backend.llm import catalog
from backend.llm.factory import parse_env_model
from backend.utils.config import Settings, get_settings

_OPENROUTER = "https://openrouter.ai/api/v1"
_GROQ = "https://api.groq.com/openai/v1"


def configured_models(settings: Settings) -> dict[tuple[str, str], set[str]]:
    """{(provider, model id): where it is configured} for Groq and OpenRouter."""
    found: dict[tuple[str, str], set[str]] = {}
    for name in ("DEMO_REWRITER_MODEL", "DEMO_ANSWERER_MODEL", "DEMO_EMBED_MODEL"):
        found.setdefault(parse_env_model(getattr(settings, name)), set()).add(name)
    for env_id in settings.demo_fallback_models:
        found.setdefault(parse_env_model(env_id), set()).add("DEMO_FALLBACK_MODELS")
    for provider in catalog.PROVIDERS:
        if provider.id in ("groq", "openrouter"):
            for model in (*provider.models, *provider.embedding_models):
                found.setdefault((provider.id, model.id), set()).add("catalog")
    return found


async def _model_ids(client: httpx.AsyncClient, url: str, key: str | None = None) -> set[str]:
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    response = await client.get(url, headers=headers)
    response.raise_for_status()
    return {model["id"] for model in response.json()["data"]}


async def live_models(groq_key: str | None) -> dict[str, set[str]]:
    """Live model ids per provider. A provider that cannot be checked is absent."""
    async with httpx.AsyncClient(timeout=20.0) as client:
        chat, embeddings = await asyncio.gather(
            _model_ids(client, f"{_OPENROUTER}/models"),
            _model_ids(client, f"{_OPENROUTER}/embeddings/models"),
        )
        live = {"openrouter": chat | embeddings}
        if groq_key:
            live["groq"] = await _model_ids(client, f"{_GROQ}/models", groq_key)
    return live


def missing_models(
    configured: dict[tuple[str, str], set[str]], live: dict[str, set[str]]
) -> list[str]:
    return sorted(
        f"{provider}/{model} (used by {', '.join(sorted(places))})"
        for (provider, model), places in configured.items()
        if provider in live and model not in live[provider]
    )


async def main() -> int:
    settings = get_settings()
    live = await live_models(settings.GROQ_API_KEY)
    if "groq" not in live:
        print("Groq models not checked: GROQ_API_KEY is not set.")
    missing = missing_models(configured_models(settings), live)
    for line in missing:
        print(f"GONE: {line}")
    if not missing:
        print("Every checked model is still offered.")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
