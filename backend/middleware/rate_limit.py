"""Redis-backed request quotas (ARCHITECTURE §7, spec E2 deliverables).

Ported from DocChat `middleware/rate_limit.py`. One real counter for E2:
crawl jobs/tenant/day, guarding `POST /admin/sources` (spec Req 1). The
message-rate helpers below are the "chat limits stub for E3" the spec calls
for — the Redis counter shape ARCHITECTURE §7 already specifies (30
messages/conversation/hour, 200 messages/tenant/day) is implemented here now
so E3 only has to call them from the chat endpoint, not design them.

All checks raise on rejection so callers can turn a rejection into a friendly
4xx in one place. A Redis OUTAGE is not a rejection: per "errors degrade,
never break", a quota check that can't reach Redis logs a warning and lets
the request proceed rather than surfacing a raw 500 — an unenforced quota
beats a broken request path.
"""

from __future__ import annotations

import hashlib
import logging
import time
from collections.abc import Awaitable, Callable

from fastapi import HTTPException, Request, status

from backend.ingestion.errors import IngestValidationError
from backend.utils.client_ip import client_ip
from backend.utils.config import get_settings
from backend.utils.redis_client import get_redis, hf_key

_log = logging.getLogger("helpflow.rate_limit")

_DAY_TTL_S = 24 * 3600
_HOUR_TTL_S = 3600


class RateLimitExceeded(Exception):
    """A chat-path rate limit was exceeded (E3 catches this into a 429)."""


# In-process counters, used only while Redis is unreachable: {key: (count, expires)}.
_local_counts: dict[str, tuple[int, float]] = {}
_MAX_LOCAL_KEYS = 10_000


def _hit_locally(key: str, window_s: int) -> int:
    now = time.monotonic()
    if len(_local_counts) >= _MAX_LOCAL_KEYS:
        for stale in [k for k, (_, expires) in _local_counts.items() if expires <= now]:
            del _local_counts[stale]
        if len(_local_counts) >= _MAX_LOCAL_KEYS:
            _local_counts.clear()
    count, expires = _local_counts.get(key, (0, 0.0))
    if expires <= now:
        count, expires = 0, now + window_s
    _local_counts[key] = (count + 1, expires)
    return count + 1


async def _hit(key: str, window_s: int) -> int:
    """Count one request in a fixed window and return the running total.

    These limits protect sign-in and other people's API keys, so a Redis outage
    falls back to per-process counting instead of "no limit". INCR and EXPIRE go
    in one round trip: a counter left without a TTL would block a caller forever.
    """
    try:
        count, _ = await get_redis().pipeline(("INCR", key), ("EXPIRE", key, window_s, "NX"))
        return int(count)
    except Exception as exc:  # noqa: BLE001 — any Redis failure means "count here instead"
        _log.warning("rate limit store unavailable; counting locally", extra={"error": str(exc)})
        return _hit_locally(key, window_s)


async def _enforce(key: str, *, limit: int, window_s: int) -> None:
    if await _hit(key, window_s) > limit:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many attempts. Please wait a while and try again.",
            headers={"Retry-After": str(window_s)},
        )


def limit_per_ip(scope: str, setting: str, window_s: int) -> Callable[[Request], Awaitable[None]]:
    """A route dependency: at most `Settings.<setting>` requests per IP per window."""

    async def dependency(request: Request) -> None:
        await _enforce(
            hf_key("rl", scope, "ip", client_ip(request)),
            limit=getattr(get_settings(), setting),
            window_s=window_s,
        )

    return dependency


async def check_login_email(email: str) -> None:
    """Limit sign-in attempts against one account, whatever address they come from."""
    digest = hashlib.sha256(email.encode()).hexdigest()[:32]  # keep the address out of Redis
    await _enforce(
        hf_key("rl", "login", "email", digest),
        limit=get_settings().RATE_LOGIN_PER_EMAIL_HOUR,
        window_s=_HOUR_TTL_S,
    )


async def check_and_increment_tenant_crawl(tenant_id: str) -> None:
    """Reject once a tenant has started `RATE_CRAWLS_PER_TENANT_DAY` crawl
    jobs today (spec Req 1). The TTL is set only on the first increment of the
    window so it expires ~24h after that first crawl, not after every one."""
    settings = get_settings()
    redis = get_redis()
    key = hf_key("crawls", tenant_id)
    try:
        count = await redis.incr(key)
        if count == 1:
            await redis.expire(key, _DAY_TTL_S)
    except Exception as exc:  # noqa: BLE001 — Redis outage must not break ingestion
        _log.warning("crawl rate check failed; allowing crawl", extra={"error": str(exc)})
        return
    if count > settings.RATE_CRAWLS_PER_TENANT_DAY:
        raise IngestValidationError(
            "crawl_limit_exceeded",
            f"This tenant has reached today's crawl limit "
            f"({settings.RATE_CRAWLS_PER_TENANT_DAY}/day). Try again tomorrow.",
            status_code=429,
        )


async def check_conversation_message_limit(conversation_id: str) -> None:
    """E3 stub: GET-only pre-check, must run before any LLM call — mirrors
    `check_question_limit` from DocChat. Reads without incrementing."""
    settings = get_settings()
    try:
        raw = await get_redis().get(hf_key("msgs", "convo", conversation_id))
    except Exception as exc:  # noqa: BLE001 — a Redis outage must not break chat
        _log.warning("conversation rate check failed; allowing", extra={"error": str(exc)})
        return
    count = int(raw) if raw else 0
    if count >= settings.RATE_MESSAGES_PER_CONVO_HOUR:
        raise RateLimitExceeded(
            f"This conversation has reached its hourly message limit "
            f"({settings.RATE_MESSAGES_PER_CONVO_HOUR}/hour)."
        )


async def increment_conversation_message_count(conversation_id: str) -> None:
    key = hf_key("msgs", "convo", conversation_id)
    try:
        count = await get_redis().incr(key)
        if count == 1:
            await get_redis().expire(key, _HOUR_TTL_S)
    except Exception as exc:  # noqa: BLE001 — a Redis outage must not break chat
        _log.warning("conversation message count increment failed", extra={"error": str(exc)})


def _tenant_daily_cap(plan: str | None) -> int:
    """plan='trial' clamps to `TRIAL_MESSAGES_DAILY`; 'premium' and the
    seeded 'demo' tenant (and any caller that doesn't know the plan yet —
    the E3-era stub callers) keep the v1 limit (spec E5 Req 4, §5.3)."""
    settings = get_settings()
    if plan == "trial":
        return settings.TRIAL_MESSAGES_DAILY
    return settings.RATE_MESSAGES_PER_TENANT_DAY


async def check_tenant_message_limit(tenant_id: str, plan: str | None = None) -> None:
    """GET-only pre-check for the tenant's daily message cap (spec E3 Req;
    plan-aware clamp added E5 Req 4)."""
    cap = _tenant_daily_cap(plan)
    try:
        raw = await get_redis().get(hf_key("msgs", "tenant", tenant_id))
    except Exception as exc:  # noqa: BLE001 — a Redis outage must not break chat
        _log.warning("tenant rate check failed; allowing", extra={"error": str(exc)})
        return
    count = int(raw) if raw else 0
    if count >= cap:
        raise RateLimitExceeded(f"This tenant has reached today's message limit ({cap}/day).")


async def increment_tenant_message_count(tenant_id: str) -> None:
    key = hf_key("msgs", "tenant", tenant_id)
    try:
        count = await get_redis().incr(key)
        if count == 1:
            await get_redis().expire(key, _DAY_TTL_S)
    except Exception as exc:  # noqa: BLE001 — a Redis outage must not break chat
        _log.warning("tenant message count increment failed", extra={"error": str(exc)})
