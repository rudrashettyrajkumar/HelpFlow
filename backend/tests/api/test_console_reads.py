"""`GET /conversations` · `GET /admin/analytics` — the console reads that replaced
direct Supabase access with the public anon key (sql/007)."""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest

from backend.utils.security import issue_jwt

_TENANT_ID = str(uuid.uuid4())
_NOW = datetime.datetime(2026, 1, 2, tzinfo=datetime.UTC)
_PATHS = ["/conversations", "/admin/analytics"]


def _owner(is_owner: bool):
    return patch("backend.middleware.tenant_auth.trials.is_owner", AsyncMock(return_value=is_owner))


def _jwt_headers():
    token = issue_jwt(user_id=str(uuid.uuid4()))
    return {"Authorization": f"Bearer {token}", "X-Tenant-Id": _TENANT_ID}


@pytest.mark.parametrize("path", _PATHS)
def test_console_reads_require_authentication(client, path):
    with patch("backend.utils.supabase_client.fetch", AsyncMock()) as fetch:
        assert client.get(path, headers={"X-Tenant-Id": _TENANT_ID}).status_code == 401
    fetch.assert_not_called()


@pytest.mark.parametrize("path", _PATHS)
def test_another_accounts_workspace_is_404_and_never_queried(client, path):
    with _owner(False), patch("backend.utils.supabase_client.fetch", AsyncMock()) as fetch:
        assert client.get(path, headers=_jwt_headers()).status_code == 404
    fetch.assert_not_called()


def test_owner_lists_conversations_scoped_to_the_tenant(client):
    row = {
        "id": uuid.uuid4(),
        "tenant_id": uuid.UUID(_TENANT_ID),
        "status": "needs_human",
        "customer_email": "j***@acme.com",
        "last_activity_at": _NOW,
    }
    with _owner(True), patch(
        "backend.utils.supabase_client.fetch", AsyncMock(return_value=[row])
    ) as fetch:
        resp = client.get("/conversations", headers=_jwt_headers())

    assert resp.status_code == 200
    assert resp.json()[0]["customer_email"] == "j***@acme.com"
    query, tenant_arg, _limit = fetch.call_args.args
    assert "WHERE tenant_id = $1" in query
    assert tenant_arg == _TENANT_ID


def test_analytics_returns_funnel_events_and_gaps_all_tenant_scoped(client):
    funnel = {
        "total": 4,
        "ai_resolved": 1,
        "escalated": 2,
        "human_resolved": 1,
        "deflection_rate": Decimal("0.2500"),
    }
    fetch = AsyncMock(return_value=[])
    fetchrow = AsyncMock(return_value=funnel)
    with (
        _owner(True),
        patch("backend.utils.supabase_client.fetch", fetch),
        patch("backend.utils.supabase_client.fetchrow", fetchrow),
    ):
        resp = client.get("/admin/analytics", headers=_jwt_headers())

    assert resp.status_code == 200
    body = resp.json()
    assert body["funnel"]["deflection_rate"] == 0.25  # a JSON number, not a string
    assert body["events"] == []
    assert body["gap_clusters"] == []
    for call in [*fetch.call_args_list, *fetchrow.call_args_list]:
        assert "WHERE tenant_id = $1" in call.args[0]
        assert call.args[1] == _TENANT_ID


def test_analytics_for_a_workspace_without_conversations(client):
    with (
        _owner(True),
        patch("backend.utils.supabase_client.fetch", AsyncMock(return_value=[])),
        patch("backend.utils.supabase_client.fetchrow", AsyncMock(return_value=None)),
    ):
        resp = client.get("/admin/analytics", headers=_jwt_headers())
    assert resp.json() == {"funnel": None, "events": [], "gap_clusters": []}
