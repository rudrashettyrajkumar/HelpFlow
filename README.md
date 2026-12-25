# HelpFlow

**An AI customer-support agent that knows when to get a human.**

Point it at your website. It crawls the pages, answers customer questions **with
citations** back to your own content, and — this is the part that matters — when it
isn't confident, or a customer wants a refund, or just says "let me talk to a
person," it **hands off instead of guessing**. A human takes over the live
conversation from an agent inbox, in the same chat window the customer is already in.
An owner dashboard shows the deflection rate and a "gap report" of the questions your
docs don't answer yet.

It runs on free-tier accounts. Without your own API key, it uses a shared demo mode with
a daily budget. [`SETUP.md`](SETUP.md) takes you from clone to a working chat.

---

## The two things this project proves

**1. It won't lie to your customers.** Grounded-or-handoff is not a feature toggle —
it's the architecture. The escalation decision is a deterministic function, not an LLM
call (see [Ethics & safety](#ethics--safety-grounded-or-handoff) below), so it can't be
prompted around, and it's covered by tests, not vibes.

**2. You can try it on your own site before you trust me with a dollar.** Register,
paste a URL, watch it crawl, chat with it — all before you've entered a card number or
even an API key. If you want your own model instead of the shared demo pool, your key
is never stored on my server (see [BYOK trust](#byok-trust-your-key-is-never-stored)).

## Three tiers, honestly explained

| Tier | Whose key / cost | Models | Who it's for |
|---|---|---|---|
| **Demo mode** (default) | Mine — shared free-tier Groq + OpenRouter keys, ₹0 | Free open-source only (GPT-OSS, Gemma 4) | "Just let me try it" |
| **Free BYOK** | Yours — a free Groq/OpenRouter key, no card | Curated open-source catalog (GPT-OSS, Gemma 4, Nemotron) | Want your own quota, still ₹0 |
| **Paid BYOK** | Yours — OpenRouter/OpenAI/Gemini/Anthropic | Full picker, incl. Claude and GPT | Production-grade answers on your own billing |

Every account gets **2 trial workspaces**, no strings, enforced server-side. Want a
third, or a managed deployment for your business → the app asks you to talk to me
(LinkedIn / WhatsApp / email — the "premium gate", see
[CASE-STUDY.md](CASE-STUDY.md)).

## Architecture at a glance

```mermaid
flowchart LR
    subgraph Visitor
        W["Chat widget<br/>(Cloudflare Pages)"]
        P["Portal — landing, wizard,<br/>Model Studio, console<br/>(Vercel)"]
    end
    subgraph Brain["FastAPI brain (Railway)"]
        RAG["RAG + LangGraph<br/>support graph"]
        AUTH["Auth, trials,<br/>demo budget"]
    end
    subgraph Nerves["n8n — nervous system (Railway)"]
        WFH["WF-H handoff notify"]
        WFP["WF-P premium lead"]
        WFO["WF-O SLA sweep + digest"]
    end
    Q[(pgvector or Qdrant<br/>vectors)]
    S[(Supabase<br/>conversations, users)]
    R[(Upstash Redis<br/>rate limits, budget)]
    SL[Slack]
    GM[Gmail]

    W <-->|SSE stream| RAG
    P <-->|REST + JWT| AUTH
    RAG --> Q
    RAG --> S
    RAG --> R
    RAG -->|webhook| WFH
    AUTH -->|webhook| WFP
    WFH --> SL
    WFH --> GM
    WFP --> SL
    WFP --> GM
    WFO --> SL
    WFO --> GM
    WFO --> S
```

Two backends, one thin webhook boundary (`docs/ARCHITECTURE.md` §2):

- **FastAPI brain** (`backend/`) — RAG retrieval, streaming grounded answers, the
  escalation *decision* (deterministic, no LLM), auth/trials/demo-budget, and the
  conversation store. Anything real-time or transactional.
- **n8n nervous system** (`workflows/`, `snippets/`) — human-agent alerts, business
  hours, the hourly SLA sweep + daily ops digest, premium-lead notify, (optional)
  WhatsApp. Anything "when X, notify/route" — n8n never makes an LLM call.

Stores: **Postgres** (conversations, the guarded stage machine, masked views the console
reads through the API) · a **vector store** (tenant-filtered at one choke point):
`VECTOR_STORE=pgvector` keeps the vectors in the same Postgres, `qdrant` in Qdrant. The
public demo is set up for pgvector on Neon; the same tests run against both stores
· **Upstash Redis** (`hf:` rate limits, demo-budget counters). Models: **LangChain +
LangGraph** — provider construction lives in exactly one file
(`backend/llm/factory.py`), every agent calls through one gateway
(`backend/llm/gateway.py`), the conversation flow is a `StateGraph`
(`backend/graph/support_graph.py`).

## Ethics & safety: grounded-or-handoff

This is the non-negotiable core (`docs/ARCHITECTURE.md` §5.6), and it's why the demo is
built to be poked at, not just watched:

- **The escalation decision is deterministic — not an LLM call.** It fires on: the
  route model says "handoff," the best retrieved chunk scores below
  `RELEVANCE_THRESHOLD`, or two consecutive low-confidence turns. None of that runs
  through a prompt that could be argued with.
- **Clear refund requests always go to a human.** Fixed word checks catch them even when the
  model labels the message wrongly. Complaints, cancellations and "let me talk to a person"
  go to a human too; there the model's label decides, with word checks for the most common
  wordings of the first two. Each workspace can change the list.
- **Questions about the return rules may be answered** ("Can I return a shelf?"), but only
  with a source from your pages and without deciding a case. The answer is checked before it
  is shown; any doubt goes to a human (`backend/agents/return_rules.py`).
- **The AI never talks over a human.** Once a conversation is `human_assigned`, the AI
  produces zero output until the human hands it back.
- **PII is masked on every dashboard view** — customer emails render as `j***@x.com` in
  the console. The browser has no database access at all: the console reads through the
  API, which checks that you own the workspace.
- **It never impersonates a human.** The handoff message says so explicitly.

## BYOK trust: your key is never stored

Your key does pass through my server, because the backend makes the model call. What
matters is what happens to it there:

- Your key lives in **your browser's localStorage**. It's sent per-request as an
  `X-LLM-Key`/`X-Embed-Key` header, parsed in exactly one file
  (`backend/llm/runconfig.py`), and never written to a database, a log line, or an
  error message. Tests check the logs and the responses for this.
- The portal's live preview hands the key to the widget with an origin-checked
  `postMessage`, never in a URL.
- `POST /api/models/validate` does a real 1-token probe so you see "key works ✓"
  before you commit to it — no blind trust either direction.
- **The honest limitation** (this is §4.4 of the architecture doc, and it's here
  because a limitations section that only lists comfortable limitations isn't one):
  BYOK covers *your own browser session* — the portal preview, your own testing. A
  widget embedded on someone else's website, or a WhatsApp conversation, has no
  browser to hold a key in, so those always run demo mode. A real production
  deployment would need a server-side key vault (Supabase Vault / KMS) to let an
  embedded widget use the owner's key safely. That is deliberately out of scope here:
  not storing keys at all is simpler to trust in a public demo.

## Honest limitations

- **BYOK doesn't cover embedded/WhatsApp traffic** — see [BYOK trust](#byok-trust-your-key-is-never-stored)
  above (§4.4). A real vault is the fix; deliberately not built here.
- **One global business-hours window**, not per-tenant — every tenant shares
  `$env.BUSINESS_HOURS`/`$env.BUSINESS_TZ`. Fine for a single-operator demo; a real
  multi-tenant SaaS would move this into the schema.
- **The demo-mode model lineup is Raj's editorial pick**, refreshed periodically by
  hand (`backend/llm/catalog.py`). `python -m backend.scripts.check_models` reports
  models that providers have retired; CI runs it weekly.
- **No re-crawl-with-a-different-embedding-model UI yet.** The backend returns a clean
  409 (`embed_mismatch`) if you try, but the "start over" flow the error message
  describes doesn't have a screen — you'd re-create the workspace today.
- **Gap clustering is a batch job**, not real-time — `backend/scripts/cluster_gaps.py`
  runs on demand/cron, not on every escalation.

## Try it locally

Quick reference — commands only, assumes accounts already exist:

```bash
python -m venv .venv && source .venv/bin/activate
pip install --require-hashes -r requirements-dev.lock
cp .env.example .env          # fill in the blanks — see the comment on every var

uvicorn backend.main:app --reload      # → http://localhost:8000/health
pytest                                 # with TEST_DATABASE_URL set, vector search also runs on a real Postgres
ruff check .

python -m backend.scripts.create_collection            # idempotent vector store setup
SUPABASE_DB_URL=... scripts/apply-sql.sh --assert       # schema + views + RLS + assertions

cd widget && npm install && npm run dev      # chat widget, Vite dev server
cd portal && npm install && npm run dev      # landing/wizard/console, Next.js dev server
```

**First time, or want to see it working end-to-end with real sample data?**
[`SETUP.md`](SETUP.md) is the full walkthrough — free-account signup links, a seeded
demo tenant with real crawled content, and a step-by-step tour of the widget, wizard,
Model Studio, and console.

Full production deploy (Railway/Vercel/Cloudflare/UptimeRobot, numbered checklists):
[`docs/runbook.md`](docs/runbook.md).

## Repository layout

```
backend/    FastAPI brain — llm/ (BYOK factory+gateway), graph/ (LangGraph), agents/,
            ingestion/, api/, services/ (trials, demo budget), prompts/, tests/
sql/        001-007 migrations · assert_*.sql
scripts/    apply-sql.sh · export-workflows.mjs · check-sync.mjs
workflows/  wf-handoff · wf-premium-lead · wf-ops (n8n exports)
snippets/   n8n Code-node JS — source of truth, checked against workflows/ by check-sync.mjs
widget/     embeddable chat bubble (React + Vite)         portal/  Next.js 16 — landing,
                                                                     wizard, Model Studio, console
docs/       ARCHITECTURE.md · BUILD-PROMPTS.md · specs/ · runbook.md · CASE-STUDY.md · LOOM-SCRIPT.md
```

## The reuse story

HelpFlow is deliberately built from pieces of the other two projects in this portfolio,
not from scratch — see [CASE-STUDY.md](CASE-STUDY.md) for the full story of how a RAG
engine, an orchestration pattern, and a BYOK layer, each proven once, composed into a
product with a built-in lead form.

---

Built by Raj — freelance AI/automation engineer specializing in production RAG systems
and AI agents. LinkedIn / WhatsApp / email links are on the portal's premium gate.
