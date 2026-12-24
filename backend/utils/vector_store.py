"""Where chunk vectors live: Qdrant or Postgres with pgvector (`VECTOR_STORE`).

Everything the app does with vectors goes through these few methods, so both stores
behave the same and `tests/test_vector_store.py` checks them with the same tests.

`tenant_id` is a required argument of `search` and part of every query (CLAUDE.md
invariant #2): a caller cannot forget the tenant filter. The same goes for `embed_model`:
vectors of two models are never compared. Scores are cosine similarity
in both, so RELEVANCE_THRESHOLD means the same.

pgvector searches exactly, without an index on the vectors: the tenant index leaves a
few hundred rows to compare, and an approximate index would lose results when filtering.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from backend.utils import supabase_client
from backend.utils.config import get_settings
from backend.utils.qdrant_client import get_qdrant

EMBED_DIM = 384


@dataclass(frozen=True)
class Point:
    id: str
    vector: list[float]
    payload: dict[str, Any]


@dataclass(frozen=True)
class Hit:
    id: str
    score: float  # cosine similarity, 1.0 = same direction
    payload: dict[str, Any]


class VectorStore(Protocol):
    async def ensure(self) -> None: ...
    async def ping(self) -> None: ...
    async def upsert(self, points: Sequence[Point]) -> None: ...
    async def search(
        self, vector: list[float], *, tenant_id: str, embed_model: str, limit: int
    ) -> list[Hit]: ...
    async def delete_sources(self, source_ids: Sequence[str]) -> None: ...
    async def delete_tenant(self, tenant_id: str) -> None: ...
    async def source_ids(self) -> set[str]: ...


class QdrantStore:
    @property
    def _collection(self) -> str:
        return get_settings().QDRANT_COLLECTION

    async def ensure(self) -> None:
        from qdrant_client import models

        client = get_qdrant()
        if not await client.collection_exists(self._collection):
            await client.create_collection(
                collection_name=self._collection,
                vectors_config=models.VectorParams(
                    size=EMBED_DIM, distance=models.Distance.COSINE
                ),
            )
        keyword, number = models.PayloadSchemaType.KEYWORD, models.PayloadSchemaType.FLOAT
        for field, schema in (
            ("tenant_id", keyword), ("source_id", keyword), ("embed_model", keyword),
            ("created_at", number),
        ):  # fmt: skip
            # Repeating this for an existing index changes nothing.
            await client.create_payload_index(
                collection_name=self._collection, field_name=field, field_schema=schema
            )

    async def ping(self) -> None:
        await get_qdrant().get_collections()

    async def upsert(self, points: Sequence[Point]) -> None:
        from qdrant_client import models

        structs = [models.PointStruct(id=p.id, vector=p.vector, payload=p.payload) for p in points]
        await get_qdrant().upsert(collection_name=self._collection, points=structs)

    async def search(
        self, vector: list[float], *, tenant_id: str, embed_model: str, limit: int
    ) -> list[Hit]:
        response = await get_qdrant().query_points(
            collection_name=self._collection,
            query=vector,
            query_filter=self._where(tenant_id=[tenant_id], embed_model=[embed_model]),
            limit=limit,
            with_payload=True,
        )
        return [Hit(str(p.id), p.score, p.payload or {}) for p in response.points]

    async def delete_sources(self, source_ids: Sequence[str]) -> None:
        await self._delete("source_id", source_ids)

    async def delete_tenant(self, tenant_id: str) -> None:
        await self._delete("tenant_id", [tenant_id])

    async def source_ids(self) -> set[str]:
        found: set[str] = set()
        offset = None
        while True:
            points, offset = await get_qdrant().scroll(
                collection_name=self._collection,
                limit=512,
                offset=offset,
                with_payload=["source_id"],
                with_vectors=False,
            )
            found |= {str(p.payload["source_id"]) for p in points if p.payload}
            if offset is None:
                return found

    async def _delete(self, field: str, values: Sequence[str]) -> None:
        await get_qdrant().delete(
            collection_name=self._collection, points_selector=self._where(**{field: values})
        )

    @staticmethod
    def _where(**fields: Sequence[str]) -> Any:
        from qdrant_client import models

        return models.Filter(
            must=[
                models.FieldCondition(key=key, match=models.MatchAny(any=list(values)))
                for key, values in fields.items()
            ]
        )


def _literal(vector: Sequence[float]) -> str:
    return "[" + ",".join(map(repr, map(float, vector))) + "]"


class PgVectorStore:
    """Table `chunks` (sql/008, sql/009). Its foreign keys delete the vectors together with the
    source or the tenant, so nothing can be orphaned."""

    async def ensure(self) -> None:
        # The migrations create it. This reports at startup that one was not applied.
        await supabase_client.execute("SELECT embedding, embed_model FROM chunks LIMIT 0")

    async def ping(self) -> None:
        await supabase_client.ping()

    async def upsert(self, points: Sequence[Point]) -> None:
        # The WHERE keeps an id collision from ever overwriting another tenant's text.
        await supabase_client.executemany(
            "INSERT INTO chunks (id, embedding, tenant_id, source_id, source_url, page_title, "
            "chunk_index, text, created_at, embed_model) "
            "VALUES ($1, $2::text::vector, $3, $4, $5, $6, $7, $8, $9, $10) "
            "ON CONFLICT (id) DO UPDATE SET embedding = excluded.embedding, "
            "source_url = excluded.source_url, page_title = excluded.page_title, "
            "chunk_index = excluded.chunk_index, text = excluded.text, "
            "created_at = excluded.created_at, embed_model = excluded.embed_model "
            "WHERE chunks.tenant_id = excluded.tenant_id "
            "AND chunks.source_id = excluded.source_id",
            [
                (
                    p.id,
                    _literal(p.vector),
                    p.payload["tenant_id"],
                    p.payload["source_id"],
                    p.payload["source_url"],
                    # Postgres text cannot hold NUL characters.
                    p.payload["page_title"].replace("\x00", ""),
                    p.payload["chunk_index"],
                    p.payload["text"].replace("\x00", ""),
                    p.payload["created_at"],
                    p.payload["embed_model"],
                )
                for p in points
            ],
        )

    async def search(
        self, vector: list[float], *, tenant_id: str, embed_model: str, limit: int
    ) -> list[Hit]:
        rows = await supabase_client.fetch(
            "SELECT id, 1 - (embedding <=> $1::text::vector) AS score, tenant_id, source_id, "
            "source_url, page_title, chunk_index, text, created_at, embed_model "
            "FROM chunks WHERE tenant_id = $2 AND embed_model = $4 "
            "ORDER BY embedding <=> $1::text::vector LIMIT $3",
            _literal(vector),
            tenant_id,
            limit,
            embed_model,
        )
        hits = []
        for row in rows:
            payload = dict(row)
            payload.update(tenant_id=str(row["tenant_id"]), source_id=str(row["source_id"]))
            hits.append(Hit(str(payload.pop("id")), payload.pop("score"), payload))
        return hits

    async def delete_sources(self, source_ids: Sequence[str]) -> None:
        await supabase_client.execute(
            "DELETE FROM chunks WHERE source_id = ANY($1::uuid[])", list(source_ids)
        )

    async def delete_tenant(self, tenant_id: str) -> None:
        await supabase_client.execute("DELETE FROM chunks WHERE tenant_id = $1", tenant_id)

    async def source_ids(self) -> set[str]:
        rows = await supabase_client.fetch("SELECT DISTINCT source_id FROM chunks")
        return {str(row["source_id"]) for row in rows}


def get_vector_store() -> VectorStore:
    return PgVectorStore() if get_settings().VECTOR_STORE == "pgvector" else QdrantStore()
