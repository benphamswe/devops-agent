# DevSec Agent

> Final-year thesis — DevSecOps system that embeds a multi-agent AI into the CI/CD pipeline. Ingests SAST/SCA findings automatically, analyzes them with LangGraph agents, lets developers triage via Slack, and opens GitHub fix PRs autonomously.

No frontend required. Developers work entirely in Slack.

---

## Table of Contents

- [Overview](#overview)
- [System Architecture](#system-architecture)
- [Features](#features)
- [Tech Stack](#tech-stack)
- [Setup & Run](#setup--run)
- [Environment Variables](#environment-variables)
- [Directory Structure](#directory-structure)

---

## Overview

The system follows the **Shift Left Security** philosophy — detect vulnerabilities as early as possible in the development lifecycle, rather than waiting until production.

When a developer pushes code to GitHub, the CI/CD pipeline runs **Trivy + Semgrep + Snyk + Gitleaks** in parallel. Results are pulled by **DevSec Agent** via webhook (fallback: periodic polling), normalized from SARIF/JSON, enriched with CWE/CVSS/OWASP metadata, PII-scrubbed, SHA-256 deduplicated, stored in **PostgreSQL**, and immediately notified to **Slack**.

Unlike traditional ChatOps systems, DevSec Agent uses a **LangGraph multi-agent graph** — a keyword router dispatches each message to the right specialist, and each agent reasons and calls tools autonomously.

```
Developer: "any critical findings not yet reviewed? which one is easiest to fix?"

AnalysisAgent: [calls list_findings(severity=critical, status=pending_review)]
             → "3 critical findings: #12 SQL Injection, #15 Hardcoded Secret, #18 XSS.
                Easiest to fix is #15 (hardcoded secret). Should I create a fix PR?"
```

---

## System Architecture

```
+------------------------------------------------------------------+
|                       Developer Workflow                          |
|                    git push -> GitHub repo                        |
+---------------------------+--------------------------------------+
                            | trigger
                            v
+------------------------------------------------------------------+
|              GitHub Actions CI/CD (essay repo)                    |
|                                                                  |
|   +----------+  +----------+  +----------+  +--------------+    |
|   |  Trivy   |  | Semgrep  |  |   Snyk   |  |  Gitleaks    |    |
|   |(fs+image)|  |  (SAST)  |  |  (SCA)   |  |  (secrets)   |    |
|   +----+-----+  +----+-----+  +----+-----+  +------+-------+    |
|        +--------------------+-------------------+               |
|                    SARIF / JSON artifacts                        |
|              POST /webhook/pipeline-complete                     |
+---------------------------+--------------------------------------+
                            | webhook (+ poller fallback every 5 min)
                            v
+------------------------------------------------------------------+
|                    DevSec Agent (FastAPI)                         |
|                                                                  |
|  Webhook Handler -> asyncio background task                      |
|       |                                                          |
|  GitHub API -> Download artifacts (ZIP, 50 MB Zip Bomb guard)    |
|       |                                                          |
|  Normalizer  -- SARIF / Trivy JSON / DepCheck JSON / SpotBugs    |
|       |                                                          |
|  Enricher    -- CWE name · CVSS score · OWASP Top 10 2021       |
|       |                                                          |
|  Guardrails L3 -- PII scrub (email, IP, secrets)                 |
|       |                                                          |
|  Dedup -- SHA-256(rule_id | file_path | message[:200])           |
|       |                                                          |
|  PostgreSQL 17 -- INSERT findings                                |
|       |                                                          |
|  Slack notify -- critical/high -> #security-alerts               |
|                                                                  |
|  +------------------------------------------------------------+  |
|  |           LangGraph Multi-Agent System                      |  |
|  |                                                            |  |
|  |  Slack message -> Guardrails L4 (injection check)          |  |
|  |       |                                                    |  |
|  |  Keyword Router (regex, 0 LLM API calls)                   |  |
|  |       |       \                                            |  |
|  |  LLM Supervisor (multi-keyword paths)                      |  |
|  |       |                                                    |  |
|  |  +----------+ +-----------+ +---------+ +----------+      |  |
|  |  |Analysis  | |Remediation| | Audit   | | Triage   |      |  |
|  |  |Agent     | |Agent      | | Agent   | | Agent    |      |  |
|  |  +----------+ +-----------+ +---------+ +----------+      |  |
|  |  +---------------+  +-----------------------------------+  |  |
|  |  |DataAnalysis   |  | Reflection node (self-critique)   |  |  |
|  |  |Agent          |  +-----------------------------------+  |  |
|  |  +---------------+                                        |  |
|  |                        |                                  |  |
|  |             LLM Factory (get_llm())                       |  |
|  |             LLM_PROVIDER=deepseek|gemini|openai|...       |  |
|  +------------------------------------------------------------+  |
|                                                                  |
|  Slack Interface (Socket Mode -- no public URL required)         |
|  /findings  /explain  /approve  /revoke  /secstats              |
+------------------------------------------------------------------+
         |                              | create_fix_pr
         v                              v
+--------------------+        +-------------------------+
|   PostgreSQL 17    |        |       GitHub API         |
| findings + audit   |        | branch -> commit -> PR   |
+--------------------+        +-------------------------+
```

---

## Features

### Ingest & Dedup

- Webhook receives `run_id` from GitHub Actions and pulls artifacts in a background task.
- **GitHub Poller**: fallback poll every 5 minutes, fetches only runs newer than `MAX(github_run_id)` in DB.
- Parses **SARIF 2.1.x** (Semgrep, CodeQL, Trivy), **Trivy JSON**, **DepCheck JSON**, **SpotBugs XML** — each file isolated.
- SHA-256 dedup: `hash(rule_id | file_path | message[:200])` — no duplicate rows even across multiple pipeline runs.

### Enrichment

- **CWE name** — lookup via `cwe2` library.
- **OWASP Top 10 2021** — 80+ CWE-to-category mappings (A01-A10).
- **CVSS score** — preserved if provided by the tool; falls back to severity label.

### Guardrails (4 layers)

| Layer | Where     | What                                                  |
| ----- | --------- | ----------------------------------------------------- |
| L1    | webhook   | `X-Webhook-Token` authentication                      |
| L2    | FastAPI   | Pydantic schema validation                            |
| L3    | processor | PII scrub (email, IP, secrets via detect-secrets)     |
| L4    | agent     | Prompt injection guard (8 patterns) + 2000 char limit |

### LangGraph Multi-Agent + Conversation Memory

Six specialist agents, each a compiled ReAct subgraph with its own system prompt and restricted tool set:

- **AnalysisAgent** — `list_findings`, `get_finding`, `get_stats`, `find_similar_findings`, `correlate_findings`
- **RemediationAgent** — `get_finding`, `create_fix_pr`, `verify_fix`
- **AuditAgent** — `get_finding`, `approve_finding`, `revoke_finding`
- **TriageAgent** — `get_finding`, `get_code_context`, `find_similar_findings`, `triage_finding`, `correlate_findings`
- **PentestAgent** — active reconnaissance and vulnerability scanning
- **DataAnalysisAgent** — statistical analysis, trend charts, severity breakdowns

Routing is a two-stage process:

1. **Fast path (0 LLM calls)**: regex keyword matching routes single-intent messages instantly.
2. **LLM supervisor**: two or more matching keyword categories are resolved by an LLM router that returns an ordered agent list. The primary agent runs first; remaining agents are queued and drained one by one.

**AsyncPostgresSaver checkpointing** — every Slack thread has its own persistent conversation memory. Agents understand "it", "that one", and natural follow-up questions across sessions.

The checkpointer uses two dedicated `AsyncConnectionPool` instances (`psycopg_pool`) with `min_size`/`max_size`/`timeout` configured, and both pools are closed cleanly on FastAPI shutdown. Checkpoints are written with `durability="async"` so persistence overlaps with the next graph step rather than blocking it.

Rate-limit retry: 3 attempts with 60-second backoff on HTTP 429 from LLM providers.

### Agent Intelligence

- **Autonomous triage** — reads source code around the finding plus retrieved historical precedents (RAG) and produces a verdict: `likely_true_positive` / `likely_false_positive` / `uncertain` with a written reason. Verdict is a suggestion only — status change requires human confirmation (HITL).
- **Fix-PR verification** — after `create_fix_pr`, verifies the dependency was bumped to the correct patched version or that the code region changed (GitHub API only, no re-scan).
- **Hybrid RAG over findings history** — retrieves similar resolved findings by fusing pgvector cosine search and full-text lexical search using **Reciprocal Rank Fusion (RRF)**. Both retrievers run in parallel; scores are merged as `1 / (60 + rank + 1)` per list. A similarity threshold (`min_score=0.6`) filters low-confidence dense results before fusion. Falls back to lexical-only if no embedding key is configured.

  The retrieval strategy is defined by the `FindingRetriever` ABC port (Clean Architecture). The concrete `HybridFindingRetriever` is wired in `infrastructure/graph/tools.py`; use cases depend only on the port interface.

- **Cross-finding correlation** — groups findings by shared root cause (same CWE/module/rule family) to reduce duplicate noise.
- **Reflection node** — after each specialist completes, a self-critique step evaluates whether the answer is complete and may route back to the specialist for one retry.

See [`docs/spec/`](./docs/spec/README.md) for detailed specs and [`docs/adr/`](./docs/adr/0001-agent-intelligence-layering.md) for architecture decisions.

### Pluggable LLM Provider Factory

- **DeepSeek** (default, paid tier)
- **Gemini 2.5 Flash** (OpenAI-compat endpoint)
- **OpenAI GPT-4o**
- **Anthropic Claude**

Switch provider with a single line in `.env`, no code changes required.

### Auto Fix PR (`create_fix_pr`)

- **Dependency CVE**: parses package + version, locates `package.json`, bumps the version, commits, opens PR.
- **Code finding**: LLM generates fixed content, commits the patch, opens PR.
- Branch convention: `fix/devsec-{id}-{rule_id_slug}`.

### PR Review Bot

- Developer opens a PR on GitHub → webhook → `POST /webhook/github`.
- HMAC-SHA256 signature verification (prevents spoofing).
- Queries findings matching files changed in the PR.
- LLM generates a review comment: severity, file, suggested fix, merge recommendation.
- Comment posted to the PR automatically in under 30 seconds.

### Slack-native Interface

- **Socket Mode** — no public URL or exposed port required.
- Thread replies do not require tagging the bot.
- 5 slash commands: `/findings`, `/explain`, `/approve`, `/revoke`, `/secstats`.
- DM the bot for a personal DevSecOps assistant.

---

## Tech Stack

| Layer               | Technology                                                                              |
| ------------------- | --------------------------------------------------------------------------------------- |
| **Runtime**         | Python 3.13                                                                             |
| **Web framework**   | FastAPI 0.115 + Uvicorn                                                                 |
| **Database**        | PostgreSQL 17 + pgvector (asyncpg, TIMESTAMPTZ)                                         |
| **ORM / Migration** | SQLAlchemy 2.0 async + Alembic                                                          |
| **Agent framework** | LangGraph (ReAct subgraphs, supervisor routing, AsyncPostgresSaver + AsyncPostgresStore) |
| **RAG**             | Hybrid RRF (pgvector cosine + lexical), Gemini text-embedding-004, min_score threshold   |
| **LLM providers**   | DeepSeek, Gemini, OpenAI, Anthropic (factory pattern)                                   |
| **Slack**           | slack-bolt Socket Mode                                                                  |
| **HTTP client**     | httpx (async)                                                                           |
| **Enrichment**      | cwe2 + OWASP Top 10 2021 mapping                                                        |
| **Guardrails**      | detect-secrets + regex PII scrub + 8-pattern injection guard                            |
| **Observability**   | Arize Phoenix (OpenTelemetry tracing via LangChainInstrumentor)                         |
| **Container**       | Docker + Docker Compose (3 services: db, migrate, app)                                  |

---

## Setup & Run

### Prerequisites

- Docker Desktop 4.x+
- GitHub PAT (scopes: `repo`, `workflow`)
- API key for one LLM provider (DeepSeek recommended)
- Slack App (Socket Mode enabled, Bot Token, App-Level Token)

### Docker Compose (recommended)

```bash
# 1. Configure
cp .env.example .env    # fill in required variables

# 2. Run
docker compose up --build

# 3. Verify
curl http://localhost:8000/health
# -> {"status":"ok"}
```

Docker Compose handles: PostgreSQL (`pgvector/pgvector:pg17`) -> Alembic migration (`CREATE EXTENSION vector` included) -> FastAPI + Slack Socket Mode + GitHub Poller.

### Local (without Docker)

> The DB requires the **pgvector** extension. The easiest approach is to run only the `db` container from Docker Compose (`pgvector/pgvector:pg17` includes the extension). Migration must run before the app — migration `0004` creates the `vector` extension and adds the `embedding` column.

```fish
# 1. Install uv (if not already installed)
curl -LsSf https://astral.sh/uv/install.sh | sh
source $HOME/.local/bin/env.fish    # or open a new terminal; verify: uv --version

# 2. Python 3.13 + venv
uv python install 3.13
uv venv --python 3.13 .venv
source .venv/bin/activate.fish
python --version                    # Python 3.13.x

# 3. Install dependencies
uv pip install -r requirements.txt

# 4. Start DB with pgvector (add --force-recreate if the old container used the old image)
docker compose up -d db
docker compose stop app migrate     # run app locally to avoid Socket Mode conflict

# 5. Run migrations first (required)
env DATABASE_URL=postgresql+asyncpg://devsec:devsec@localhost:5432/devsec alembic upgrade head

# 6. Start the app
env DATABASE_URL=postgresql+asyncpg://devsec:devsec@localhost:5432/devsec \
  uvicorn app.main:app --reload --reload-dir app --port 8000

# (optional) run tests
pytest
```

If no embedding key is configured (`GEMINI_API_KEY`), RAG automatically falls back to the lexical retriever — the app runs normally without it.

Swagger UI: `http://localhost:8000/docs`

---

## Environment Variables

| Variable                   | Description                                       | Required            |
| -------------------------- | ------------------------------------------------- | ------------------- |
| `DATABASE_URL`             | PostgreSQL async URL                              | Yes                 |
| `POSTGRES_PASSWORD`        | Password for Docker Compose DB service            | Yes                 |
| `GITHUB_TOKEN`             | Classic PAT (scopes: `repo` + `workflow`)         | Yes                 |
| `GITHUB_OWNER`             | GitHub username or org                            | Yes                 |
| `GITHUB_REPO`              | Repository name containing the CI pipeline        | Yes                 |
| `LLM_PROVIDER`             | `deepseek` \| `gemini` \| `openai` \| `anthropic` | Yes                 |
| `DEEPSEEK_API_KEY`         | DeepSeek API key                                  | When using DeepSeek |
| `GEMINI_API_KEY`           | Google AI Studio key (also used for embeddings)   | When using Gemini   |
| `OPENAI_API_KEY`           | OpenAI API key                                    | When using OpenAI   |
| `ANTHROPIC_API_KEY`        | Anthropic API key                                 | When using Anthropic|
| `SLACK_BOT_TOKEN`          | `xoxb-...` OAuth token                            | Yes                 |
| `SLACK_APP_TOKEN`          | `xapp-...` Socket Mode token                      | Yes                 |
| `SLACK_SIGNING_SECRET`     | 32-char hex                                       | Yes                 |
| `SLACK_NOTIFY_CHANNEL`     | Channel for alerts (e.g. `#security-alerts`)      | Yes                 |
| `CI_WEBHOOK_TOKEN`         | Token to authenticate CI webhooks                 | Recommended         |
| `POLLING_INTERVAL_SECONDS` | Poll interval in seconds (default: 300)           | No                  |
| `POLLING_BRANCH`           | Branch to poll (default: `main`)                  | No                  |

```bash
# Generate a random CI_WEBHOOK_TOKEN
python3 -c "import secrets; print(secrets.token_hex(16))"
```

---

## Directory Structure

```
devsec-agent/
├── app/
│   ├── main.py                          # FastAPI app; startup: init_db + init_graph + Slack + Poller
│   ├── domain/
│   │   ├── base.py                      # DeclarativeBase
│   │   ├── entities/
│   │   │   ├── finding.py               # Finding ORM (TIMESTAMPTZ, dedup_hash unique, embedding)
│   │   │   ├── agent_memory.py          # AgentMemory ORM
│   │   │   └── pentest_scan.py          # PentestScan ORM
│   │   ├── value_objects/
│   │   │   ├── severity.py
│   │   │   ├── finding_status.py
│   │   │   └── scan_status.py
│   │   └── exceptions/
│   │       └── domain_errors.py
│   ├── application/
│   │   ├── use_cases/                   # One file per business workflow
│   │   │   ├── triage.py
│   │   │   ├── verification.py
│   │   │   ├── correlation.py
│   │   │   ├── research.py
│   │   │   ├── retrieval.py
│   │   │   └── pentest.py
│   │   ├── dto/                         # Pydantic input/output shapes
│   │   └── ports/
│   │       └── ports.py                 # ABCs: LLMGateway, EmbeddingGateway, FindingRetriever, WebResearchGateway
│   ├── infrastructure/
│   │   ├── databases/
│   │   │   └── engine.py                # SQLAlchemy async engine + session
│   │   ├── repositories/
│   │   │   ├── finding_repository.py
│   │   │   ├── finding_retriever.py     # LexicalFindingRetriever, PgVectorFindingRetriever, HybridFindingRetriever (RRF)
│   │   │   └── memory_repository.py
│   │   ├── llm/
│   │   │   ├── factory.py               # get_llm() -- dynamic provider lookup
│   │   │   ├── gateway.py               # LLMGateway implementation
│   │   │   ├── manager.py               # Lifecycle, retry, fallback
│   │   │   └── providers/               # anthropic, openai, gemini, deepseek, ollama, ...
│   │   ├── embeddings/
│   │   │   └── embedding_gateway.py     # EmbeddingGateway (Gemini / OpenAI / local)
│   │   ├── graph/
│   │   │   ├── graph.py                 # LangGraph StateGraph wiring; connection pool lifecycle
│   │   │   ├── state.py                 # AgentState TypedDict
│   │   │   ├── supervisor.py            # LLM multi-agent router; VALID_AGENTS set
│   │   │   ├── tools.py                 # @tool wrappers -> use cases (sole bridge layer)
│   │   │   ├── tools_impl.py
│   │   │   ├── hitl.py                  # Human-in-the-loop interrupt helpers
│   │   │   ├── reflection.py            # Self-critique node
│   │   │   ├── skill_loader.py          # Loads agent prompts, tools, examples from disk
│   │   │   └── agent.py                 # DevSecAgent entry point (run / run_stream)
│   │   ├── agents/                      # One folder per specialist agent
│   │   │   ├── subagents.yaml           # Declarative config: description + tool list per agent
│   │   │   ├── analysis/
│   │   │   ├── audit/
│   │   │   ├── data_analysis/
│   │   │   ├── pentest/
│   │   │   ├── remediation/
│   │   │   ├── supervisor/
│   │   │   └── triage/
│   │   ├── prompts/
│   │   │   └── system/                  # LLM-facing system prompts (one .md per agent)
│   │   ├── parsers/
│   │   │   ├── processor.py             # Pipeline: artifact -> parse -> enrich -> scrub -> dedup -> store
│   │   │   ├── normalizer.py            # SARIF / Trivy JSON / DepCheck / SpotBugs XML
│   │   │   └── enricher.py              # CWE name + OWASP Top 10 2021 + CVSS fallback
│   │   ├── integrations/
│   │   │   ├── github_client.py         # GitHub API: artifacts, PR, PR comment
│   │   │   ├── pr_reviewer.py           # PR Review Bot
│   │   │   └── code_context.py
│   │   ├── scheduler/
│   │   │   └── poller.py                # GitHubPoller -- background asyncio loop
│   │   └── tools/
│   │       ├── pentest/                 # Pentest engine + 30+ security modules
│   │       └── research/
│   │           └── web_research.py
│   ├── interfaces/
│   │   ├── api/
│   │   │   ├── findings.py              # GET /findings/, GET /findings/{id}
│   │   │   └── webhook.py               # POST /webhook/pipeline-complete
│   │   └── slack/
│   │       ├── app.py                   # slack_app instance
│   │       ├── events.py                # handle_message + notify_new_finding
│   │       └── commands.py              # /findings /explain /approve /revoke /secstats
│   └── shared/
│       ├── config.py                    # Pydantic Settings -- single source of truth
│       ├── guardrails.py                # ScrubbingService + InjectionGuardrail
│       └── run_context.py               # RunContext helpers, make_config
├── tests/
│   ├── test_hybrid_retriever.py         # HybridFindingRetriever RRF + ABC contract tests
│   ├── test_hitl_decorator.py           # HITL helpers + RunContext + ainterleave_events
│   └── ...
├── migrations/
│   └── versions/                        # Alembic migration scripts
├── docs/
│   ├── README.md                        # Documentation index
│   ├── architecture.md                  # System diagram, data model, security design
│   ├── getting-started.md               # End-to-end: tokens, config, run, test
│   ├── api-reference.md                 # REST endpoints, slash commands, agent tools
│   ├── pr-review-bot.md                 # PR Review Bot: flow, HMAC, comparison
│   └── integration-essay.md             # Connection with the essay repository
├── docker-compose.yml                   # 3 services: db -> migrate -> app
├── Dockerfile                           # python:3.13-slim, non-root appuser
├── requirements.txt
├── alembic.ini
└── .env.example
```

---

See [`docs/`](./docs/) for detailed setup, architecture, and integration guides.
