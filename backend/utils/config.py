"""Single source of truth for all configuration (spec E1 Req 1).

CLAUDE.md invariant #8: every model ID, key, url, limit, and threshold reaches
the code from an environment variable *through this module* — never `os.getenv`
elsewhere, never a hardcoded model string in agent code. Values mirror
ARCHITECTURE.md §4 (models), §7 (interfaces / rate limits), and §9 (infra).

Ported from MyShiva/DocChat `config.py` and extended for HelpFlow's fusion:
Supabase stage machine (LeadFlow), the escalation threshold, crawl caps, the
sensitive-intent set, the admin/handoff tokens, and the per-widget rate limits.
"""

import logging
from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_log = logging.getLogger("helpflow.config")

# Keys that MUST be present before prod traffic. The LLM gateways, the data stores
# (Postgres, cache, and Qdrant if it holds the vectors), and the admin secret are
# load-bearing: a prod box that can neither reach a model, persist a conversation nor
# rate-limit is broken. n8n is optional; its secret is required once its URL is set.
REQUIRED_IN_PROD: tuple[str, ...] = (
    "OPENROUTER_API_KEY",
    "GROQ_API_KEY",
    "SUPABASE_DB_URL",
    "UPSTASH_URL",
    "UPSTASH_TOKEN",
    "ADMIN_TOKEN",
    "JWT_SECRET",
)


class Settings(BaseSettings):
    """Typed, env-backed settings. Reads `.env` if present (dev only)."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- Runtime ---------------------------------------------------------
    ENV: str = "dev"
    # Comma-separated allowed origins for the widget/console (CORS). The widget
    # is embedded on arbitrary client sites, so this is permissive in the demo
    # ("*") but overridable per deploy.
    FRONTEND_ORIGIN: str = "*"

    # --- Demo-mode models: THE place to change them (env overrides, no code
    # edits). Free-tier, open-weight models only (ARCHITECTURE §4.3). Providers
    # retire models at short notice; `python -m backend.scripts.check_models`
    # compares these and the BYOK catalog with the live provider lists.
    # BYOK requests ignore these entirely (`llm/runconfig.py`).
    # Two different Groq models on purpose: Groq limits tokens per minute for each model
    # (8,000 on the free plan, about two answers), so together they serve twice as much.
    DEMO_REWRITER_MODEL: str = "groq/openai/gpt-oss-20b"
    DEMO_ANSWERER_MODEL: str = "groq/openai/gpt-oss-120b"
    # Comma-separated, tried in order after the primary. Keep two providers in
    # the list so an outage of one still leaves an answer.
    DEMO_FALLBACK_MODELS: str = (
        "groq/openai/gpt-oss-20b,openrouter/google/gemma-4-31b-it:free,groq/openai/gpt-oss-120b"
    )
    # `local/...` runs on this server's CPU (utils/local_embeddings.py): no key and no
    # quota. In December 2026 the free embedding models of OpenRouter stopped answering.
    # A provider model must return 384 dimensions. Changing it needs a re-crawl: vectors
    # from two models are not comparable.
    DEMO_EMBED_MODEL: str = "local/bge-small-en-v1.5"
    LOCAL_MODEL_DIR: str = "models"  # the image ships the model (Dockerfile)

    # --- Provider credentials (demo mode only; BYOK keys arrive per-request) --
    OPENROUTER_API_KEY: str | None = None  # primary gateway (chat + embeddings)
    GROQ_API_KEY: str | None = None  # diverse failover provider
    GEMINI_API_KEY: str | None = None  # optional: not used by demo mode (Groq/OpenRouter only)

    # --- Demo-mode shared daily budget (Upstash `hf:demo:{yyyymmdd}:*`, spec E4
    # Req 6) — checked BEFORE every demo-mode provider call; BYOK never counts
    # against these.
    DEMO_CHAT_DAILY: int = 130  # model calls; Groq allows 100 a day for each of the two models
    DEMO_EMBED_DAILY: int = 100  # only for a provider model; local embedding is not counted

    # --- FlashRank cross-encoder rerank (spec E4 Req 1, ~4MB ONNX, CPU) -------
    RERANK_ENABLED: bool = True
    RERANK_CACHE_DIR: str = "/tmp"  # the image ships the model here (Dockerfile)

    # --- Vectors ----------------------------------------------------------
    # "qdrant", or "pgvector" to keep them in the Postgres database below
    # (utils/vector_store.py). Changing it needs a re-crawl.
    VECTOR_STORE: Literal["qdrant", "pgvector"] = "qdrant"
    QDRANT_URL: str | None = None
    QDRANT_API_KEY: str | None = None
    QDRANT_COLLECTION: str = "helpflow_chunks_384"

    # --- Postgres -------------------------------------------------------
    # Any Postgres 15+ works; the name dates from Supabase. Neon: the DIRECT
    # connection string (host without `-pooler`). Supabase: the SESSION POOLER.
    # It must connect as the role that owns the tables, which bypasses RLS.
    # Browsers never talk to the database (sql/007).
    SUPABASE_DB_URL: str | None = None

    # --- Cache / rate limits (Upstash Redis, `hf:` prefix) ---------------
    UPSTASH_URL: str | None = None
    UPSTASH_TOKEN: str | None = None

    # --- Shared secrets (ARCHITECTURE §7) --------------------------------
    # ADMIN_TOKEN gates the owner /admin/* routes (simple bearer per the demo).
    # HANDOFF_TOKEN is the X-Handoff-Token the brain sends n8n and n8n checks.
    ADMIN_TOKEN: str | None = None
    HANDOFF_TOKEN: str | None = None
    # Where the brain POSTs the handoff webhook (n8n WF-H). Optional at boot; a
    # missing url degrades the escalate path to "logged, not notified" (E4).
    N8N_HANDOFF_URL: str | None = None

    # --- Accounts / JWT (E5, ARCHITECTURE §7.1) ---------------------------
    # HS256 signing key for our OWN JWT (never a third-party auth provider).
    JWT_SECRET: str | None = None
    JWT_TTL_DAYS: int = 7

    # --- Premium gate (E5, ARCHITECTURE §3.0/§5.3/§7.2) -------------------
    # Raj's contact links on the 403 gate payload — env, never hardcoded
    # (invariant #8). LEAD_TOKEN is the X-Lead-Token shared with n8n WF-P
    # (E6); N8N_PREMIUM_LEAD_URL follows N8N_HANDOFF_URL's degrade pattern —
    # optional at boot, a missing url just skips the best-effort notify (the
    # premium_leads row is the source of truth either way).
    RAJ_LINKEDIN_URL: str | None = None
    RAJ_WHATSAPP_URL: str | None = None
    RAJ_EMAIL: str | None = None
    LEAD_TOKEN: str | None = None
    N8N_PREMIUM_LEAD_URL: str | None = None
    PREMIUM_CONTACT_DAILY_PER_IP: int = 3

    # --- Trial caps (E5, ARCHITECTURE §5.3) -------------------------------
    # plan='trial' workspaces clamp to these; plan='premium' (and the seeded
    # plan='demo' tenant) use the v1 limits above (MAX_PAGES / RATE_MESSAGES_
    # PER_TENANT_DAY) unclamped.
    MAX_TRIAL_PAGES: int = 25
    TRIAL_MESSAGES_DAILY: int = 40

    # --- Tunables (ARCHITECTURE §4/§7/§9) --------------------------------
    # Hard ceiling on acquiring a pooled Postgres connection (invariant #7,
    # fail-fast). 5s is right for Railway->Supabase (same-cloud, low latency);
    # WSL2's local dev network path to Supabase needs more headroom under a
    # concurrent-connection burst (e.g. the ingestion crawler's parallel page
    # inserts) — override via env locally, never in prod.
    DB_ACQUIRE_TIMEOUT_S: float = 5.0
    # Same story as DB_ACQUIRE_TIMEOUT_S above — 2s is right for Railway->Qdrant
    # (same-cloud); override locally for WSL2's slower network path.
    QDRANT_TIMEOUT_S: float = 2.0
    MAX_CONCURRENT_LLM_CALLS: int = 8
    MAX_PAGES: int = 50  # crawl cap per source (ARCHITECTURE §3.1)
    CHUNK_TOKENS: int = 450
    CHUNK_OVERLAP: int = 80
    EMBED_BATCH_SIZE: int = 100
    # Escalation: best cosine below this ⇒ low_relevance ⇒ escalate not guess
    # (ARCHITECTURE §3.2 STEP 3/4, invariant #1). Grounded-or-handoff.
    RELEVANCE_THRESHOLD: float = 0.30
    # The local model scores unrelated texts higher, so it needs its own value. Measured
    # with `scripts/calibrate_relevance.py`, and set low on purpose: short searches such as
    # "opening hours" score only 0.54. Questions that share words with the pages ("tax
    # return help", 0.64) pass at any usable value; there the answer prompt has to refuse.
    LOCAL_RELEVANCE_THRESHOLD: float = 0.53
    # Intents that ALWAYS reach a human (ARCHITECTURE §3.2). Comma-separated in
    # env; read the parsed form via `sensitive_intents`.
    SENSITIVE_INTENTS: str = "refund,complaint,cancel,human"

    # --- Rate limits (ARCHITECTURE §7; enforced in E2/E3 middleware) -----
    RATE_MESSAGES_PER_CONVO_HOUR: int = 30
    RATE_MESSAGES_PER_TENANT_DAY: int = 200
    RATE_CRAWLS_PER_TENANT_DAY: int = 4
    # Per caller IP (`utils/client_ip.py`), except the per-email login limit,
    # which slows down password guessing spread over many addresses.
    RATE_LOGIN_PER_IP_15MIN: int = 20
    RATE_LOGIN_PER_EMAIL_HOUR: int = 50
    RATE_REGISTER_PER_IP_HOUR: int = 10
    RATE_KEY_VALIDATE_PER_IP_HOUR: int = 30
    RATE_MESSAGES_PER_IP_HOUR: int = 60
    # The header your hosting proxy sets to the real client address (Render:
    # CF-Connecting-IP, Railway: X-Real-IP). Leave empty when nothing sits in
    # front of the app: clients could forge it.
    CLIENT_IP_HEADER: str = ""
    MAX_REQUEST_BYTES: int = 256 * 1024

    @property
    def demo_fallback_models(self) -> list[str]:
        return [part.strip() for part in self.DEMO_FALLBACK_MODELS.split(",") if part.strip()]

    @property
    def sensitive_intents(self) -> frozenset[str]:
        """The sensitive-intent set the escalation decision consumes (§3.2).

        Parsed from the comma-separated `SENSITIVE_INTENTS` env so the retarget
        surface (ARCHITECTURE §6) stays a one-line config edit.
        """
        return frozenset(
            part.strip().lower() for part in self.SENSITIVE_INTENTS.split(",") if part.strip()
        )

    @model_validator(mode="after")
    def _require_keys_in_prod(self) -> "Settings":
        """Fail fast in prod on any missing required key; warn-only in dev.

        Errors degrade, never break (CLAUDE.md invariant #7): a half-configured
        *dev* box still boots so the developer can work on the parts that are
        wired up. A half-configured *prod* box must never accept traffic.
        """
        if self.ENV == "prod" and not self.CLIENT_IP_HEADER:
            _log.warning(
                "CLIENT_IP_HEADER is not set: behind a proxy, all visitors share one rate limit."
            )
        required = REQUIRED_IN_PROD
        if self.N8N_HANDOFF_URL:
            required += ("HANDOFF_TOKEN",)
        if self.VECTOR_STORE == "qdrant":
            required += ("QDRANT_URL", "QDRANT_API_KEY")
        missing = [k for k in required if not getattr(self, k)]
        if not missing:
            return self
        if self.ENV == "prod":
            raise ValueError(f"Missing required config in prod: {', '.join(missing)}")
        _log.warning(
            "Config incomplete (ENV=%s): missing %s — dev boot continues.",
            self.ENV,
            ", ".join(missing),
        )
        return self


@lru_cache
def get_settings() -> Settings:
    """Lazily-built, cached settings singleton."""
    return Settings()
