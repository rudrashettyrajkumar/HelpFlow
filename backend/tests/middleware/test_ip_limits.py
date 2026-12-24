"""Per-IP and per-email limits, the client address behind a proxy, the request
size limit, and id validation. Each test names a reproduced audit finding."""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

import pytest

from backend.middleware import rate_limit
from backend.services.users import InvalidCredentials
from backend.utils.config import get_settings
from backend.utils.ids import is_uuid

_LOGIN = {"email": "a@b.com", "password": "wrong-password"}


@pytest.fixture
def setting(monkeypatch):
    def _set(**values):
        for name, value in values.items():
            monkeypatch.setenv(name, str(value))
        get_settings.cache_clear()

    return _set


def _bad_login():
    return patch("backend.api.auth.authenticate", AsyncMock(side_effect=InvalidCredentials))


def _login(client, email="a@b.com", **headers):
    return client.post("/api/auth/login", json={**_LOGIN, "email": email}, headers=headers)


def test_repeated_logins_from_one_address_are_stopped(client, setting):
    setting(RATE_LOGIN_PER_IP_15MIN=3)
    with _bad_login() as authenticate:
        codes = [_login(client, f"user{i}@b.com").status_code for i in range(5)]
    assert codes == [401, 401, 401, 429, 429]
    assert authenticate.await_count == 3  # no password hashing once limited


def test_guessing_one_account_from_many_addresses_is_stopped(client, setting):
    setting(CLIENT_IP_HEADER="X-Real-IP", RATE_LOGIN_PER_EMAIL_HOUR=3)
    with _bad_login():
        codes = [_login(client, **{"X-Real-IP": f"203.0.113.{i}"}).status_code for i in range(5)]
        other_account = _login(client, "someone@else.com", **{"X-Real-IP": "203.0.113.99"})
    assert codes == [401, 401, 401, 429, 429]
    assert other_account.status_code == 401


def test_forged_forwarding_headers_do_not_reset_the_limit(client, setting):
    setting(RATE_LOGIN_PER_IP_15MIN=2)
    with _bad_login():
        codes = [
            _login(
                client,
                f"u{i}@b.com",
                **{"X-Forwarded-For": f"9.9.9.{i}", "X-Real-IP": f"8.8.8.{i}"},
            ).status_code
            for i in range(4)
        ]
    assert codes == [401, 401, 429, 429]


def test_visitors_behind_the_configured_proxy_have_separate_limits(client, setting):
    setting(CLIENT_IP_HEADER="X-Real-IP", RATE_LOGIN_PER_IP_15MIN=1)
    with _bad_login():
        first = _login(client, "x@b.com", **{"X-Real-IP": "203.0.113.1"})
        second = _login(client, "y@b.com", **{"X-Real-IP": "203.0.113.2"})
        # An entry the client put in front of the proxy's own is ignored.
        again = _login(client, "z@b.com", **{"X-Real-IP": "1.2.3.4, 203.0.113.1"})
    assert [first.status_code, second.status_code, again.status_code] == [401, 401, 429]


def test_one_ipv6_customer_cannot_rotate_addresses(client, setting):
    setting(CLIENT_IP_HEADER="X-Real-IP", RATE_LOGIN_PER_IP_15MIN=1)
    with _bad_login():
        codes = [
            _login(client, f"u{i}@b.com", **{"X-Real-IP": f"2001:db8:1:2::{i}"}).status_code
            for i in (1, 2)
        ]
    assert codes == [401, 429]


def test_registration_and_key_validation_are_limited(client, setting):
    setting(RATE_REGISTER_PER_IP_HOUR=0, RATE_KEY_VALIDATE_PER_IP_HOUR=0)
    assert client.post("/api/auth/register", json=_LOGIN).status_code == 429
    body = {"provider": "groq", "model": "m", "key": "k"}
    resp = client.post("/api/models/validate", json=body)
    assert resp.status_code == 429
    assert resp.headers["retry-after"] == "3600"


async def test_redis_counter_and_its_expiry_are_set_together():
    """A counter that lost its expiry would lock a caller out for good."""
    redis = AsyncMock()
    redis.pipeline.return_value = [7, 1]
    with patch.object(rate_limit, "get_redis", return_value=redis):
        assert await rate_limit._hit("hf:rl:x", 60) == 7
    redis.pipeline.assert_awaited_once_with(("INCR", "hf:rl:x"), ("EXPIRE", "hf:rl:x", 60, "NX"))


# ------------------------------------------------------------------ ids


@pytest.mark.parametrize(
    "value", ["", "abc", "1' or '1'='1", str(uuid.uuid4()).upper(), f"{{{uuid.uuid4()}}}"]
)
def test_only_canonical_uuids_are_accepted(value):
    assert is_uuid(value) is False


def test_malformed_ids_are_404_and_never_reach_the_database(client):
    admin = {"Authorization": "Bearer test-admin-token"}
    owned = {**admin, "X-Tenant-Id": str(uuid.uuid4())}
    with (
        patch("backend.utils.supabase_client.fetchrow", AsyncMock()) as fetchrow,
        patch("backend.utils.supabase_client.fetch", AsyncMock()) as fetch,
    ):
        responses = [
            client.get("/widget/config", headers={"X-Widget-Key": "nope"}),
            client.post("/chat", headers={"X-Widget-Key": "nope"}, json={"message": "hi"}),
            client.get("/chat/subscribe", params={"conversation_id": "nope"}),
            client.get("/conversations/nope/messages", headers=owned),
            client.post("/admin/sources/nope/refresh", headers=owned),
            client.get("/admin/sources", headers={**admin, "X-Tenant-Id": "nope"}),
        ]
    assert [r.status_code for r in responses] == [404] * 6
    fetchrow.assert_not_called()
    fetch.assert_not_called()


# ------------------------------------------------------------------ sizes


@pytest.mark.parametrize("message", ["", "   ", "\x00", "x" * 4001])
def test_empty_and_oversized_chat_messages_are_422(client, message):
    headers = {"X-Widget-Key": str(uuid.uuid4())}
    for path in ("/chat", "/chat/stream"):
        assert client.post(path, headers=headers, json={"message": message}).status_code == 422


def test_oversized_body_is_413_and_readable_across_origins(client):
    resp = client.post(
        "/chat",
        headers={"X-Widget-Key": str(uuid.uuid4()), "Origin": "https://shop.example"},
        json={"message": "x" * 600_000},
    )
    assert resp.status_code == 413
    assert resp.headers["access-control-allow-origin"] == "*"


def test_oversized_chunked_body_without_content_length_is_413(client):
    chunks = (b"x" * 65_536 for _ in range(10))
    resp = client.post("/api/auth/login", content=chunks)
    assert "content-length" not in resp.request.headers
    assert resp.status_code == 413


def test_workspace_website_must_be_a_web_address(client):
    """The portal renders it as a link, so `javascript:` must not get in."""
    from backend.utils.security import issue_jwt

    headers = {"Authorization": f"Bearer {issue_jwt(user_id=str(uuid.uuid4()))}"}
    with patch("backend.api.workspaces.trials.increment_trial", AsyncMock()) as claimed:
        for url in ("javascript:alert(1)", "acme.com", "https://"):
            body = {"name": "Acme", "website_url": url}
            assert client.post("/api/workspaces", headers=headers, json=body).status_code == 422
    claimed.assert_not_called()
