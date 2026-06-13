# DevSec Agent

> **Đồ án tốt nghiệp** — Hệ thống DevSecOps tích hợp multi-agent AI vào CI/CD pipeline. Nhận SAST/SCA findings tự động, phân tích bằng LangGraph agents, tương tác qua Slack, tự tạo GitHub PR fix.

Không cần frontend. Developer làm việc ngay trong Slack.

---

## Mục lục

- [Tổng quan](#tổng-quan)
- [Kiến trúc hệ thống](#kiến-trúc-hệ-thống)
- [Tính năng](#tính-năng)
- [Tech Stack](#tech-stack)
- [Cài đặt & Chạy thử](#cài-đặt--chạy-thử)
- [Biến môi trường](#biến-môi-trường)
- [Cấu trúc thư mục](#cấu-trúc-thư-mục)
- [So sánh với ChatSystem (tienbui)](#so-sánh-với-chatsystem-tienbui)

---

## Tổng quan

Hệ thống áp dụng triết lý **Shift Left Security** — phát hiện lỗ hổng càng sớm càng tốt trong vòng đời phát triển, thay vì chờ đến production.

Khi developer push code lên GitHub, CI/CD pipeline tự động chạy **Trivy + Semgrep + Snyk** song song. Kết quả được **DevSec Agent** kéo về qua webhook (fallback: periodic poll), chuẩn hóa từ SARIF/JSON, enrich với CWE/CVSS/OWASP metadata, scrub PII, dedup bằng SHA-256, lưu vào **PostgreSQL**, rồi notify ngay vào **Slack**.

Khác với hệ thống ChatOps truyền thống, DevSec Agent dùng **LangGraph multi-agent** — router keyword đưa message đến đúng specialist, mỗi agent tự gọi tools và reason — thay vì chỉ tra lệnh có sẵn.

```
Developer nhắn: "có finding critical nào chưa review không, cái nào fix dễ nhất?"

AnalysisAgent: [gọi list_findings(severity=critical, status=pending_review)]
             → "Có 3 findings critical: #12 SQL Injection, #15 Hardcoded Secret, #18 XSS.
                Dễ fix nhất là #15 (hardcoded secret). Muốn tôi tạo PR fix luôn không?"
```

---

## Kiến trúc hệ thống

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
│  Guardrails L3 — scrub PII (email, IP, secrets)                  │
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
│  │        └────────────────┴──────────────────┘            │   │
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

## Tính năng

### Ingest & Dedup

- Webhook nhận `run_id` từ GitHub Actions → background pull artifacts
- **GitHub Poller**: fallback poll mỗi 5 phút, chỉ lấy runs mới hơn `MAX(github_run_id)` trong DB
- Parse **SARIF 2.1.x** (Semgrep, CodeQL, Trivy), **Trivy JSON**, **DepCheck JSON**, **SpotBugs XML** — mỗi file isolated
- SHA-256 dedup: `hash(rule_id | file_path | message[:200])` — không lưu trùng dù chạy nhiều lần

### Enrichment

- **CWE name** — lookup từ `cwe2` library
- **OWASP Top 10 2021** — mapping 80 CWE → category (A01–A10)
- **CVSS score** — giữ nếu tool đã trả, fallback từ severity label

### Guardrails (4 lớp)

| Layer | Where | What |
|---|---|---|
| L1 | webhook | `X-Webhook-Token` auth |
| L2 | FastAPI | Pydantic schema validation |
| L3 | processor | PII scrub (email, IP, secrets via detect-secrets) |
| L4 | agent | Prompt injection guard (8 patterns) + 2000 char limit |

### LangGraph Multi-Agent + Conversation Memory

- **Keyword router** — regex 0 API call → đưa đến đúng specialist (`tạo thử pr` → RemediationAgent)
- **AnalysisAgent** — `list_findings`, `get_finding`, `get_stats`
- **RemediationAgent** — `get_finding`, `create_fix_pr`
- **AuditAgent** — `get_finding`, `approve_finding`, `revoke_finding`
- **MemorySaver checkpointing** — mỗi Slack thread nhớ toàn bộ context, agent hiểu "nó" / "cái đó" / follow-up tự nhiên
- Retry 3× với delay 60s khi gặp rate limit (429)

### Pluggable LLM Provider Factory

- **DeepSeek** (default, paid tier — không rate limit)
- **Gemini 2.5 Flash** (OpenAI-compat endpoint)
- **OpenAI GPT-4o**
- **Anthropic Claude**
- Đổi provider: 1 dòng trong `.env`, không sửa code

### Auto Fix PR (`create_fix_pr`)

- **Dependency CVE**: parse package + version → tìm `package.json` → bump → commit → PR
- **Code finding**: LLM generate fixed_content → commit patch → PR
- Branch convention: `fix/devsec-{id}-{rule_id_slug}`

### PR Review Bot

- Mở PR trên GitHub → webhook → `POST /webhook/github`
- Verify HMAC-SHA256 chữ ký (ngăn giả mạo)
- Query findings khớp với files thay đổi trong PR
- LLM generate review comment tiếng Việt: severity, file, gợi ý fix, khuyến nghị merge
- Auto post comment lên PR trong < 30 giây — không cần reviewer nhớ check security

### Slack-native Interface

- **Socket Mode** — không cần public URL, không expose port
- Thread reply không cần tag bot
- 5 slash commands: `/findings`, `/explain`, `/approve`, `/revoke`, `/secstats`
- DM với bot = personal DevSecOps assistant

---

## Tech Stack

| Layer | Công nghệ |
|---|---|
| **Runtime** | Python 3.13 |
| **Web framework** | FastAPI 0.115 + Uvicorn |
| **Database** | PostgreSQL 17 (asyncpg, TIMESTAMPTZ) |
| **ORM / Migration** | SQLAlchemy 2.0 async + Alembic |
| **Agent framework** | **LangGraph** (ReAct subgraphs + supervisor routing) |
| **LLM providers** | DeepSeek · Gemini · OpenAI · Anthropic (factory pattern) |
| **Slack** | `slack-bolt` Socket Mode |
| **HTTP client** | httpx (async) |
| **Enrichment** | `cwe2` + OWASP Top 10 2021 mapping |
| **Guardrails** | `detect-secrets` + regex PII scrub |
| **Container** | Docker + Docker Compose (3 services) |

---

## Cài đặt & Chạy thử

### Yêu cầu

- Docker Desktop 4.x+
- GitHub PAT (scope: `repo`, `workflow`)
- API key của 1 LLM provider (DeepSeek khuyên dùng)
- Slack App (Socket Mode, Bot Token, App-Level Token)

### Docker Compose (khuyên dùng)

```bash
# 1. Cấu hình
cp .env.example .env    # điền các biến bắt buộc

# 2. Chạy
docker compose up --build

# 3. Kiểm tra
curl http://localhost:8000/health
# → {"status":"ok"}
```

Docker Compose tự động: PostgreSQL → Alembic migration → FastAPI + Slack Socket Mode + GitHub Poller.

### Local (không Docker)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
uvicorn src.main:app --reload --port 8000

 1. Cài uv:
  curl -LsSf https://astral.sh/uv/install.sh | sh
  Sau khi xong, nạp lại PATH:
  source $HOME/.local/bin/env.fish
  (hoặc mở terminal mới; kiểm tra uv --version)

  2. Lấy Python 3.13 + tạo venv:
  uv python install 3.13
  uv venv --python 3.13 .venv
  source .venv/bin/activate.fish
  python --version   # Python 3.13.x
  
  source $HOME/.local/bin/env.fish
  (hoặc mở terminal mới; kiểm tra uv --version)

  2. Lấy Python 3.13 + tạo venv:
  uv python install 3.13
  uv venv --python 3.13 .venv
  source .venv/bin/activate.fish
  python --version   # Python 3.13.x

  3. Cài deps & chạy:
  uv pip install -r requirements.txt
  env DATABASE_URL=postgresql+asyncpg://devsec:devsec@localhost:5432/devsec uvicorn src.main:app --reload --port 8000
```

Swagger UI: `http://localhost:8000/docs`

---

## Biến môi trường

| Biến | Mô tả | Bắt buộc |
|---|---|---|
| `DATABASE_URL` | PostgreSQL async URL | ✅ |
| `POSTGRES_PASSWORD` | Password cho Docker Compose | ✅ |
| `GITHUB_TOKEN` | Classic PAT (scope: `repo` + `workflow`) | ✅ |
| `GITHUB_OWNER` | GitHub username/org | ✅ |
| `GITHUB_REPO` | Tên repo chứa CI pipeline | ✅ |
| `LLM_PROVIDER` | `deepseek` \| `gemini` \| `openai` \| `anthropic` | ✅ |
| `DEEPSEEK_API_KEY` | DeepSeek API key | khi dùng DeepSeek |
| `GEMINI_API_KEY` | Google AI Studio key | khi dùng Gemini |
| `OPENAI_API_KEY` | OpenAI API key | khi dùng OpenAI |
| `ANTHROPIC_API_KEY` | Anthropic API key | khi dùng Anthropic |
| `SLACK_BOT_TOKEN` | `xoxb-...` OAuth token | ✅ |
| `SLACK_APP_TOKEN` | `xapp-...` Socket Mode token | ✅ |
| `SLACK_SIGNING_SECRET` | 32-char hex | ✅ |
| `SLACK_NOTIFY_CHANNEL` | Channel nhận alert (vd: `#security-alerts`) | ✅ |
| `CI_WEBHOOK_TOKEN` | Token xác thực webhook từ CI | Khuyên dùng |
| `POLLING_INTERVAL_SECONDS` | Poll interval (default: 300) | — |
| `POLLING_BRANCH` | Branch để poll (default: `main`) | — |

```bash
# Tạo CI_WEBHOOK_TOKEN ngẫu nhiên
python3 -c "import secrets; print(secrets.token_hex(16))"
```

---

## Cấu trúc thư mục

```
devsec-agent/
├── src/
│   ├── main.py                  # FastAPI app, startup: init_db + Slack + Poller
│   ├── api/
│   │   ├── findings.py          # GET /findings/, GET /findings/{id}
│   │   └── webhook.py           # POST /webhook/pipeline-complete
│   ├── agent/
│   │   ├── agent.py             # Entry point — DevSecAgent, retry logic, guardrails L4, thread_id
│   │   ├── graph.py             # LangGraph StateGraph: router → 3 specialists + MemorySaver
│   │   ├── state.py             # AgentState(TypedDict): messages, user_id, next
│   │   ├── lc_tools.py          # @tool wrappers cho LangGraph (6 tools)
│   │   └── tools.py             # Tool implementations (DB queries, GitHub PR logic)
│   ├── core/
│   │   ├── config.py            # Pydantic Settings (LLM_PROVIDER + all provider keys)
│   │   ├── db.py                # SQLAlchemy async engine
│   │   └── guardrails.py        # ScrubbingService + InjectionGuardrail
│   ├── llm/
│   │   ├── factory.py           # get_llm() — dynamic import từ registry
│   │   └── providers/
│   │       ├── deepseek.py      # ChatOpenAI(base_url=api.deepseek.com)
│   │       ├── gemini.py        # ChatOpenAI(base_url=generativelanguage...)
│   │       ├── openai.py        # ChatOpenAI()
│   │       └── anthropic.py     # ChatAnthropic()
│   ├── models/
│   │   └── entities.py          # Finding ORM (TIMESTAMPTZ, dedup_hash unique)
│   ├── services/
│   │   ├── processor.py         # Pipeline: artifact → parse → enrich → scrub → dedup → store
│   │   ├── normalizer.py        # Parsers: SARIF / Trivy JSON / DepCheck / SpotBugs XML
│   │   ├── enricher.py          # CWE name + OWASP Top 10 2021 + CVSS fallback
│   │   ├── github_client.py     # GitHub API: artifacts, branch, commit, PR, PR files, PR comment
│   │   ├── poller.py            # GitHubPoller — background asyncio loop, delta poll
│   │   ├── pr_reviewer.py       # PR Review Bot: query findings → LLM → post GitHub comment
│   │   └── llm_service.py       # Single-turn LLM (dùng cho /explain command)
│   └── slack/
│       ├── app.py               # slack_app instance (tách riêng tránh circular import)
│       ├── events.py            # handle_message + notify_new_finding
│       └── commands.py          # /findings /explain /approve /revoke /secstats
├── migrations/
│   └── versions/                # Alembic migrations
├── docs/
│   ├── README.md                # Index tài liệu
│   ├── architecture.md          # System diagram, data model, security design
│   ├── getting-started.md       # A→Z: lấy token, cấu hình, chạy, test
│   ├── api-reference.md         # REST, slash commands, agent tools, create_fix_pr
│   ├── pr-review-bot.md         # PR Review Bot: luồng, HMAC, so sánh hệ thống khác
│   └── integration-essay.md     # Kết nối với repo essay
├── docker-compose.yml           # 3 services: db → migrate → app
├── Dockerfile                   # python:3.13-slim, non-root appuser
├── requirements.txt
├── alembic.ini
└── .env.example
```

---

Xem [`docs/`](./docs/) để biết chi tiết setup, architecture, và integration guide.
