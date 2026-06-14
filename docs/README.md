# Documentation — DevSec Agent

AI-powered DevSecOps agent: nhận SAST findings từ CI/CD, phân tích bằng LangGraph multi-agent, tương tác qua Slack, tự tạo PR fix.

---

## Index

| Doc | Nội dung |
|---|---|
| [architecture.md](./architecture.md) | System diagram, component breakdown, data model SQL, tech stack, security design |
| [flows.md](./flows.md) | Luồng hoạt động chi tiết từng tính năng: Ingest, Poller, Chat Agent, Fix PR, Approve/Revoke, PR Review Bot |
| [getting-started.md](./getting-started.md) | A→Z: lấy GitHub token, LLM API keys, tạo Slack app, chạy Docker, expose tunnel, test |
| [api-reference.md](./api-reference.md) | REST endpoints, slash commands, agent tools, create_fix_pr flow chi tiết |
| [pr-review-bot.md](./pr-review-bot.md) | PR Review Bot: luồng hoạt động, HMAC auth, so sánh với các hệ thống khác |
| [integration-essay.md](./integration-essay.md) | Kết nối với repo essay: workflow, secrets, artifacts, data flow |
| [spec/](./spec/README.md) | Spec-driven design cho 4 năng lực agent: triage tự động, verify fix PR, RAG, correlation |
| [adr/](./adr/0001-agent-intelligence-layering.md) | Architecture Decision Records: layering, mở rộng schema, RAG không cần vector DB |

---

## Quick Start

```bash
cp .env.example .env    # điền LLM_PROVIDER + keys
docker compose up --build
curl http://localhost:8000/health
# → {"status":"ok"}
```

Xem [getting-started.md](./getting-started.md) để biết cách lấy từng token.

---

## Capabilities

| Tính năng | Mô tả |
|---|---|
| **Auto ingest** | Webhook từ GitHub Actions → kéo SARIF artifacts → parse → enrich (CWE/CVSS/OWASP) → dedup SHA-256 → PostgreSQL |
| **GitHub Poller** | Fallback poll mỗi 5 phút, delta từ `MAX(github_run_id)` |
| **Guardrails 4 lớp** | Webhook auth → Pydantic → PII scrub (detect-secrets) → injection guard (8 patterns) |
| **Multi-agent chat** | Free-text Slack → keyword router → AnalysisAgent / RemediationAgent / AuditAgent / TriageAgent |
| **Triage tự động** | Đọc mã nguồn + tiền lệ (RAG) → verdict true/false positive + lý do (đề xuất, không tự đổi status) |
| **Verify fix PR** | Sau khi tạo PR fix → kiểm chứng dependency bump / vùng code đã đổi → `fix_status` |
| **RAG findings history** | Truy hồi các finding tương tự đã xử lý để agent nhất quán theo thời gian |
| **Correlation** | Gom các finding cùng nguyên nhân gốc thành 1 nhóm để giảm nhiễu trùng lặp |
| **Conversation memory** | LangGraph checkpointing — mỗi Slack thread có memory riêng, agent nhớ context qua nhiều tin nhắn |
| **Pluggable LLM** | DeepSeek · Gemini · OpenAI · Anthropic — đổi provider = 1 dòng `.env` |
| **Auto fix PR** | `tạo PR fix finding <id>` → bump version / patch code → GitHub PR tự động |
| **PR Review Bot** | Mở PR → GitHub webhook → query findings → LLM review → auto comment lên PR (< 30 giây) |
| **Slack-native** | Socket Mode — không cần public URL, không cần frontend |
| **Audit trail** | approve/revoke lưu: ai, lúc nào, lý do (min 20 chars) |

---

## Architecture Summary

```
GitHub Actions (Trivy + Semgrep + Snyk)          Developer mở Pull Request
        │ POST /webhook/pipeline-complete                  │
        │ (+poller fallback mỗi 5 phút)                   │ POST /webhook/github
        ▼                                                  ▼
FastAPI Gateway → asyncio background          PR Reviewer Service
        ↓                                       ↓ query findings cho files thay đổi
Normalizer → Enricher → Guardrails L3          ↓ LLM generate review comment
        ↓ dedup → PostgreSQL                   ↓ POST comment lên GitHub PR
Slack notify (#security-alerts)
        ↓
Developer chat trong Slack
        ↓
Guardrails L4 → Keyword Router (0 API call)
        ↓
LangGraph ReAct subgraph + MemorySaver (conversation memory per thread)
  AnalysisAgent / RemediationAgent / AuditAgent
        ↓
LLM Factory (DeepSeek / Gemini / OpenAI / Anthropic)
        ↓
create_fix_pr → GitHub Pull Request
```

Xem [architecture.md](./architecture.md) để biết chi tiết từng component.

---

## Thêm LLM Provider mới

1. Tạo `src/llm/providers/<name>.py` với `def get_model(temperature) -> BaseChatModel`
2. Đăng ký 1 dòng trong `src/llm/factory.py`
3. Thêm config vào `src/core/config.py` và `.env`
4. `LLM_PROVIDER=<name>` + `docker compose restart app`

Xem [getting-started.md](./getting-started.md#thêm-llm-provider-mới) để xem code ví dụ.
