"""The local model: loading, isolation from the demo budget, and what the app does without
it. The real model is checked in CI inside the image, and here if LOCAL_MODEL_DIR has it."""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from backend.llm.runconfig import Selection
from backend.services import embed_signature
from backend.utils import local_embeddings as local

_DIR = os.environ.get("LOCAL_MODEL_DIR", "models")
_needs_model = pytest.mark.skipif(
    not (Path(_DIR) / local.MODEL_NAME / "model.onnx").exists(), reason="model not downloaded"
)
_LOCAL = Selection(provider="local", model=local.MODEL_NAME, api_key="")


async def test_missing_files_become_an_embedding_error(monkeypatch, tmp_path):
    from backend.utils.config import get_settings

    monkeypatch.setenv("LOCAL_MODEL_DIR", str(tmp_path))
    get_settings.cache_clear()
    with pytest.raises(embed_signature.EmbeddingError, match="local embedding failed"):
        await embed_signature.embed(["hello"], _LOCAL)
    get_settings.cache_clear()


async def test_local_embedding_is_outside_the_demo_budget(monkeypatch):
    budget = AsyncMock()
    fake = AsyncMock(return_value=[[0.0] * local.DIMENSIONS])
    monkeypatch.setattr(embed_signature.demo_budget, "check_and_increment", budget)
    monkeypatch.setattr(local, "embed", fake)
    await embed_signature.embed(["hello"], _LOCAL, is_demo=True, query=True)
    budget.assert_not_awaited()
    assert fake.await_args.kwargs["query"] is True


async def test_an_unknown_local_model_is_refused():
    with pytest.raises(embed_signature.EmbeddingError, match="unknown local"):
        await embed_signature.embed(["x"], Selection(provider="local", model="x", api_key=""))


def test_each_kind_of_model_has_its_own_threshold():
    provider = Selection(provider="openai", model="text-embedding-3-small", api_key="k")
    assert embed_signature.relevance_threshold(_LOCAL) == 0.53
    assert embed_signature.relevance_threshold(provider) == 0.30


async def test_a_question_does_not_wait_for_a_whole_crawl(monkeypatch):
    def slow(folder, text):
        time.sleep(0.02)
        return [1.0]

    monkeypatch.setattr(local, "_embed_one", slow)
    crawl = asyncio.create_task(local.embed(["page"] * 50, folder="x"))
    await asyncio.sleep(0.03)
    await local.embed(["question"], folder="x", query=True)
    assert not crawl.done()
    await crawl


def test_a_changed_download_is_refused(monkeypatch, tmp_path):
    import io

    monkeypatch.setattr(local.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"other"))
    with pytest.raises(RuntimeError, match="SHA-256"):
        local.download(tmp_path)


@_needs_model
async def test_the_real_model_matches_a_question_to_its_passage():
    desks, delivery, long = await local.embed(
        ["We sell desks", "Shipping takes three days", "word " * 3000], folder=_DIR
    )
    (question,) = await local.embed(["How long is delivery?"], folder=_DIR, query=True)

    def cosine(a, b):
        return sum(x * y for x, y in zip(a, b, strict=True))

    assert len(question) == local.DIMENSIONS
    assert cosine(long, long) == pytest.approx(1.0, abs=1e-5)  # too long: cut, not refused
    assert cosine(question, delivery) > cosine(question, desks) + 0.05
