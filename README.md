# devsec-agent

DevSecOps AI Agent — nhận SAST findings từ CI/CD, phân tích bằng Gemini, tương tác qua Slack.

Không cần frontend. Developer làm việc ngay trong Slack.

## Kiến trúc

```
GitHub Actions (sast-action)
        │ POST /webhook/pipeline-complete
        ▼
FastAPI (webhook receiver + REST API)
        │
        ▼
SQLite ← Normalizer (SARIF/XML/JSON) ← GitHub Artifacts
        │
        ▼
Gemini Agent (tool use)
        │
        ▼
Slack (Socket Mode — không cần public URL)
  ├── /findings [severity]   — list findings cần review
  ├── /explain <id>          — AI phân tích tiếng Việt
  ├── /approve <id> <reason> — approve finding (audit trail)
  ├── /revoke <id> <reason>  — revoke finding
  ├── /secstats              — dashboard summary
  └── @mention / DM          — agentic free-text chat
```

## Điểm khác biệt so với chatbot đơn giản

Agent có **tool use** — tự gọi DB, tự reason, hỏi confirm trước khi thực thi destructive actions.

Ví dụ:
```
User: "có finding critical nào chưa review không, cái nào fix dễ nhất?"
Agent: [gọi list_findings(severity=critical, status=pending_review)]
     → "Có 3 findings critical: #12 SQL Injection, #15 Hardcoded Secret, #18 XSS.
        Cái dễ fix nhất là #15 (hardcoded secret). Bạn muốn tôi phân tích không?"
```

## Chạy local

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # điền Slack tokens + Gemini key

uvicorn src.main:app --reload --port 8000
```

Swagger: `http://localhost:8000/docs`

## Setup Slack App

1. Tạo app tại https://api.slack.com/apps
2. **Socket Mode**: bật, tạo App-Level Token (`xapp-...`) với scope `connections:write`
3. **Bot Token Scopes**: `chat:write`, `commands`, `app_mentions:read`, `im:read`, `im:write`, `reactions:write`
4. **Slash Commands**: tạo `/findings`, `/explain`, `/approve`, `/revoke`, `/secstats` — Request URL tùy ý (Socket Mode không dùng URL)
5. **Event Subscriptions**: subscribe `app_mention`, `message.im`
6. Install app vào workspace

## Env vars

Xem `.env.example` để biết đầy đủ. Bắt buộc:
`SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`, `SLACK_SIGNING_SECRET`, `GEMINI_API_KEY`
# devops-agent
# devops-agent
