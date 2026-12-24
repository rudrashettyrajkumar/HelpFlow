"""Health: all deps ok → 200 ok; one dep down → 200 degraded (never a 500);
every dep down → 503 degraded (spec E1 Required tests / acceptance)."""

import pytest

from backend.api import health


async def _ok() -> bool:
    return True


async def _boom() -> bool:
    raise RuntimeError("dependency unreachable")


@pytest.fixture
def _all_ok(monkeypatch):
    for name in ("_check_vectors", "_check_supabase", "_check_redis", "_check_llm"):
        monkeypatch.setattr(health, name, _ok)


def test_all_ok(client, _all_ok):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body == {"status": "ok", "vectors": "ok", "supabase": "ok", "redis": "ok", "llm": "ok"}


def test_one_dep_down_is_degraded_not_500(client, monkeypatch, _all_ok):
    # Kill just the vector store: the app still serves, reports degraded, stays 200.
    monkeypatch.setattr(health, "_check_vectors", _boom)
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["vectors"] == "down"
    assert body["supabase"] == "ok"


def test_all_deps_down_is_503(client, monkeypatch):
    for name in ("_check_vectors", "_check_supabase", "_check_redis", "_check_llm"):
        monkeypatch.setattr(health, name, _boom)
    resp = client.get("/health")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "degraded"
    assert all(body[dep] == "down" for dep in ("vectors", "supabase", "redis", "llm"))


def test_livez_answers_without_touching_a_dependency(client, monkeypatch):
    from backend.api import health

    async def unexpected():
        raise AssertionError("/livez must not call a dependency")

    for name in [n for n in vars(health) if n.startswith("_check_")]:
        monkeypatch.setattr(health, name, unexpected)
    resp = client.get("/livez")
    assert (resp.status_code, resp.json()) == (200, {"status": "ok"})
