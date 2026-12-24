"""One set of behaviour tests for both vector stores, against real engines: Qdrant's
in-memory mode, and Postgres with pgvector at TEST_DATABASE_URL (CI sets it; without it
those cases are skipped). Any database will do: the test applies sql/ itself."""

from __future__ import annotations

import os
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.agents import retrieval_agent
from backend.utils import qdrant_client, supabase_client
from backend.utils.config import get_settings
from backend.utils.vector_store import EMBED_DIM, Hit, Point, get_vector_store

_URL = os.environ.get("TEST_DATABASE_URL")
_SQL = Path(__file__).resolve().parents[2] / "sql"
_needs_postgres = pytest.mark.skipif(not _URL, reason="TEST_DATABASE_URL is not set")


def _vec(*start: float) -> list[float]:
    return [*start, *[0.0] * (EMBED_DIM - len(start))]


_MODEL = "local/bge-small-en-v1.5"


def _point(
    tenant: str, source: str, vector: list[float], text: str, model: str = _MODEL
) -> Point:
    payload = {
        "tenant_id": tenant,
        "source_id": source,
        "source_url": "https://shop.example/help",
        "page_title": "Help",
        "chunk_index": 3,
        "text": text,
        "created_at": 1_700_000_000.5,
        "embed_model": model,
    }
    return Point(str(uuid.uuid4()), vector, payload)


@pytest.fixture(params=["qdrant", pytest.param("pgvector", marks=_needs_postgres)])
async def world(request, monkeypatch):
    """The store, plus two tenants (a, b) that own sources a1, a2 and b1."""
    monkeypatch.setenv("VECTOR_STORE", request.param)
    ids = SimpleNamespace(**{name: str(uuid.uuid4()) for name in ("a", "b", "a1", "a2", "b1")})
    if request.param == "qdrant":
        from qdrant_client import AsyncQdrantClient

        get_settings.cache_clear()
        monkeypatch.setattr(qdrant_client, "_client", AsyncQdrantClient(":memory:"))
        ids.store = get_vector_store()
        await ids.store.ensure()
        yield ids
        return

    monkeypatch.setenv("SUPABASE_DB_URL", _URL)
    monkeypatch.setattr(supabase_client, "_pool", None)
    get_settings.cache_clear()
    for path in sorted(_SQL.glob("0*.sql")):
        await supabase_client.execute(path.read_text(encoding="utf-8"))
    for tenant in (ids.a, ids.b):
        await supabase_client.execute("INSERT INTO tenants (id, name) VALUES ($1, 't')", tenant)
    for source, tenant in ((ids.a1, ids.a), (ids.a2, ids.a), (ids.b1, ids.b)):
        await supabase_client.execute(
            "INSERT INTO sources (id, tenant_id, url) VALUES ($1, $2, 'u')", source, tenant
        )
    ids.store = get_vector_store()
    await ids.store.ensure()
    yield ids
    await supabase_client.execute(
        "DELETE FROM tenants WHERE id = ANY($1::uuid[])", [ids.a, ids.b]
    )
    await supabase_client.close_pool()


async def _search(world, tenant: str, vector: list[float], limit: int = 10) -> list[Hit]:
    return await world.store.search(
        vector, tenant_id=tenant, embed_model=_MODEL, limit=limit
    )


async def _texts(world, tenant: str, vector: list[float] | None = None) -> list[str]:
    hits = await _search(world, tenant, vector or _vec(1.0))
    return [hit.payload["text"] for hit in hits]


async def test_scores_are_cosine_similarity_and_best_comes_first(world):
    await world.store.upsert(
        [
            _point(world.a, world.a1, _vec(0.0, 2.0), "unrelated"),
            _point(world.a, world.a1, _vec(-1.0), "opposite"),
            _point(world.a, world.a1, _vec(3.0, 4.0), "close"),  # cos = 3/5, whatever the length
            _point(world.a, world.a1, _vec(5.0), "same"),
        ]
    )
    hits = await world.store.search(_vec(1.0), tenant_id=world.a, embed_model=_MODEL, limit=10)
    assert [h.payload["text"] for h in hits] == ["same", "close", "unrelated", "opposite"]
    assert [h.score for h in hits] == pytest.approx([1.0, 0.6, 0.0, -1.0], abs=1e-6)
    assert len(await _search(world, world.a, _vec(1.0), limit=2)) == 2


async def test_payload_and_id_come_back_unchanged(world):
    point = _point(world.a, world.a1, _vec(1.0), "Größe: 140 cm 'quoted' \"$1\" 🙂")
    await world.store.upsert([point])
    (hit,) = await world.store.search(_vec(1.0), tenant_id=world.a, embed_model=_MODEL, limit=5)
    assert (hit.id, hit.payload) == (point.id, point.payload)


async def test_a_tenant_never_sees_another_tenants_chunks(world):
    # B's chunks are the better match, so only the filter can keep them out.
    await world.store.upsert(
        [_point(world.b, world.b1, _vec(1.0), f"secret of B {i}") for i in range(12)]
        + [_point(world.a, world.a1, _vec(0.1, 1.0), "A")]
    )
    assert await _texts(world, world.a) == ["A"]
    assert len(await _texts(world, world.b)) == 10
    assert await _texts(world, str(uuid.uuid4())) == []


async def test_vectors_of_another_model_are_never_compared(world):
    # The other model's chunk is the better match, so only the filter can keep it out.
    await world.store.upsert(
        [
            _point(world.a, world.a1, _vec(1.0), "other", model="openai/text-embedding-3-small"),
            _point(world.a, world.a2, _vec(0.1, 1.0), "local"),
        ]
    )
    assert await _texts(world, world.a) == ["local"]


async def test_upserting_again_replaces_the_chunk(world):
    point = _point(world.a, world.a1, _vec(1.0), "old")
    await world.store.upsert([point])
    await world.store.upsert([Point(point.id, _vec(0.0, 1.0), {**point.payload, "text": "new"})])
    (hit,) = await _search(world, world.a, _vec(0.0, 1.0))
    assert (hit.payload["text"], round(hit.score, 6)) == ("new", 1.0)


async def test_deleting_sources_and_tenants_removes_only_theirs(world):
    await world.store.upsert(
        [
            _point(world.a, world.a1, _vec(1.0), "a1"),
            _point(world.a, world.a2, _vec(1.0), "a2"),
            _point(world.b, world.b1, _vec(1.0), "b1"),
        ]
    )
    assert {world.a1, world.a2, world.b1} <= await world.store.source_ids()
    await world.store.delete_sources([world.a1])
    assert (await _texts(world, world.a), await _texts(world, world.b)) == (["a2"], ["b1"])
    await world.store.delete_tenant(world.a)
    assert (await _texts(world, world.a), await _texts(world, world.b)) == ([], ["b1"])
    await world.store.ping()


@pytest.mark.parametrize(("similarity", "low"), [(0.54, False), (0.52, True)])
async def test_the_relevance_threshold_means_the_same(world, monkeypatch, similarity, low):
    async def embed(texts, *args, **kwargs):
        return [_vec(1.0)]

    monkeypatch.setattr(retrieval_agent, "embed", embed)
    vector = _vec(similarity, (1 - similarity**2) ** 0.5)
    await world.store.upsert([_point(world.a, world.a1, vector, "x")])
    result = await retrieval_agent.retrieve(["q"], world.a)
    assert (len(result.chunks), result.low_relevance) == (1, low)


@_needs_postgres
@pytest.mark.parametrize("world", ["pgvector"], indirect=True)
async def test_postgres_guards(world):
    point = _point(world.a, world.a1, _vec(1.0), "nul\x00 from a page")
    await world.store.upsert([point])
    assert await _texts(world, world.a) == ["nul from a page"]

    # The id of another tenant's chunk cannot be used to overwrite it.
    stolen = _point(world.b, world.b1, _vec(1.0), "overwritten")
    await world.store.upsert([Point(point.id, stolen.vector, stolen.payload)])
    assert await _texts(world, world.a) == ["nul from a page"]
    assert await _texts(world, world.b) == []

    # Text that looks like SQL is data.
    evil = "x'); DROP TABLE chunks; --"
    await world.store.upsert([_point(world.a, world.a2, _vec(0.9, 0.1), evil)])
    assert evil in await _texts(world, world.a)

    # Deleting the source row takes its vectors along: no cleanup job is needed.
    await supabase_client.execute("DELETE FROM sources WHERE id = $1", world.a1)
    assert await _texts(world, world.a) == [evil]

    # A failing batch stores nothing.
    bad = _point(world.a, str(uuid.uuid4()), _vec(1.0), "unknown source")
    with pytest.raises(Exception, match="foreign key"):
        await world.store.upsert([_point(world.a, world.a2, _vec(1.0), "half"), bad])
    assert await _texts(world, world.a) == [evil]


@_needs_postgres
@pytest.mark.parametrize("world", ["pgvector"], indirect=True)
async def test_exact_search_is_fast_enough_without_a_vector_index(world):
    points = [_point(world.a, world.a1, _vec(1.0, i / 1000), f"{i}") for i in range(1000)]
    await world.store.upsert(points)
    started = time.perf_counter()
    assert (await _texts(world, world.a))[0] == "0"
    assert time.perf_counter() - started < 1.0
