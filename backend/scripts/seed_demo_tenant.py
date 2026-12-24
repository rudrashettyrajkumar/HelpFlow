"""Seed the public demo tenant: crawl the help pages of the invented shop in
`widget/public/demo-shop` (deployed with the widget) into a tenant with a fixed id.

The id is the widget key, so the demo pages and the portal can name it before the
seed has run. Running it again replaces the crawled pages. The crawl is the normal
`run_ingestion`, so this is also a live smoke test of the ingestion pipeline.

Run: python -m backend.scripts.seed_demo_tenant --url https://<widget host>/demo-shop/
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging

from backend.ingestion.ingest_service import delete_source_points, run_ingestion
from backend.scripts.create_collection import ensure_collection
from backend.utils import supabase_client
from backend.utils.config import get_settings

logging.basicConfig(level=logging.INFO)
_log = logging.getLogger("helpflow.seed_demo_tenant")


DEMO_TENANT_ID = "acade000-0000-4000-8000-000000000001"
_GREETING = "Hi! Ask me about delivery, returns or the warranty of our desks."


async def _upsert_tenant(name: str, website_url: str) -> None:
    # plan='demo' explicitly (E5, ARCHITECTURE §5.2): this tenant has no
    # owner_user_id, so the column DEFAULT ('trial') would mislabel it.
    await supabase_client.execute(
        "INSERT INTO tenants (id, name, website_url, widget_config, plan) "
        "VALUES ($1, $2, $3, $4::jsonb, 'demo') ON CONFLICT (id) DO UPDATE "
        "SET name = $2, website_url = $3, widget_config = $4::jsonb",
        DEMO_TENANT_ID,
        name,
        website_url,
        json.dumps({"greeting": _GREETING}),
    )


async def _delete_sources(source_ids: list[str]) -> None:
    await delete_source_points(get_settings().QDRANT_COLLECTION, source_ids)
    await supabase_client.execute("DELETE FROM sources WHERE id = ANY($1::uuid[])", source_ids)


async def seed(*, name: str, url: str, max_pages: int) -> tuple[str, int, int]:
    await ensure_collection()
    tenant_id = DEMO_TENANT_ID
    await _upsert_tenant(name, url)
    rows = await supabase_client.fetch("SELECT id FROM sources WHERE tenant_id = $1", tenant_id)
    previous = [str(row["id"]) for row in rows]
    _log.info(
        "seeding demo tenant", extra={"tenant_id": tenant_id, "tenant_name": name, "url": url}
    )

    pages = chunks = 0
    async for event in run_ingestion(tenant_id=tenant_id, url=url, max_pages=max_pages):
        _log.info("progress", extra=event)
        if event.get("stage") == "ready":
            pages, chunks = event["pages"], event["chunks"]
        elif event.get("stage") == "error":
            raise SystemExit(f"demo crawl failed: {event.get('detail')}")
    if not chunks:
        raise SystemExit("demo crawl found no text; is the address right?")

    # Only now: a failed crawl must leave the old demo working.
    if previous:
        await _delete_sources(previous)
    await supabase_client.close_pool()

    print(f"widget_key={tenant_id} name={name!r} url={url} pages={pages} chunks={chunks}")
    return tenant_id, pages, chunks


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default="Acme Co")
    parser.add_argument("--url", required=True, help="Docs/help site to crawl")
    parser.add_argument("--max-pages", type=int, default=20)
    args = parser.parse_args()
    asyncio.run(seed(name=args.name, url=args.url, max_pages=args.max_pages))


if __name__ == "__main__":
    main()
