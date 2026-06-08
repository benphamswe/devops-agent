# Architecture — DevSec Agent

## Overview

DevSec Agent là hệ thống DevSecOps tích hợp AI, nhận findings từ CI/CD pipeline, phân tích bằng Gemini, và tương tác với developer qua Slack. Không cần frontend riêng.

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
│   │ (image + │  │  (SAST)  │  │  (SCA)   │  │  (secrets)   │   │
│   │   fs)    │  │          │  │          │  │              │   │
│   └────┬─────┘  └────┬─────┘  └────┬─────┘  └──────┬───────┘   │
│        └─────────────┴──────────────┴────────────────┘          │
│                    SARIF / JSON artifacts                        │
│                          │                                       │
│              POST /webhook/pipeline-complete                     │
└─────────────────────────┬────────────────────────────────────────┘
                          │ webhook
                          ▼
┌──────────────────────────────────────────────────────────────────┐
│                    DevSec Agent (FastAPI)                         │
│                                                                  │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │                   Webhook Handler                        │    │
│  │  POST /webhook/pipeline-complete → asyncio.create_task  │    │
│  └─────────────────────────┬───────────────────────────────┘    │
│                            │ background                          │
│  ┌─────────────────────────▼───────────────────────────────┐    │
│  │                    Processor Pipeline                    │    │
│  │                                                         │    │
│  │  GitHub API → Download artifacts (ZIP)                  │    │
│  │       ↓                                                 │    │
│  │  Normalizer — parse SARIF / Trivy JSON / DepCheck JSON  │    │
│  │       ↓                                                 │    │
│  │  Dedup — SHA-256(rule_id + file_path + message)         │    │
│  │       ↓                                                 │    │
│  │  PostgreSQL — INSERT findings                           │    │
│  │       ↓                                                 │    │
│  │  Slack Notify — critical/high → #security-alerts        │    │
│  └─────────────────────────────────────────────────────────┘    │
│                                                                  │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │              Gemini Agent (tool use loop)                │    │
│  │                                                         │    │
│  │  User message → Gemini → tool calls → execute → reply   │    │
│  │                                                         │    │
│  │  Tools: list_findings · get_finding · approve_finding   │    │
│  │         revoke_finding · get_stats · create_fix_pr      │    │
│  └─────────────────────────────────────────────────────────┘    │
│                                                                  │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │                   Slack Interface                        │    │
│  │                  (Socket Mode — no public URL)           │    │
│  │                                                         │    │
│  │  Slash commands: /findings /explain /approve /revoke    │    │
│  │                  /secstats                              │    │
│  │  Events: @mention → agent · DM → agent                 │    │
│  │          thread message → agent (no tag needed)         │    │
│  └─────────────────────────────────────────────────────────┘    │
└──────────────────────────────────────────────────────────────────┘
                          │
                          ▼
┌──────────────────────────────────────────────────────────────────┐
│                    PostgreSQL 17                                  │
│           findings table (dedup, audit trail, AI output)         │
└──────────────────────────────────────────────────────────────────┘
                          │
                    create_fix_pr
                          │
                          ▼
┌──────────────────────────────────────────────────────────────────┐
│                      GitHub API                                  │
│        create branch → commit fix → open Pull Request            │
└──────────────────────────────────────────────────────────────────┘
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

### Processor Pipeline (`src/services/processor.py`)

Chạy background sau khi webhook nhận được `run_id`:

```
list_artifacts(run_id)
  → filter by PARSEABLE_PREFIXES (trivy/semgrep/codeql/snyk/...)
  → download_artifact_files() — unzip, guard Zip Bomb > 50MB
  → parse_file() — SARIF / Trivy JSON / DepCheck JSON / SpotBugs XML
  → dedup SHA-256(rule_id|file_path|message[:200])
  → INSERT findings (skip on IntegrityError = duplicate)
  → notify_new_finding() — Slack notify cho critical/high
```

### Normalizer (`src/services/normalizer.py`)

Lenient parser — mỗi file isolated, 1 lỗi không kill cả batch:

| Format | Tool | Parser |
|---|---|---|
| SARIF 2.1.x | Semgrep, CodeQL, Trivy | `_parse_sarif()` |
| JSON `Results[]` | Trivy | `_parse_trivy()` |
| JSON `dependencies[]` | OWASP DepCheck | `_parse_depcheck()` |
| XML `BugInstance` | SpotBugs | `_parse_spotbugs_xml()` |

### Gemini Agent (`src/agent/agent.py`)

Multi-turn agentic loop — tối đa 5 vòng tool call:

```
user message
  → Gemini (system prompt + tool declarations)
  → tool_calls[] trong response
  → execute tools concurrently
  → FunctionResponse → Gemini
  → lặp lại cho đến khi không còn tool call
  → trả text cuối cho Slack
```

### Tools (`src/agent/tools.py`)

| Tool | Mô tả | Confirm? |
|---|---|---|
| `list_findings(severity, status, limit)` | Lọc findings từ DB | Không |
| `get_finding(finding_id)` | Chi tiết 1 finding | Không |
| `get_stats()` | Thống kê tổng hợp | Không |
| `approve_finding(id, reason, by)` | Approve + audit trail | **Có** |
| `revoke_finding(id, reason, by)` | Revoke approval | **Có** |
| `create_fix_pr(finding_id, by)` | Tạo GitHub PR fix | **Có** |

### create_fix_pr Flow

```
finding_id
  → get default branch SHA
  → create branch fix/devsec-{id}-{rule_id}
  → if tool in (Trivy, Snyk, DepCheck):
      parse package + fixed_version từ message (regex → Gemini fallback)
      find package.json (be/ → fe/ → root)
      bump version → git commit
  → else (Semgrep, CodeQL):
      fetch file content
      Gemini generate fixed_content
      git commit
  → create PR → return PR URL
```

---

## Data Model

```sql
findings (
  id              SERIAL PRIMARY KEY,
  rule_id         VARCHAR(256),       -- CVE-2024-xxx / semgrep.rule.id
  tool            VARCHAR(64),        -- Trivy / Semgrep / Snyk / ...
  severity        VARCHAR(32),        -- critical / high / medium / low / info
  message         TEXT,
  file_path       VARCHAR(512),
  line_number     INTEGER,
  cwe_id          VARCHAR(32),
  cvss_score      FLOAT,
  owasp_category  VARCHAR(128),
  status          VARCHAR(32),        -- pending_review → ai_analyzed → approved / revoked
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
| **Database** | PostgreSQL 17 (asyncpg driver) |
| **ORM / Migration** | SQLAlchemy 2.0 async + Alembic |
| **AI** | Google Gemini (`google-generativeai`, structured tool use) |
| **Slack** | `slack-bolt` Socket Mode (không cần public URL) |
| **HTTP client** | httpx (async) |
| **Container** | Docker + Docker Compose |

---

## Security Design

- **Webhook auth**: `X-Webhook-Token` header — phải match `CI_WEBHOOK_TOKEN` trong `.env`
- **Destructive actions**: `approve`, `revoke`, `create_fix_pr` — agent luôn hỏi xác nhận user trước khi thực thi
- **Audit trail**: mọi approve/revoke lưu `approved_by`, `approved_at`, `approval_reason` (min 20 chars)
- **Zip Bomb guard**: skip file > 50MB khi unzip artifacts
- **Dedup**: SHA-256 hash prevent duplicate findings từ nhiều run
- **Non-root container**: Dockerfile chạy với user `appuser`
