"""What `v_funnel` counts, against a real Postgres at TEST_DATABASE_URL (CI sets it)."""

from __future__ import annotations

import os
import uuid
from decimal import Decimal
from pathlib import Path

import pytest

from backend.channels import conversation_store
from backend.utils import supabase_client
from backend.utils.config import get_settings

_URL = os.environ.get("TEST_DATABASE_URL")
_SQL = Path(__file__).resolve().parents[2] / "sql"

pytestmark = pytest.mark.skipif(not _URL, reason="TEST_DATABASE_URL is not set")


@pytest.fixture
async def tenant(monkeypatch):
    monkeypatch.setenv("SUPABASE_DB_URL", _URL)
    monkeypatch.setattr(supabase_client, "_pool", None)
    get_settings.cache_clear()
    for path in sorted(_SQL.glob("0*.sql")):
        await supabase_client.execute(path.read_text(encoding="utf-8"))
    tenant_id = str(uuid.uuid4())
    await supabase_client.execute("INSERT INTO tenants (id, name) VALUES ($1, 't')", tenant_id)
    yield tenant_id
    await supabase_client.execute("DELETE FROM tenants WHERE id = $1", tenant_id)
    await supabase_client.close_pool()
    get_settings.cache_clear()


async def _chat(tenant_id: str, *roles: str, status: str = "ai_handling", escalations: int = 0):
    chat = str(uuid.uuid4())
    await supabase_client.execute(
        "INSERT INTO conversations (id, tenant_id, external_ref, status) VALUES ($1, $2, $3, $4)",
        chat, tenant_id, chat, status,
    )
    for role in roles:
        await supabase_client.execute(
            "INSERT INTO messages (conversation_id, role, body) VALUES ($1, $2, 'x')", chat, role
        )
    for _ in range(escalations):
        await supabase_client.execute(
            "INSERT INTO escalations (conversation_id, reason) VALUES ($1, 'user_requested')", chat
        )


async def test_only_chats_the_ai_handled_without_a_person_count_as_handled(tenant):
    await _chat(tenant, "user", "assistant", "user", "assistant")  # AI only
    await _chat(tenant, "user", "assistant", "agent", status="resolved", escalations=2)
    await _chat(tenant, "user", "assistant", status="needs_human", escalations=1)
    await _chat(tenant, "user")  # no AI reply

    funnel = await conversation_store.get_funnel(tenant)

    assert funnel == {
        "total": 4,
        "ai_resolved": 1,
        "escalated": 2,
        "human_resolved": 1,
        "deflection_rate": Decimal("0.2500"),
    }


async def test_the_view_still_checks_the_rights_of_the_caller(tenant):
    row = await supabase_client.fetchrow(
        "SELECT reloptions FROM pg_class WHERE oid = 'v_funnel'::regclass"
    )
    assert row["reloptions"] == ["security_invoker=true"]
