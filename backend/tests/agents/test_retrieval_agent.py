"""Retrieval agent: the tenant_id filter is present on every Qdrant search (the ONE
choke point), cross-tenant isolation, and the degrade-never-break paths (spec E3
Required tests / ARCHITECTURE §5.1)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from backend.agents.retrieval_agent import retrieve
from backend.services.embed_signature import EmbeddingError


def _point(id_, text, source_url, score, tenant_id):
    return SimpleNamespace(
        id=id_,
        score=score,
        payload={
            "tenant_id": tenant_id,
            "source_id": "src-1",
            "source_url": source_url,
            "page_title": "Some Page",
            "chunk_index": 0,
            "text": text,
        },
    )


def _response(*points):
    return SimpleNamespace(points=list(points))


async def test_every_search_call_filters_by_tenant_and_embedding_model():
    captured_filters = []

    async def fake_query_points(*, collection_name, query, query_filter, limit, with_payload):
        captured_filters.append(query_filter)
        return _response(_point("p1", "hello", "https://a.example/x", 0.9, "tenant-a"))

    fake_qdrant = SimpleNamespace(query_points=fake_query_points)

    with (
        patch("backend.agents.retrieval_agent.embed", AsyncMock(return_value=[[0.1] * 384])),
        patch("backend.utils.vector_store.get_qdrant", return_value=fake_qdrant),
    ):
        result = await retrieve(["hello"], "tenant-a")

    assert len(captured_filters) == 1
    must = captured_filters[0].must
    assert {c.key: c.match.any for c in must} == {
        "tenant_id": ["tenant-a"],
        "embed_model": ["local/bge-small-en-v1.5"],
    }
    assert result.chunks[0].source_url == "https://a.example/x"


async def test_cross_tenant_isolation_tenant_a_cannot_see_tenant_b_chunks():
    """The fake Qdrant only ever returns points matching the filter's tenant_id —
    simulating real Qdrant server-side filtering — proving tenant B's data is never
    reachable through tenant A's query."""

    points_by_tenant = {
        "tenant-a": [_point("a1", "a content", "https://a.example", 0.9, "tenant-a")],
        "tenant-b": [_point("b1", "b content", "https://b.example", 0.9, "tenant-b")],
    }

    async def fake_query_points(*, collection_name, query, query_filter, limit, with_payload):
        (tenant_id,) = query_filter.must[0].match.any
        return _response(*points_by_tenant[tenant_id])

    fake_qdrant = SimpleNamespace(query_points=fake_query_points)

    with (
        patch("backend.agents.retrieval_agent.embed", AsyncMock(return_value=[[0.1] * 384])),
        patch("backend.utils.vector_store.get_qdrant", return_value=fake_qdrant),
    ):
        result_a = await retrieve(["question"], "tenant-a")

    urls = {c.source_url for c in result_a.chunks}
    assert urls == {"https://a.example"}
    assert "https://b.example" not in urls


async def test_empty_queries_degrades_to_empty_result_without_calling_qdrant():
    fake_qdrant = SimpleNamespace(query_points=AsyncMock())
    with patch("backend.utils.vector_store.get_qdrant", return_value=fake_qdrant):
        result = await retrieve([], "tenant-a")
    assert result.chunks == []
    assert result.low_relevance is True
    fake_qdrant.query_points.assert_not_called()


async def test_embedding_failure_degrades_to_low_relevance_empty_result():
    with patch(
        "backend.agents.retrieval_agent.embed", AsyncMock(side_effect=EmbeddingError("no credit"))
    ):
        result = await retrieve(["hello"], "tenant-a")
    assert result.chunks == []
    assert result.low_relevance is True


async def test_all_searches_failing_degrades_to_low_relevance_empty_result():
    async def failing_query_points(*, collection_name, query, query_filter, limit, with_payload):
        raise RuntimeError("qdrant unreachable")

    fake_qdrant = SimpleNamespace(query_points=failing_query_points)
    with (
        patch("backend.agents.retrieval_agent.embed", AsyncMock(return_value=[[0.1] * 384])),
        patch("backend.utils.vector_store.get_qdrant", return_value=fake_qdrant),
    ):
        result = await retrieve(["hello"], "tenant-a")
    assert result.chunks == []
    assert result.low_relevance is True


async def test_best_score_below_threshold_flags_low_relevance():
    async def fake_query_points(*, collection_name, query, query_filter, limit, with_payload):
        return _response(_point("p1", "weak match", "https://a.example", 0.05, "tenant-a"))

    fake_qdrant = SimpleNamespace(query_points=fake_query_points)
    with (
        patch("backend.agents.retrieval_agent.embed", AsyncMock(return_value=[[0.1] * 384])),
        patch("backend.utils.vector_store.get_qdrant", return_value=fake_qdrant),
    ):
        result = await retrieve(["hello"], "tenant-a")
    assert result.low_relevance is True
    assert len(result.chunks) == 1
