"""Idempotent setup of the vector store (spec E1 Req 3, ARCHITECTURE §5.1).

Run standalone (`python -m backend.scripts.create_collection`) or awaited from
`main.py`'s startup lifespan (Req 3: "called on startup too"). Qdrant: creates the
collection and its payload indexes. pgvector: only checks the table, which sql/008
creates.
"""

from __future__ import annotations

import asyncio
import logging

from backend.utils.vector_store import get_vector_store


async def ensure_collection() -> None:
    await get_vector_store().ensure()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(ensure_collection())
