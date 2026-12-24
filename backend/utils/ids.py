"""Validation for ids that arrive from clients."""

from __future__ import annotations

import uuid


def is_uuid(value: object) -> bool:
    """True only for a UUID in its canonical form (lowercase, hyphenated).

    Postgres raises on a malformed id, which would surface as a 500. It also
    accepts other spellings of the same id (uppercase, braces); those must be
    refused, because rate-limit counters are keyed by the text, and a second
    spelling would get a second quota.
    """
    text = str(value)
    try:
        return str(uuid.UUID(text)) == text
    except ValueError:
        return False
