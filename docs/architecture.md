# Architecture — DevSec Agent

## Overview

DevSec Agent is an AI-integrated DevSecOps system that ingests findings from CI/CD pipelines, analyzes them with an LLM, and lets developers interact via Slack. No separate frontend is required.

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
│  Embed (best-effort) — EmbeddingGateway → pgvector column           │  │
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
│  │              AsyncPostgresSaver (state per thread, survives restarts) │ │
│  └────────────────────────────────────────────────────────────────┘ │
│                                                                      │
│  ┌────────────────────────────────────────────────────────────────┐ │
│  │          Pentest Engine (src/pentest/)                          │ │
│  │                                                                │ │
│  │  /pentest <url> [quick|standard|full]                          │ │
│  │       ↓ scope guard (PENTEST_ALLOWED_SCOPES)                   │ │
│  │  PentestScan record → status=pending → asyncio.Task            │ │
│  │       ↓ ThreadPoolExecutor (sync engine off event loop)        │ │
│  │  ScannerEngine                                                 │ │
│  │    ├── Reconnaissance (OSINT, subdomain hunter, port scan)     │ │
│  │    ├── VulnerabilityScanner (30+ checks, pluggable modules)    │ │
│  │    │     SQLi · XSS · SSTI · SSRF · CORS · LFI · XXE          │ │
│  │    │     Auth bypass · JWT · OAuth · SAML · CSRF               │ │
│  │    │     HTTP smuggling · Race condition · Log4Shell           │ │
│  │    │     NoSQL injection · Mass assignment · Prototype poll.   │ │
│  │    │     API security · GraphQL · WebSocket · File upload      │ │
│  │    │     Secrets scanning · Business logic                     │ │
│  │    ├── AIPayloadGenerator (LLM-crafted payloads per target)    │ │
│  │    ├── SmartBrowserTester (Playwright browser automation)      │ │
│  │    └── ReportGenerator (JSON → imported as Findings)          │ │
│  │       ↓                                                        │ │
│  │  PentestRunnerService — maps engine output → Finding entities  │ │
│  │       ↓ same dedup / enrichment / PII-scrub pipeline          │ │
│  │  PostgreSQL 17 — pentest_scans + findings (tool='pentest')    │ │
│  └────────────────────────────────────────────────────────────────┘ │
│                                                                      │
│  Slack Interface (Socket Mode — không cần public URL)                │
│  /findings  /explain  /approve  /revoke  /secstats  /pentest        │
└────────────────────────────────────────────────────────────────────┘
         │                              │ create_fix_pr · PR comment
         ▼                              ▼
┌────────────────────┐        ┌─────────────────────────┐
│   PostgreSQL 17    │        │       GitHub API         │
│ findings + audit   │        │ branch · commit · PR     │
│ pentest_scans      │        │ PR review comment        │
└────────────────────┘        └─────────────────────────┘
```

---

## Component Breakdown

### FastAPI Gateway (`src/api/`)

| Endpoint                     | Method | Description                               | Auth              |
| ---------------------------- | ------ | ----------------------------------------- | ----------------- |
| `/health`                    | GET    | Health check                              | —                 |
| `/webhook/pipeline-complete` | POST   | Receive CI event from GitHub Actions      | `X-Webhook-Token` |
| `/webhook/github`            | POST   | Receive PR events from GitHub webhooks    | HMAC-SHA256       |
| `/findings/`                 | GET    | List findings                             | —                 |
| `/findings/{id}`             | GET    | Get finding detail                        | —                 |

### Ingest Pipeline (`src/services/processor.py`)

```
list_artifacts(run_id)
  → filter by PARSEABLE_PREFIXES
  → download_artifact_files() — unzip, Zip Bomb guard > 50MB
  → parse_file() — SARIF / Trivy JSON / DepCheck JSON / SpotBugs XML
  → enrich() — CWE name, CVSS score, OWASP Top 10 category
  → scrubber.scrub(message) — PII / secret removal
  → dedup SHA-256(rule_id|file_path|message[:200])
  → EmbeddingGateway.embed() — best-effort; skip if provider not configured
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

**Spec-driven** — each agent has its own contract: system prompt, toolset, and scope.

#### Graph Topology

Node sequence (defined in `src/agent/graph.py`):

```
START
  ↓ trim_context_node      — trim to last agent_max_messages (default 40); summarize overflow
  ↓ memory_load_node       — inject cross-session episodic facts into message context
  ↓ router_node            — two-stage routing:
  │   Stage 1: _classify_intent() — fast regex, 0 API calls (affirmations, single-keyword)
  │   Stage 2: SupervisorRouter.route() — LLM JSON {"agents": [...]} (multi-intent / ambiguous)
  │            validates against whitelist {analysis, remediation, audit, triage, pentest}
  │            falls back to ["analysis"] on any parse error
  │
  ├── analysis_node   → AnalysisAgent subgraph   (ReAct, 7 tools)
  ├── remediation_node → RemediationAgent subgraph (ReAct, 4 tools)
  ├── audit_node      → AuditAgent subgraph       (ReAct, 3 tools)
  ├── triage_node     → TriageAgent subgraph      (ReAct, 5 tools)
  └── pentest_node    → PentestAgent subgraph     (ReAct, 5 tools)
        │
        ↓ drain_queue_node  — if agent_queue has more specialists, routes back to the next one
        ↓ memory_save_node  — write decision facts (verdicts, approvals) to AsyncPostgresStore
END → Slack reply

HITL (Human-in-the-Loop) — create_fix_pr only:
  tool calls interrupt()  → graph suspends, state persisted in AsyncPostgresSaver
  Slack sends Vietnamese confirmation prompt to the user
  User replies → hitl.is_confirmation() strips Slack formatting + zero-width chars,
                 matches bilingual regex (confirm/yes/ok/được/đồng ý/xác nhận/ừ/oke/...)
  graph.ainvoke(Command(resume=True)) → execution continues from after interrupt()

approve_finding / revoke_finding: no interrupt — reason >= 20 chars is both
  the confirmation signal and the stored audit trail.

thread_id = "{slack_channel}:{thread_ts}" — one graph state per Slack thread
```

**Conversation Memory (per-thread)**: `AsyncPostgresSaver` persists the full message history.
Developer follow-up questions work naturally across restarts:

```
[msg 1] "liệt kê findings critical"   → agent trả về list
[msg 2] "giải thích cái đầu tiên"     → agent nhớ context, giải thích finding #1
[msg 3] "tạo PR fix nó đi"           → graph PAUSES (interrupt) → "Xác nhận tạo PR?"
[msg 4] "xác nhận"                   → graph RESUMES → gọi create_fix_pr → PR URL
```

**Cross-session Episodic Memory**: `AsyncPostgresStore` (separate from the checkpointer)
stores decision facts across threads. A note such as "Finding #5 was approved as a false positive" from
a thread last month is injected into the context of a new thread when the same rule appears again.

#### Agent Specs

| Agent              | Scope                                 | Tools (15 total across all agents)                                                                                           |
| ------------------ | ------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| `AnalysisAgent`    | List, explain, stats, search          | `list_findings` · `get_finding` · `get_stats` · `find_similar_findings` · `correlate_findings` · `search_web` · `fetch_url`  |
| `RemediationAgent` | Auto fix PR + verify                  | `get_finding` · `search_web` · `create_fix_pr` · `verify_fix`                                                                |
| `AuditAgent`       | Approve / revoke                      | `get_finding` · `approve_finding` · `revoke_finding`                                                                         |
| `TriageAgent`      | Classify TP/FP, group similar         | `get_finding` · `get_code_context` · `find_similar_findings` · `triage_finding` · `correlate_findings`                       |
| `PentestAgent`     | Active web pentest scans              | `start_pentest` · `get_pentest_status` · `list_findings` · `get_finding` · `search_web`                                      |

#### AgentState Schema

```python
class AgentState(TypedDict):
    messages:               Annotated[list, add_messages]  # conversation history
    user_id:                str                            # Slack user, injected via RunnableConfig
    next:                   str                            # routing: analysis|remediation|audit|triage|pentest
    agent_queue:            list[str]                      # multi-intent queue — supervisor fills, drain_queue_node drains
    loaded_memories:        list[str]                      # cross-session facts prepended to context
    reflection_retry_count: int                            # reset to 0 by router_node each turn
```

### LLM Provider Factory (`src/llm/`)

**Open/Closed principle** — adding a new provider does not touch existing code.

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

To add a new provider: create the file, register it in one line in `factory.py`, then change `LLM_PROVIDER` in `.env`.

### RAG Retrieval — Embedding + pgvector (`src/services/embedding_gateway.py`, `src/repositories/finding_retriever.py`)

The system retrieves resolved findings similar to a new finding and injects them as context
into triage and analysis prompts. This gives agents precedent awareness: "Finding #5 with
the same CWE was approved as a false positive last month."

**Embedding on ingest**

Every finding is embedded immediately after dedup in `processor.py`:

```
Dedup
  ↓
EmbeddingGateway.embed(finding_embedding_text(finding))
  ├── success → finding.embedding = <vector> (stored in pgvector column)
  └── failure / not configured → skip, ingest continues unaffected
```

`finding_embedding_text` produces a canonical multi-field string:

```
rule: <rule_id>
tool: <tool>
severity: <severity>
cwe: <cwe_id>
owasp: <owasp_category>
file: <file_path>
message: <message>
```

**Pluggable embedding providers** (`src/services/embedding_gateway.py`)

`OpenAICompatEmbeddingGateway` wraps `langchain_openai.OpenAIEmbeddings` with an
OpenAI-compatible interface that covers three providers out of the box:

| `EMBEDDING_PROVIDER` | Endpoint              | Default model            |
| -------------------- | --------------------- | ------------------------ |
| `jina` (default)     | api.jina.ai/v1/       | jina-embeddings-v3 (free, 1M tok/mo) |
| `openai`             | OpenAI standard       | text-embedding-3-small   |
| `gemini`             | generativelanguage…   | gemini-embedding-001     |

`embedding_dim` (default 768) must match the model dimension; it is also the pgvector column
dimension declared in `Finding.embedding`.

**Two retriever implementations** — selectable at wire-up time:

```
FindingRetriever (port — usecases/ports.py)
    ├── LexicalFindingRetriever  (default)
    │     — score_similarity(query, candidate) pure function
    │       +3 same rule_id · +2 same CWE · +1 same OWASP · +1 same top-level dir
    │       + Jaccard(message tokens) * 2
    │       — no network, always available, 100% unit-testable
    │
    └── PgVectorFindingRetriever  (when EMBEDDING_PROVIDER is configured)
          — cosine_distance(query_vector, candidate.embedding) via pgvector
          — uses stored embedding if present, otherwise embeds on the fly
          — falls back to LexicalFindingRetriever on any error
          — only considers findings with a resolution signal:
              status IN (approved, revoked) OR ai_triage_verdict IS NOT NULL
              OR fix_status IS NOT NULL
```

Design rationale: ADR 0003 chose the lexical retriever first (no extra infra); ADR 0004
added pgvector as a plug-in upgrade with graceful degradation. No external vector DB is
needed — pgvector is an extension on the same PostgreSQL instance.

---

### Autonomous Triage (`src/usecases/triage.py`)

`TriageFindingUseCase.execute(finding_id)` runs a three-step analysis and writes an
advisory verdict — it never modifies `status`, `approved_by`, or `approval_reason`;
those fields belong exclusively to the human approval flow.

```
tool_triage_finding(finding_id)
  ↓ FindingRepository.get(finding_id)
  ↓ CodeContextGateway.get_context(file_path, line_number, ±40 lines)
  ↓ FindingRetriever.find_similar(finding, k=similarity_top_k)  ← RAG precedents
  ↓ LLM prompt (Vietnamese) — "assess reachability, exploitability,
      test-code indicators, and past-decision precedents"
  ↓ JSON response → _normalize(verdict)
      valid values: likely_true_positive | likely_false_positive | uncertain
  ↓ repo.update_fields(ai_triage_verdict, ai_triage_reason, triaged_at)

Graceful degradation:
  finding not found  → returns uncertain
  LLM unavailable    → returns uncertain + reason="human_review"
  any exception      → returns uncertain (never raises to caller)
```

The triage verdict is advisory only. `AnalysisAgent` and `AuditAgent` display it as
context when a developer asks about or approves/revokes a finding.

---

### Cross-Finding Correlation (`src/usecases/correlation.py`)

`CorrelateFindingsUseCase.execute(severity, status, limit)` groups related findings by
a shared root cause — dedup-hash collapses *identical* findings, correlation collapses
*related* ones (same vulnerability class in the same codebase area).

```
Load up to correlation_max_findings (default 200) findings
  ↓ per finding: correlation_key = SHA-256(cwe_id | top_dir(file_path) | rule_family(rule_id))[:16]
      fallback when cwe_id + file_path both empty: key = SHA-256(rule_id)[:16]
  ↓ persist correlation_group on each finding via repo.update_fields()
      (per-finding failures silently skipped — persistence is best-effort)
  ↓ bucket findings by key, drop singletons
  ↓ per multi-member bucket:
      _root_cause_label() — LLM generates a one-line Vietnamese label
          e.g. "SQL Injection trong tầng truy cập dữ liệu (3 findings)"
          fallback (LLM unavailable): "{CWE} in {dir} ({count} findings)"
  ↓ sort: severity rank descending → group size descending
  ↓ return list[CorrelationGroupDTO]
```

`tool_correlate_findings` is available to both `AnalysisAgent` and `TriageAgent`,
allowing developers to see the broader picture before deciding on remediation priority.

---

### Fix-PR Verification (`src/usecases/` + `tool_verify_fix`)

After `create_fix_pr` opens a branch and PR, `tool_verify_fix` runs a layered
best-effort strategy to confirm the fix actually addresses the finding — no new scan
is triggered; it uses the GitHub API only.

```
tool_verify_fix(finding_id)
  ↓ get finding (needs fix_pr_branch)
  ↓ Strategy 1 — dependency findings (tool=Trivy/Snyk/DepCheck):
      read package.json / requirements.txt on the fix branch
      check that the vulnerable package version was bumped
      → fix_status = verified_resolved | still_present
  ↓ Strategy 2 — code findings (tool=Semgrep/SpotBugs):
      fetch the source file on the fix branch
      check whether line_number ± context region changed
      → fix_status = verified_resolved | still_present
  ↓ repo.update_fields(fix_status, fix_verified_at)

Outcomes written to findings.fix_status:
  pr_open              — PR created, not yet verified
  verified_resolved    — fix confirmed by GitHub API
  still_present        — file checked, vulnerability line unchanged
  verification_failed  — GitHub API error or file not found
```

---

### Pentest Engine (`src/pentest/`)

An active web-application penetration-testing engine that operates as a first-class source
of findings alongside the passive CI/CD ingest pipeline.

**Execution model**

The engine is synchronous (uses `requests` and `concurrent.futures`). It is offloaded to a
`ThreadPoolExecutor` by `PentestRunnerService` so it never blocks the asyncio event loop.

```
/pentest <url> [quick|standard|full]   (Slack command or agent tool)
        ↓
StartPentestScanUseCase
  1. _validate_scope() — deny targets outside PENTEST_ALLOWED_SCOPES
  2. INSERT pentest_scans (status=pending)
  3. asyncio.create_task(_run_and_ingest(...))
  4. Return scan_id immediately

Background task
  ↓ ThreadPoolExecutor → _sync_run()
  ScannerEngine
    ├── ReconEngine — passive OSINT, subdomain discovery, port scan
    ├── VulnerabilityScanner — selected checks per scan_mode
    │       uses AIPayloadGenerator (LLM-crafted payloads)
    │       uses SmartBrowserTester (Playwright for JS-rendered targets)
    ├── SecretsDetector — exposed credentials in HTTP responses
    └── ReportGenerator — structured JSON report
  ↓ tempfile cleaned up after ingest
  PentestRunnerService._ingest_report()
    → normalize findings → enrich (OWASP/CWE/CVSS) → PII scrub → dedup
    → INSERT findings (tool='pentest', github_run_id=scan_id)
    → UPDATE pentest_scans (status=completed, total_findings=N)
```

**Scan modes**

| Mode       | Checks | Depth | Threads | Typical use                        |
| ---------- | ------ | ----- | ------- | ---------------------------------- |
| `quick`    | 7      | 1     | 3       | Fast triage — headers, CORS, info  |
| `standard` | 18     | 2     | 5       | Full OWASP Top 10 sweep            |
| `full`     | 30+    | 2     | 5       | Thorough audit inc. business logic |

**Vulnerability modules** (`src/pentest/modules/`)

| Category            | Modules                                                     |
| ------------------- | ----------------------------------------------------------- |
| Injection           | SQLi, NoSQL, SSTI, Command, XXE, Log4Shell, LDAP, XML, RFI |
| Broken Access       | LFI, path traversal, open redirect, CSRF, mass assignment  |
| Auth & Session      | Auth bypass, JWT, OAuth, SAML, broken auth                  |
| API / Protocol      | REST API security, GraphQL, WebSocket, HTTP smuggling       |
| Client-side         | XSS, prototype pollution, cache poisoning                   |
| Infrastructure      | Port scan, subdomain takeover, secrets scanning             |
| Advanced            | Race condition, business logic, file upload, browser-driven |

**AI integration inside the engine**

- `AIPayloadGenerator` — calls the configured LLM to craft context-aware payloads for each
  injection category, improving detection beyond static wordlists.
- `AnomalyDetector` (ML) — anomaly-based detection layer on top of rule-based scanners.
- `AITriageModule` — post-scan LLM triage; writes bounty-ready descriptions.
- Provider manager supports: OpenAI, Anthropic, Gemini, Groq, Mistral, Ollama, LM Studio,
  OpenRouter, LiteLLM — selected via `LLM_PROVIDER` (reuses the same `.env` key as the
  main agent factory).

**Agent tool surface**

Two tools are exposed to the LangGraph agents via `src/agent/lc_tools.py`:

| Tool                      | Purpose                                      |
| ------------------------- | -------------------------------------------- |
| `tool_start_pentest`      | Launch a scan; returns `scan_id`             |
| `tool_get_pentest_status` | Poll `scan_id`; returns status + finding count |

Findings created by the engine are queryable via the existing `tool_list_findings` /
`tool_get_finding` / `tool_find_similar_findings` tools (filter by `tool='pentest'`).

**Slack commands**

| Command                        | Action                                    |
| ------------------------------ | ----------------------------------------- |
| `/pentest <url>`               | Quick scan                                |
| `/pentest <url> standard\|full` | Standard or full scan                     |
| `/pentest status <scan_id>`    | Poll scan progress                        |
| `/pentest report <scan_id>`    | Show paginated findings from a scan       |

**Scope guardrail**

`PENTEST_ALLOWED_SCOPES` in `.env` is a comma-separated list of hostnames. A scan request
whose target hostname does not match (exact or subdomain) is rejected before any network
activity. If the list is empty, all targets are allowed (development mode only).

---

### GitHub Poller (`src/services/poller.py`)

Fallback when a webhook is missed. Polls GitHub every `POLLING_INTERVAL_SECONDS` (default 300s):

- Queries `MAX(github_run_id)` from the DB — only processes runs newer than the stored maximum
- Filters `conclusion in (success, failure)` — skips in_progress/cancelled runs
- Deduplication in the processor ensures no duplicate findings are stored even if the webhook already handled the run

### PR Review Bot (`src/services/pr_reviewer.py`)

Automatically performs a security review when a developer opens a Pull Request:

1. Receives a `pull_request` webhook event from GitHub (verified HMAC-SHA256)
2. Calls the GitHub API to retrieve the list of changed files
3. Queries the DB for findings that match those file paths
4. LLM generates a review comment in Vietnamese
5. Posts the comment to the PR via the GitHub API

No new scan is triggered — it reuses findings already stored in the DB from previous CI runs. Response time is under 30 seconds.

See details: [pr-review-bot.md](./pr-review-bot.md)

### Enricher (`src/services/enricher.py`)

Enriches each finding after parsing and before storing:

- **CWE name** — lookup from the `cwe2` library (best-effort)
- **OWASP Top 10 2021** — mapping of 80 CWEs to categories (A01–A10)
- **CVSS score** — retained if the parser already provides it; falls back from severity (critical→9.5, high→7.5, ...)

---

## Data Model

```sql
pentest_scans (
  scan_id         VARCHAR(64) PRIMARY KEY,  -- UUID
  target_url      VARCHAR(2048),
  status          VARCHAR(32),              -- pending / running / completed / failed
  scan_mode       VARCHAR(32),              -- quick / standard / full
  total_findings  INTEGER,
  started_at      TIMESTAMPTZ,
  completed_at    TIMESTAMPTZ,
  error_message   TEXT,
  requested_by    VARCHAR(128)              -- Slack user_id
)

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
  embedding            VECTOR(768),        -- pgvector; dim = settings.embedding_dim

  -- AI analysis
  ai_explanation       TEXT,
  ai_remediation_diff  TEXT,
  ai_confidence        VARCHAR(32),

  -- Autonomous triage (advisory only — never changes status)
  ai_triage_verdict    VARCHAR(32),        -- likely_true_positive / likely_false_positive / uncertain
  ai_triage_reason     TEXT,
  triaged_at           TIMESTAMPTZ,

  -- Fix-PR verification loop
  fix_pr_url           VARCHAR(512),
  fix_pr_branch        VARCHAR(256),
  fix_status           VARCHAR(32),        -- pr_open / verified_resolved / still_present / verification_failed
  fix_verified_at      TIMESTAMPTZ,

  -- Cross-finding correlation
  correlation_group    VARCHAR(64),        -- SHA-256(cwe|top_dir|rule_family)[:16], indexed

  -- Human audit trail
  approved_by          VARCHAR(128),
  approved_at          TIMESTAMPTZ,
  approval_reason      TEXT,
  created_at           TIMESTAMPTZ,
  updated_at           TIMESTAMPTZ
)
```

---

## Technology Stack

| Layer                  | Technology                                                     |
| ---------------------- | -------------------------------------------------------------- |
| **Runtime**            | Python 3.13                                                    |
| **Web framework**      | FastAPI 0.115 + Uvicorn                                        |
| **Database**           | PostgreSQL 17 (asyncpg, TIMESTAMPTZ)                           |
| **ORM / Migration**    | SQLAlchemy 2.0 async + Alembic                                 |
| **Agent framework**    | LangGraph (ReAct subgraphs + LLM supervisor routing)           |
| **Agent checkpointer** | `AsyncPostgresSaver` — persists graph state per thread         |
| **Agent memory store** | `AsyncPostgresStore` — cross-session episodic facts            |
| **LLM providers**      | DeepSeek · Gemini · OpenAI · Anthropic (pluggable via factory) |
| **Slack**              | `slack-bolt` Socket Mode                                       |
| **HTTP client**        | httpx (async, main app) · requests (pentest engine, sync)      |
| **Enrichment**         | `cwe2` (CWE DB) + OWASP mapping                                |
| **Vector search**      | pgvector (PostgreSQL extension) — cosine distance on `findings.embedding` |
| **Embedding providers**| Jina (default, free) · OpenAI · Gemini — OpenAI-compatible interface |
| **RAG retrieval**      | `LexicalFindingRetriever` (default) or `PgVectorFindingRetriever` (with fallback) |
| **Guardrails**         | `detect-secrets` + regex PII scrub                             |
| **Container**          | Docker + Docker Compose (3 services)                           |
| **Agent evaluation**   | pytest + `FakeListChatModel` + LangSmith (optional)            |
| **Pentest engine**     | `src/pentest/` — 30+ vuln modules, synchronous, ThreadPoolExecutor-isolated |
| **Browser automation** | Playwright (`SmartBrowserTester`) — JS-rendered target support  |
| **Pentest AI**         | `AIPayloadGenerator` + `AnomalyDetector` + `AITriageModule`   |
| **Pentest providers**  | OpenAI · Anthropic · Gemini · Groq · Mistral · Ollama · LM Studio · OpenRouter · LiteLLM |
| **Plugin system**      | `PluginManager` — drop YAML or Python plugins into `src/pentest/plugins/` |

---

## Security Design

| Concern                 | Implementation                                                                                                                                                                                                                 |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Webhook auth**        | `X-Webhook-Token` header — matched against `CI_WEBHOOK_TOKEN`                                                                                                                                                                  |
| **PII in findings**     | Layer 3: scrub email/IP/secrets before writing to DB and before calling the LLM                                                                                                                                                |
| **Prompt injection**    | Layer 4: 8 regex patterns + 2000 char limit before entering LangGraph                                                                                                                                                          |
| **Destructive actions** | `create_fix_pr` — LangGraph `interrupt` pauses the graph; resumes only on explicit user confirmation. `approve` / `revoke` — reason >= 20 chars required; serves as both confirmation and stored audit trail (no graph interrupt). |
| **Audit trail**         | `approved_by`, `approved_at`, `approval_reason` (min 20 chars)                                                                                                                                                                 |
| **Zip Bomb**            | Skip any file exceeding 50MB when unzipping artifacts                                                                                                                                                                          |
| **Dedup**               | SHA-256 prevents duplicate findings from multiple CI runs                                                                                                                                                                      |
| **Non-root container**  | Dockerfile runs as user `appuser`                                                                                                                                                                                              |
