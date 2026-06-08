# DevSec Agent — Documentation

AI-powered DevSecOps agent: nhận SAST findings từ CI/CD, phân tích bằng Gemini, tương tác qua Slack, tự tạo PR fix.

---

## Index

| Doc | Mô tả |
|---|---|
| [architecture.md](./architecture.md) | System design, data flow, component breakdown, data model |
| [getting-started.md](./getting-started.md) | Hướng dẫn A→Z: lấy token, cấu hình, chạy, test |
| [api-reference.md](./api-reference.md) | REST API, Slack commands, Agent tool reference |
| [integration-essay.md](./integration-essay.md) | Kết nối với repo essay (NestJS + Next.js) |

---

## Quick Start

```bash
# 1. Clone và cấu hình
cp .env.example .env    # điền 7 biến bắt buộc

# 2. Chạy
docker compose up --build

# 3. Test
curl http://localhost:8000/health
```

Xem [getting-started.md](./getting-started.md) để biết cách lấy từng token.

---

## Capabilities

| Tính năng | Mô tả |
|---|---|
| **Auto ingest** | Webhook từ GitHub Actions → tự kéo SARIF artifacts → parse → lưu DB |
| **AI analysis** | `/explain <id>` → Gemini giải thích lỗ hổng bằng tiếng Việt + hướng fix |
| **Agentic chat** | Free-text trong Slack → agent tự gọi tools phù hợp |
| **Auto fix PR** | `tạo PR fix finding <id>` → agent bump version / patch code → mở GitHub PR |
| **Audit trail** | Approve/revoke lưu đầy đủ: ai, khi nào, lý do gì |
| **Slack-native** | Socket Mode — không cần public URL, không cần frontend |

---

## Architecture Summary

```
GitHub Actions (Trivy + Semgrep + Snyk)
        ↓ webhook
FastAPI Gateway
        ↓ background
Processor (download artifacts → parse SARIF → dedup → PostgreSQL)
        ↓ Slack notify
Developer trong Slack
        ↓ @mention / slash command
Gemini Agent (tool use loop)
        ↓ create_fix_pr
GitHub Pull Request
```

Xem [architecture.md](./architecture.md) để biết chi tiết.
