# Architecture — DevSec Agent

## Overview

DevSec Agent là hệ thống DevSecOps tích hợp AI, nhận findings từ CI/CD pipeline, phân tích bằng LLM, và tương tác với developer qua Slack. Không cần frontend riêng.

---

## System Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│                      Developer Workflow                           │
│                   git push → GitHub repo                         │
└─────────────────────────┬────────────────────────────────────────┘
                          │ trigger
                          ▼
┌──────────────────────────────────────────────────────────────────┐
│              GitHub Actions CI/CD (essay repo)                    │
│                                                                  │
│   ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌──────────────┐   │
│   │  Trivy   │  │ Semgrep  │  │   Snyk   │  │  Gitleaks    │   │
│   │(fs+image)│  │  (SAST)  │  │  (SCA)   │  │  (secrets)   │   │
│   └────┬─────┘  └────┬─────┘  └────┬─────┘  └──────┬───────┘   │
│        └─────────────┴─────────────┴────────────────┘           │
│                    SARIF / JSON artifacts                        │
│              POST /webhook/pipeline-complete                     │
└─────────────────────────┬────────────────────────────────────────┘
                          │ webhook (+ poller fallback every 5 min)
                          ▼
┌──────────────────────────────────────────────────────────────────┐
│                    DevSec Agent (FastAPI)                         │
│                                                                  │
│  Webhook Handler → asyncio background task                       │
│       ↓                                                          │
│  GitHub API → Download artifacts (ZIP, 50MB Zip Bomb guard)      │
│       ↓                                                          │
│  Normalizer — SARIF / Trivy JSON / DepCheck JSON / SpotBugs XML  │
│       ↓                                                          │
│  Enricher  — CWE name · CVSS score · OWASP Top 10 2021          │
│       ↓                                                          │
│  Guardrails Layer 3 — scrub PII (email, IP, secrets)             │
│       ↓                                                          │
│  Dedup — SHA-256(rule_id | file_path | message[:200])            │
│       ↓                                                          │
│  PostgreSQL 17 — INSERT findings                                 │
│       ↓                                                          │
│  Slack notify — critical/high → #security-alerts                 │
│                                                                  │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │          LangGraph Multi-Agent System                     │   │
│  │                                                          │   │
│  │  Slack message → Guardrails L4 (injection check)         │   │
│  │       ↓                                                  │   │
│  │  Router (keyword matching, 0 API call)                   │   │
│  │       ↓                                                  │   │
│  │  ┌────────────┐ ┌──────────────────┐ ┌──────────────┐   │   │
│  │  │AnalysisAgent│ │RemediationAgent  │ │  AuditAgent  │   │   │
│  │  │list·get·stat│ │get·create_fix_pr │ │get·approve   │   │   │
│  │  │            │ │                  │ │·revoke       │   │   │
│  │  └─────┬──────┘ └────────┬─────────┘ └──────┬───────┘   │   │
│  │        └────────────────┼──────────────────┘            │   │
│  │                         ↓                                │   │
│  │              LLM Factory (get_llm())                     │   │
│  │              LLM_PROVIDER=deepseek|gemini|openai|...     │   │
│  └──────────────────────────────────────────────────────────┘   │
│                                                                  │
│  Slack Interface (Socket Mode — không cần public URL)            │
│  /findings  /explain  /approve  /revoke  /secstats              │
└─────────────────────────────────────────────────────────────────┘
         │                              │ create_fix_pr
         ▼                              ▼
┌────────────────────┐        ┌─────────────────────────┐
│   PostgreSQL 17    │        │       GitHub API         │
│ findings + audit   │        │ branch → commit → PR     │
└────────────────────┘        └─────────────────────────┘
```

---

## Component Breakdown

### FastAPI Gateway (`src/api/`)

| Endpoint | Method | Mô tả | Auth |
|---|---|---|---|
| `/health` | GET | Health check | — |
| `/webhook/pipeline-complete` | POST | Nhận CI event | `X-Webhook-Token` |
| `/findings/` | GET | List findings | — |
| `/findings/{id}` | GET | Get finding detail | — |

### Ingest Pipeline (`src/services/processor.py`)

```
list_artifacts(run_id)
  → filter by PARSEABLE_PREFIXES
  → download_artifact_files() — unzip, Zip Bomb guard > 50MB
  → parse_file() — SARIF / Trivy JSON / DepCheck JSON / SpotBugs XML
  → enrich() — CWE name, CVSS score, OWASP Top 10 category
  → scrubber.scrub(message) — PII / secret removal
  → dedup SHA-256(rule_id|file_path|message[:200])
  → INSERT findings (skip IntegrityError = duplicate)
  → notify_new_finding() — Slack alert critical/high
```

### Guardrails (`src/core/guardrails.py`)

| Layer | Where | What |
|---|---|---|
| L1 | `webhook.py` | `X-Webhook-Token` auth |
| L2 | FastAPI edge | Pydantic schema validation |
| L3 | `processor.py` | PII scrub (email, IP) + detect-secrets |
| L4 | `agent/agent.py` | Prompt injection check + sanitize (2000 char limit) |

### LangGraph Multi-Agent System (`src/agent/`)

**Spec-driven** — mỗi agent có contract riêng: system prompt, toolset, scope.

```
Slack message
    ↓ Guardrail L4
Router (keyword regex, 0 API call)
    ├── "tạo pr / fix / patch"  → RemediationAgent
    ├── "approve / revoke / duyệt" → AuditAgent
    └── (default)               → AnalysisAgent
            ↓
    LangGraph ReAct subgraph (create_react_agent)
    Gemini/DeepSeek → tool_calls → ToolNode → FunctionResponse → loop
            ↓
    Slack reply
```

#### Agent Specs

| Agent | Scope | Tools |
|---|---|---|
| `AnalysisAgent` | List, explain, stats | `list_findings` · `get_finding` · `get_stats` |
| `RemediationAgent` | Auto fix PR | `get_finding` · `create_fix_pr` |
| `AuditAgent` | Approve / revoke | `get_finding` · `approve_finding` · `revoke_finding` |

### LLM Provider Factory (`src/llm/`)

**Open/Closed principle** — thêm provider mới không đụng code cũ.

```
config: LLM_PROVIDER=deepseek
        ↓
get_llm()  ← factory.py
        ↓
providers/deepseek.py   → ChatOpenAI(base_url="api.deepseek.com")
providers/gemini.py     → ChatOpenAI(base_url="generativelanguage.googleapis.com/...")
providers/openai.py     → ChatOpenAI()
providers/anthropic.py  → ChatAnthropic()
```

Thêm provider mới: tạo file → đăng ký 1 dòng trong `factory.py` → đổi `LLM_PROVIDER` trong `.env`.

### GitHub Poller (`src/services/poller.py`)

Fallback khi webhook miss. Poll GitHub mỗi `POLLING_INTERVAL_SECONDS` (default 300s):
- Query `MAX(github_run_id)` từ DB → chỉ xử lý runs mới hơn
- Filter `conclusion in (success, failure)` — skip in_progress/cancelled
- Dedup trong processor đảm bảo không lưu trùng dù webhook đã xử lý

### Enricher (`src/services/enricher.py`)

Enrich mỗi finding sau khi parse, trước khi store:
- **CWE name** — lookup từ `cwe2` library (best-effort)
- **OWASP Top 10 2021** — mapping 80 CWE → category (A01–A10)
- **CVSS score** — giữ nếu parser đã có, fallback từ severity (critical→9.5, high→7.5, ...)

---

## Data Model

```sql
findings (
  id              SERIAL PRIMARY KEY,
  rule_id         VARCHAR(256),       -- CVE-2024-xxx / semgrep.rule.id
  tool            VARCHAR(64),        -- Trivy / Semgrep / Snyk / ...
  severity        VARCHAR(32),        -- critical / high / medium / low / info
  message         TEXT,               -- scrubbed (PII removed)
  file_path       VARCHAR(512),
  line_number     INTEGER,
  cwe_id          VARCHAR(32),        -- CWE-89
  cvss_score      FLOAT,              -- enriched
  owasp_category  VARCHAR(128),       -- A03:2021 - Injection (enriched)
  status          VARCHAR(32),        -- pending_review → ai_analyzed → approved/revoked
  github_run_id   VARCHAR(64),
  dedup_hash      VARCHAR(64) UNIQUE, -- SHA-256(rule_id|file_path|message[:200])
  ai_explanation  TEXT,
  ai_remediation_diff TEXT,
  ai_confidence   VARCHAR(32),
  approved_by     VARCHAR(128),
  approved_at     TIMESTAMPTZ,
  approval_reason TEXT,
  created_at      TIMESTAMPTZ,
  updated_at      TIMESTAMPTZ
)
```

---

## Technology Stack

| Layer | Technology |
|---|---|
| **Runtime** | Python 3.13 |
| **Web framework** | FastAPI 0.115 + Uvicorn |
| **Database** | PostgreSQL 17 (asyncpg, TIMESTAMPTZ) |
| **ORM / Migration** | SQLAlchemy 2.0 async + Alembic |
| **Agent framework** | LangGraph (ReAct subgraphs + supervisor routing) |
| **LLM providers** | DeepSeek · Gemini · OpenAI · Anthropic (pluggable via factory) |
| **Slack** | `slack-bolt` Socket Mode |
| **HTTP client** | httpx (async) |
| **Enrichment** | `cwe2` (CWE DB) + OWASP mapping |
| **Guardrails** | `detect-secrets` + regex PII scrub |
| **Container** | Docker + Docker Compose (3 services) |

---

## Security Design

| Concern | Implementation |
|---|---|
| **Webhook auth** | `X-Webhook-Token` header — match `CI_WEBHOOK_TOKEN` |
| **PII in findings** | Layer 3: scrub email/IP/secrets trước khi lưu DB và gọi LLM |
| **Prompt injection** | Layer 4: 8 regex patterns + 2000 char limit trước khi vào LangGraph |
| **Destructive actions** | `approve`, `revoke`, `create_fix_pr` — agent hỏi confirm user trước |
| **Audit trail** | `approved_by`, `approved_at`, `approval_reason` (min 20 chars) |
| **Zip Bomb** | Skip file > 50MB khi unzip artifacts |
| **Dedup** | SHA-256 prevent duplicate findings từ nhiều CI run |
| **Non-root container** | Dockerfile chạy với user `appuser` |
