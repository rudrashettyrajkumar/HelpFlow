"""Retrieval against the REAL pinned `qdrant-client` (in-memory mode, no network).

Regression: `retrieve` used to call `AsyncQdrantClient.search`, which the pinned
client no longer has. Hand-written fakes still had a `search` attribute, so the
suite stayed green while every production query silently degraded to "no
sources". These tests use the real client so an API mismatch fails loudly.
"""

import uuid
from unittest.mock import AsyncMock, patch

import pytest
from qdrant_client import AsyncQdrantClient, models

from backend.agents.retrieval_agent import retrieve
from backend.utils.config import get_settings

_DIM = 4
_SHIPPING = [1.0, 0.0, 0.0, 0.0]
_RETURNS = [0.0, 1.0, 0.0, 0.0]


def _record(vector, tenant_id, text, url):
    return models.PointStruct(
        id=str(uuid.uuid4()),
        vector=vector,
        payload={
            "tenant_id": tenant_id,
            "source_id": "src-1",
            "source_url": url,
            "page_title": "Help",
            "chunk_index": 0,
            "text": text,
            "embed_model": get_settings().DEMO_EMBED_MODEL,
        },
    )


@pytest.fixture
async def qdrant():
    client = AsyncQdrantClient(":memory:")
    collection = get_settings().QDRANT_COLLECTION
    await client.create_collection(
        collection,
        vectors_config=models.VectorParams(size=_DIM, distance=models.Distance.COSINE),
    )
    await client.upsert(
        collection,
        points=[
            _record(_SHIPPING, "tenant-a", "A ships in 3 days", "https://a.example/ship"),
            _record(_RETURNS, "tenant-a", "A accepts returns", "https://a.example/returns"),
            _record(_SHIPPING, "tenant-b", "B ships in 9 days", "https://b.example/ship"),
        ],
    )
    with patch("backend.utils.vector_store.get_qdrant", return_value=client):
        yield client
    await client.close()


def _embed(*vectors):
    return patch(
        "backend.agents.retrieval_agent.embed", AsyncMock(return_value=[list(v) for v in vectors])
    )


async def test_real_client_returns_the_best_matching_chunk_with_its_payload(qdrant):
    with _embed(_SHIPPING):
        result = await retrieve(["how long is shipping?"], "tenant-a")

    assert result.low_relevance is False
    top = result.chunks[0]
    assert (top.n, top.text, top.source_url) == (1, "A ships in 3 days", "https://a.example/ship")
    assert top.citation_label == "Help — https://a.example/ship"


async def test_real_client_never_returns_another_tenants_chunks(qdrant):
    with _embed(_SHIPPING, _RETURNS):
        result = await retrieve(["shipping?", "returns?"], "tenant-b")

    assert [c.text for c in result.chunks] == ["B ships in 9 days"]


async def test_real_client_unknown_tenant_is_low_relevance_not_an_error(qdrant):
    with _embed(_SHIPPING):
        result = await retrieve(["shipping?"], "tenant-none")

    assert result.chunks == []
    assert result.low_relevance is True
