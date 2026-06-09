# Getting Started — A to Z

Hướng dẫn dựng DevSec Agent từ đầu đến lúc nhận finding trong Slack.

---

## Yêu cầu

| Tool | Version | Lấy ở đâu |
|---|---|---|
| Docker Desktop | 4.x+ | docker.com/products/docker-desktop |
| VS Code | — | code.visualstudio.com |
| Git | — | git-scm.com |
| Tài khoản GitHub | — | github.com |
| Tài khoản Slack (Workspace admin) | — | slack.com |
| API key của ít nhất 1 LLM provider | — | xem Bước 2 |

---

## Bước 1 — Lấy GitHub Token

1. Vào **github.com → Settings → Developer settings → Personal access tokens → Tokens (classic)**
2. Bấm **Generate new token (classic)**
3. Đặt tên: `devsec-agent`, Expiration: **90 days**
4. Tick scopes: ✅ `repo` · ✅ `workflow`
5. Bấm **Generate token** → Copy ngay (chỉ hiện 1 lần)

> ⚠️ Dùng classic PAT. Fine-grained PAT thường bị chặn bởi org policy.

---

## Bước 2 — Lấy LLM API Key

Chọn **1 trong 4 provider** (có thể dùng nhiều cùng lúc):

### DeepSeek (khuyên dùng — giá rẻ, không rate limit free tier)

1. Vào **platform.deepseek.com → API Keys**
2. Bấm **Create new API key** → Copy `sk-...`

### Google Gemini

1. Vào **aistudio.google.com/apikey**
2. Bấm **Create API key** → Copy `AIza...`

### OpenAI

1. Vào **platform.openai.com/api-keys**
2. Bấm **Create new secret key** → Copy `sk-...`

### Anthropic

1. Vào **console.anthropic.com/settings/keys**
2. Bấm **Create Key** → Copy `sk-ant-...`

---

## Bước 3 — Tạo Slack App

### 3.1 Tạo app mới

1. Vào **api.slack.com/apps** → **Create New App** → **From scratch**
2. App Name: `devsec-agent`, Workspace: chọn workspace → **Create App**

### 3.2 Bật Socket Mode

1. Sidebar → **Socket Mode** → Toggle ON
2. Token Name: `socket-token`, Add Scope: `connections:write` → **Generate**
3. Copy token `xapp-1-...` → đây là `SLACK_APP_TOKEN`

### 3.3 Bot Token Scopes

Sidebar → **OAuth & Permissions** → **Bot Token Scopes** → Add:
```
chat:write
commands
app_mentions:read
im:read
im:write
reactions:write
message.channels
```

### 3.4 Subscribe Events

Sidebar → **Event Subscriptions** → Toggle ON → **Subscribe to bot events**:
```
app_mention
message.im
message.channels
```
→ **Save Changes**

### 3.5 Tạo Slash Commands

Sidebar → **Slash Commands** → **Create New Command** (làm 5 lần):

| Command | Short Description |
|---|---|
| `/findings` | List security findings |
| `/explain` | AI explain a finding |
| `/approve` | Approve a finding |
| `/revoke` | Revoke a finding |
| `/secstats` | Security dashboard stats |

> Request URL: để trống — Socket Mode không cần URL.

### 3.6 Lấy Signing Secret

Sidebar → **Basic Information** → **App Credentials** → **Show** bên cạnh **Signing Secret** → Copy hex 32 ký tự → `SLACK_SIGNING_SECRET`

### 3.7 Install App

Sidebar → **OAuth & Permissions** → **Install to Workspace** → **Allow** → Copy **Bot User OAuth Token** `xoxb-...` → `SLACK_BOT_TOKEN`

---

## Bước 4 — Cấu hình .env

```bash
cd devsec-agent
cp .env.example .env
```

Điền đầy đủ:

```env
# PostgreSQL (Docker Compose tự xử lý)
DATABASE_URL=postgresql+asyncpg://devsec:devsec@db:5432/devsec
POSTGRES_PASSWORD=devsec

# GitHub (từ Bước 1)
GITHUB_TOKEN=ghp_xxxxxxxxxxxxxxxxxxxx
GITHUB_OWNER=your-github-username
GITHUB_REPO=your-repo-name

# LLM Provider — chọn 1: deepseek | gemini | openai | anthropic
LLM_PROVIDER=deepseek

# DeepSeek (từ Bước 2)
DEEPSEEK_API_KEY=sk-xxxxxxxxxxxxxxxxxxxx
DEEPSEEK_MODEL=deepseek-chat

# Gemini (cũng dùng cho dependency parsing trong tools.py)
GEMINI_API_KEY=AIzaxxxxxxxxxxxxxxxxxxxx
GEMINI_MODEL=gemini-2.5-flash

# OpenAI (để trống nếu không dùng)
OPENAI_API_KEY=
OPENAI_MODEL=gpt-4o

# Anthropic (để trống nếu không dùng)
ANTHROPIC_API_KEY=
ANTHROPIC_MODEL=claude-opus-4-8

# Slack (từ Bước 3)
SLACK_BOT_TOKEN=xoxb-xxxx-xxxx-xxxx
SLACK_APP_TOKEN=xapp-1-xxxx-xxxx-xxxx
SLACK_SIGNING_SECRET=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
SLACK_NOTIFY_CHANNEL=#security-alerts

# Webhook auth
CI_WEBHOOK_TOKEN=your-random-secret-here

# Poller (optional)
POLLING_INTERVAL_SECONDS=300
POLLING_BRANCH=main
```

```bash
# Tạo CI_WEBHOOK_TOKEN ngẫu nhiên
python3 -c "import secrets; print(secrets.token_hex(16))"
```

---

## Bước 5 — Chạy với Docker Compose

```bash
docker compose up --build
```

Docker Compose tự động: PostgreSQL healthy → Alembic migration → FastAPI + Slack + GitHub Poller.

```bash
# Kiểm tra
curl http://localhost:8000/health
# → {"status":"ok"}

docker compose logs app --tail=20
# → DevSec Agent started — Slack Socket Mode + GitHub Poller active
# → Poller started — interval=300s
```

---

## Bước 6 — Expose ra ngoài (để GitHub Actions gọi được)

### VS Code Dev Tunnels (khuyên dùng)

1. VS Code → tab **Ports** → **Add Port** → `8000`
2. Cột **Visibility** → **Public**
3. Copy URL `https://xxxx-8000.asse.devtunnels.ms`

```bash
curl https://xxxx-8000.asse.devtunnels.ms/health
# → {"status":"ok"}
```

---

## Bước 7 — Thêm Secrets vào repo essay

**github.com/[owner]/[repo] → Settings → Secrets and variables → Actions**:

| Secret | Giá trị |
|---|---|
| `DEVSEC_AGENT_URL` | URL tunnel hoặc server |
| `DEVSEC_AGENT_TOKEN` | Giá trị `CI_WEBHOOK_TOKEN` trong `.env` |

---

## Bước 8 — Invite bot vào Slack channel

```
/invite @devsec-agent
```

---

## Bước 9 — Test end-to-end

```bash
# Trigger xử lý thủ công
curl -X POST https://xxxx-8000.asse.devtunnels.ms/webhook/pipeline-complete \
  -H "Content-Type: application/json" \
  -H "X-Webhook-Token: <CI_WEBHOOK_TOKEN>" \
  -d '{"run_id": <RUN_ID>, "repository": "owner/repo", "pipeline_status": "passed"}'

# Xem findings
curl https://xxxx-8000.asse.devtunnels.ms/findings/ | python3 -m json.tool
```

```
# Trong Slack
@devsec-agent có bao nhiêu lỗi critical?
@devsec-agent liệt kê findings chưa review
@devsec-agent tạo PR fix finding 1

/secstats
/findings high
/explain 1
```

---

## Đổi LLM Provider

Chỉ cần đổi 1 dòng trong `.env`:

```env
LLM_PROVIDER=anthropic   # deepseek | gemini | openai | anthropic
```

Rồi restart:
```bash
docker compose restart app
```

Không cần rebuild image, không sửa code.

---

## Thêm LLM Provider mới

1. Tạo `src/llm/providers/<name>.py`:
```python
from langchain_openai import ChatOpenAI  # hoặc langchain_xxx
from ...core.config import settings

def get_model(temperature: float = 0):
    return ChatOpenAI(
        model=settings.<name>_model,
        api_key=settings.<name>_api_key,
        base_url="https://api.<name>.com",
        temperature=temperature,
    )
```

2. Đăng ký trong `src/llm/factory.py`:
```python
_REGISTRY = {
    ...
    "<name>": "src.llm.providers.<name>",
}
```

3. Thêm vào `config.py` và `.env`, rebuild image.

---

## Troubleshooting

| Lỗi | Nguyên nhân | Fix |
|---|---|---|
| `403 Forbidden` GitHub API | Token thiếu scope | Tạo lại classic PAT với `repo` + `workflow` |
| `not_in_channel` Slack | Bot chưa được invite | `/invite @devsec-agent` |
| Bot không reply trong thread | Thiếu scope `message.channels` | Add scope → Reinstall app |
| `⏳ Gemini API đang bận` | Rate limit free tier | Đổi sang DeepSeek hoặc đợi 1 phút |
| `Unknown LLM_PROVIDER` | Sai giá trị LLM_PROVIDER | Xem danh sách: `deepseek\|gemini\|openai\|anthropic` |
| Webhook 401 | Token không khớp | Kiểm tra `CI_WEBHOOK_TOKEN` |
| Findings không có CVSS | `cwe2` chưa map được CWE | Bình thường nếu tool không trả CWE ID |
