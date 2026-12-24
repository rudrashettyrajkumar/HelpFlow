"""Settings that decide whether the app starts on the free hosting plan."""

import pytest

from backend.utils.config import REQUIRED_IN_PROD, Settings
from backend.utils.supabase_client import clean_dsn

_PROD = {"ENV": "prod", "VECTOR_STORE": "pgvector", **dict.fromkeys(REQUIRED_IN_PROD, "x")}


def test_prod_starts_without_n8n(monkeypatch):
    monkeypatch.delenv("HANDOFF_TOKEN", raising=False)
    Settings(_env_file=None, **_PROD)


def test_the_handoff_secret_is_required_once_n8n_is_configured(monkeypatch):
    monkeypatch.delenv("HANDOFF_TOKEN", raising=False)
    with pytest.raises(ValueError, match="HANDOFF_TOKEN"):
        Settings(_env_file=None, N8N_HANDOFF_URL="https://n8n.example", **_PROD)


def test_qdrant_settings_are_required_only_when_qdrant_is_used(monkeypatch):
    monkeypatch.delenv("QDRANT_URL")
    Settings(_env_file=None, **_PROD)
    with pytest.raises(ValueError, match="QDRANT_URL"):
        Settings(_env_file=None, **{**_PROD, "VECTOR_STORE": "qdrant"})


@pytest.mark.parametrize(
    ("given", "used"),
    [
        (
            "postgresql://u:p%40s@h.neon.tech/db?sslmode=require&channel_binding=require",
            "postgresql://u:p%40s@h.neon.tech/db?sslmode=require",
        ),
        ("postgresql://u:p@h/db?channel_binding=require", "postgresql://u:p@h/db"),
        ("postgresql://u:p@h:5432/db", "postgresql://u:p@h:5432/db"),
        (None, None),
    ],
)
def test_neon_connection_string_is_accepted_as_copied(given, used):
    assert clean_dsn(given) == used
