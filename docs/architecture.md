# Architecture — DevSec Agent

## Overview

DevSec Agent là hệ thống DevSecOps tích hợp AI, nhận findings từ CI/CD pipeline, phân tích bằng LLM, và tương tác với developer qua Slack. Không cần frontend riêng.

---

## System Architecture

```
┌─────────────────────────────────┐   ┌─────────────────────────────────┐
│      Developer Workflow          │   │      Developer mở Pull Request   │
│    git push → GitHub repo        │   │      GitHub → PR event           │
└───────────────┬─────────────────┘   └──────────────┬──────────────────┘
                │ trigger                              │ POST /webhook/github
                ▼                                      │ X-Hub-Signature-256
┌───────────────────────────────────┐                 │
│   GitHub Actions CI/CD            │                 ▼
│   Trivy · Semgrep · Snyk          │   ┌─────────────────────────────────┐
│   SARIF / JSON artifacts          │   │      PR Review Bot               │
│   POST /webhook/pipeline-complete │   │                                 │
└───────────────┬───────────────────┘   │  1. Verify HMAC-SHA256          │
                │ + poller fallback     │  2. get_pr_files()              │
                │   (every 5 min)       │  3. query findings (DB)         │
                ▼                       │  4. LLM generate review         │
┌──────────────────────────────────────────────────────────────────────┐  │
│                    DevSec Agent (FastAPI)                             │  │
│                                                                      │  │
│  Webhook Handler → asyncio background task                           │  │
│       ↓                                                              │  │
│  GitHub API → Download artifacts (ZIP, 50MB Zip Bomb guard)         │  │
│       ↓                                                              │  │
│  Normalizer — SARIF / Trivy JSON / DepCheck JSON / SpotBugs XML     │  │
│       ↓                                                              │  │
│  Enricher  — CWE name · CVSS score · OWASP Top 10 2021             │  │
│       ↓                                                              │  │
│  Guardrails Layer 3 — scrub PII (email, IP, secrets)                │  │
│       ↓                                                              │  │
│  Dedup — SHA-256(rule_id | file_path | message[:200])               │  │
│       ↓                                                              │  │
│  PostgreSQL 17 — INSERT findings ←────────────────────────────────────┘
│       ↓                                                              │
│  Slack notify — critical/high → #security-alerts                    │
│                                                                      │
│  ┌────────────────────────────────────────────────────────────────┐ │
│  │          LangGraph Multi-Agent System                           │ │
│  │                                                                │ │
│  │  Slack message → Guardrails L4 (injection check)               │ │
│  │       ↓                                                        │ │
│  │  Keyword Router (regex, 0 API call)                            │ │
│  │       ↓                                                        │ │
│  │  ┌───────────────┐ ┌─────────────────┐ ┌──────────────────┐  │ │
│  │  │ AnalysisAgent │ │RemediationAgent  │ │   AuditAgent     │  │ │
│  │  │list·get·stats │ │get·create_fix_pr │ │get·approve·revoke│  │ │
│  │  └───────┬───────┘ └────────┬────────┘ └────────┬─────────┘  │ │
│  │          └─────────────────┬┴────────────────────┘            │ │
│  │                            ↓                                   │ │
│  │              LLM Factory (get_llm())                           │ │
│  │              LLM_PROVIDER=deepseek|gemini|openai|anthropic     │ │
│  │                            ↓                                   │ │
│  │              MemorySaver (conversation memory per thread)      │ │
│  └────────────────────────────────────────────────────────────────┘ │
│                                                                      │
│  Slack Interface (Socket Mode — không cần public URL)                │
│  /findings  /explain  /approve  /revoke  /secstats                  │
└────────────────────────────────────────────────────────────────────┘
         │                              │ create_fix_pr · PR comment
         ▼                              ▼
┌────────────────────┐        ┌─────────────────────────┐
│   PostgreSQL 17    │        │       GitHub API         │
│ findings + audit   │        │ branch · commit · PR     │
└────────────────────┘        │ PR review comment        │
                              └─────────────────────────┘
```

---

## Component Breakdown

### FastAPI Gateway (`src/api/`)

| Endpoint                     | Method | Mô tả                             | Auth              |
| ---------------------------- | ------ | --------------------------------- | ----------------- |
| `/health`                    | GET    | Health check                      | —                 |
| `/webhook/pipeline-complete` | POST   | Nhận CI event từ GitHub Actions   | `X-Webhook-Token` |
| `/webhook/github`            | POST   | Nhận PR events từ GitHub webhooks | HMAC-SHA256       |
| `/findings/`                 | GET    | List findings                     | —                 |
| `/findings/{id}`             | GET    | Get finding detail                | —                 |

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

| Layer | Where            | What                                                |
| ----- | ---------------- | --------------------------------------------------- |
| L1    | `webhook.py`     | `X-Webhook-Token` auth                              |
| L2    | FastAPI edge     | Pydantic schema validation                          |
| L3    | `processor.py`   | PII scrub (email, IP) + detect-secrets              |
| L4    | `agent/agent.py` | Prompt injection check + sanitize (2000 char limit) |

### LangGraph Multi-Agent System (`src/agent/`)

**Spec-driven** — mỗi agent có contract riêng: system prompt, toolset, scope.

#### Graph Topology (target architecture)

```
Slack message
    ↓ Guardrail L4 (injection check + sanitize)
    ↓ Memory Load (cross-session episodic memory injected as context)
    ↓ Context Trim (keep last 40 messages, summarize overflow)
    ↓ Supervisor Router
    │   Stage 1 — keyword regex (0 API calls, fast path)
    │   Stage 2 — LLM supervisor with RouterDecision structured output
    │             (only when regex is ambiguous or multi-intent detected)
    ├── AnalysisAgent   (list · explain · stats · search · correlate · similarity)
    ├── RemediationAgent (get · search · create_fix_pr · verify_fix)
    ├── AuditAgent      (get · approve · revoke)
    └── TriageAgent     (get · code_context · similarity · triage · correlate)
            ↓ HITL interrupt (graph pauses before destructive tools)
            │  create_fix_pr / approve_finding / revoke_finding
            │  → state persisted → Slack asks "Xác nhận?"
            │  → user replies → graph.ainvoke(Command(resume=True))
            ↓ Reflection Node (structural check + one self-correction pass)
    AsyncPostgresSaver — persists state across restarts + enables HITL resume
    thread_id = "{slack_channel}:{thread_ts}"
            ↓ Memory Save (decision facts written to episodic store)
            ↓
    Slack reply
```

**Conversation Memory (per-thread)**: `AsyncPostgresSaver` persists full message history.
Developer follow-up works naturally across restarts:

```
[msg 1] "liệt kê findings critical"   → agent trả về list
[msg 2] "giải thích cái đầu tiên"     → agent nhớ context, giải thích finding #1
[msg 3] "tạo PR fix nó đi"           → graph PAUSES (interrupt) → "Xác nhận tạo PR?"
[msg 4] "xác nhận"                   → graph RESUMES → gọi create_fix_pr → PR URL
```

**Cross-session Episodic Memory**: `AsyncPostgresStore` (separate from checkpointer)
stores decision facts across threads. "Finding này đã từng được approve là FP" từ
thread tháng trước được inject vào context của thread mới khi cùng rule xuất hiện lại.

#### Agent Specs

| Agent              | Scope                         | Tools                                                                                                     |
| ------------------ | ----------------------------- | --------------------------------------------------------------------------------------------------------- |
| `AnalysisAgent`    | List, explain, stats, search  | `list_findings` · `get_finding` · `get_stats` · `find_similar_findings` · `correlate_findings` · `search_web` · `fetch_url` |
| `RemediationAgent` | Auto fix PR + verify          | `get_finding` · `search_web` · `create_fix_pr` · `verify_fix`                                             |
| `AuditAgent`       | Approve / revoke              | `get_finding` · `approve_finding` · `revoke_finding`                                                      |
| `TriageAgent`      | Classify TP/FP, group similar | `get_finding` · `get_code_context` · `find_similar_findings` · `triage_finding` · `correlate_findings`    |

#### AgentState Schema

```python
class AgentState(TypedDict):
    messages:              Annotated[list, add_messages]  # conversation history
    user_id:               str                            # Slack user, injected via RunnableConfig
    next:                  str                            # routing decision: analysis|remediation|audit|triage
    agent_queue:           list[str]                      # multi-intent queue (supervisor fills, graph drains)
    pending_interrupt:     dict | None                    # HITL payload surfaced to Slack handler
    loaded_memories:       list[str]                      # cross-session facts prepended to context
    reflection_retry_count: int                           # reflection node retry counter (max 1)
```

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

### PR Review Bot (`src/services/pr_reviewer.py`)

Tự động review bảo mật khi developer mở Pull Request:

1. Nhận webhook `pull_request` event từ GitHub (verified HMAC-SHA256)
2. Gọi GitHub API lấy danh sách files thay đổi
3. Query DB tìm findings khớp với file paths đó
4. LLM generate review comment tiếng Việt
5. Post comment lên PR qua GitHub API

Không cần chạy scan mới — tận dụng findings đã có trong DB từ CI trước đó. Phản hồi trong < 30 giây.

Xem chi tiết: [pr-review-bot.md](./pr-review-bot.md)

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

| Layer                    | Technology                                                     |
| ------------------------ | -------------------------------------------------------------- |
| **Runtime**              | Python 3.13                                                    |
| **Web framework**        | FastAPI 0.115 + Uvicorn                                        |
| **Database**             | PostgreSQL 17 (asyncpg, TIMESTAMPTZ)                           |
| **ORM / Migration**      | SQLAlchemy 2.0 async + Alembic                                 |
| **Agent framework**      | LangGraph (ReAct subgraphs + LLM supervisor routing)           |
| **Agent checkpointer**   | `AsyncPostgresSaver` — persists graph state per thread         |
| **Agent memory store**   | `AsyncPostgresStore` — cross-session episodic facts            |
| **LLM providers**        | DeepSeek · Gemini · OpenAI · Anthropic (pluggable via factory) |
| **Slack**                | `slack-bolt` Socket Mode                                       |
| **HTTP client**          | httpx (async)                                                  |
| **Enrichment**           | `cwe2` (CWE DB) + OWASP mapping                                |
| **Guardrails**           | `detect-secrets` + regex PII scrub                             |
| **Container**            | Docker + Docker Compose (3 services)                           |
| **Agent evaluation**     | pytest + `FakeListChatModel` + LangSmith (optional)            |

---

## Security Design

| Concern                 | Implementation                                                      |
| ----------------------- | ------------------------------------------------------------------- |
| **Webhook auth**        | `X-Webhook-Token` header — match `CI_WEBHOOK_TOKEN`                 |
| **PII in findings**     | Layer 3: scrub email/IP/secrets trước khi lưu DB và gọi LLM         |
| **Prompt injection**    | Layer 4: 8 regex patterns + 2000 char limit trước khi vào LangGraph |
| **Destructive actions** | `approve`, `revoke`, `create_fix_pr` — LangGraph `interrupt` pauses graph; resumes only on explicit user confirmation |
| **Audit trail**         | `approved_by`, `approved_at`, `approval_reason` (min 20 chars)      |
| **Zip Bomb**            | Skip file > 50MB khi unzip artifacts                                |
| **Dedup**               | SHA-256 prevent duplicate findings từ nhiều CI run                  |
| **Non-root container**  | Dockerfile chạy với user `appuser`                                  |
