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
| Tài khoản Google | — | Cần để tạo Gemini API key |
| Tài khoản Slack (Workspace admin) | — | slack.com |

---

## Bước 1 — Lấy GitHub Token

1. Vào **github.com → Settings → Developer settings → Personal access tokens → Tokens (classic)**
2. Bấm **Generate new token (classic)**
3. Đặt tên: `devsec-agent`
4. Expiration: **90 days** (hoặc 1 year)
5. Tick scopes:
   - ✅ `repo` (bao gồm contents:read/write, actions:read)
   - ✅ `workflow`
6. Bấm **Generate token** → Copy ngay (chỉ hiện 1 lần)

> ⚠️ Không dùng Fine-grained PAT nếu org cấm token lifetime > 366 ngày.

---

## Bước 2 — Lấy Gemini API Key

1. Vào **aistudio.google.com/apikey**
2. Đăng nhập Google account
3. Bấm **Create API key** → chọn project (hoặc tạo mới)
4. Copy API key dạng `AIza...`

---

## Bước 3 — Tạo Slack App

### 3.1 Tạo app mới

1. Vào **api.slack.com/apps** → **Create New App** → **From scratch**
2. App Name: `devsec-agent`
3. Workspace: chọn workspace của bạn → **Create App**

### 3.2 Bật Socket Mode

1. Sidebar → **Socket Mode** → Toggle **Enable Socket Mode** → ON
2. Popup **Generate an app-level token**:
   - Token Name: `socket-token`
   - Bấm **Add Scope** → chọn `connections:write`
   - Bấm **Generate**
3. Copy token `xapp-1-...` → đây là `SLACK_APP_TOKEN`

### 3.3 Thêm Bot Token Scopes

1. Sidebar → **OAuth & Permissions** → kéo xuống **Bot Token Scopes**
2. Bấm **Add an OAuth Scope**, thêm lần lượt:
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

1. Sidebar → **Event Subscriptions** → Toggle ON
2. **Subscribe to bot events** → **Add Bot User Event**:
   ```
   app_mention
   message.im
   message.channels
   ```
3. Bấm **Save Changes**

### 3.5 Tạo Slash Commands

Sidebar → **Slash Commands** → **Create New Command** (làm 5 lần):

| Command | Short Description |
|---|---|
| `/findings` | List security findings |
| `/explain` | AI explain a finding |
| `/approve` | Approve a finding |
| `/revoke` | Revoke a finding |
| `/secstats` | Security dashboard stats |

> Request URL: để trống hoặc điền tạm — Socket Mode không cần URL.

### 3.6 Lấy Signing Secret

1. Sidebar → **Basic Information** → **App Credentials**
2. Bấm **Show** bên cạnh **Signing Secret**
3. Copy chuỗi hex 32 ký tự → đây là `SLACK_SIGNING_SECRET`

### 3.7 Install App

1. Sidebar → **OAuth & Permissions** → cuộn lên đầu trang
2. Bấm **Install to Workspace** → **Allow**
3. Copy **Bot User OAuth Token** dạng `xoxb-...` → đây là `SLACK_BOT_TOKEN`

---

## Bước 4 — Cấu hình .env

```bash
cd devsec-agent
cp .env.example .env
```

Điền đầy đủ:

```env
# PostgreSQL (Docker Compose tự xử lý, không cần đổi)
DATABASE_URL=postgresql+asyncpg://devsec:devsec@db:5432/devsec
POSTGRES_PASSWORD=devsec

# GitHub (từ Bước 1)
GITHUB_TOKEN=ghp_xxxxxxxxxxxxxxxxxxxx
GITHUB_OWNER=your-github-username
GITHUB_REPO=your-repo-name

# Gemini (từ Bước 2)
GEMINI_API_KEY=AIzaxxxxxxxxxxxxxxxxxxxx
GEMINI_MODEL=gemini-2.5-flash

# Slack (từ Bước 3)
SLACK_BOT_TOKEN=xoxb-xxxx-xxxx-xxxx
SLACK_APP_TOKEN=xapp-1-xxxx-xxxx-xxxx
SLACK_SIGNING_SECRET=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
SLACK_NOTIFY_CHANNEL=#security-alerts   # channel bot sẽ gửi alert

# Webhook auth — tự đặt chuỗi bất kỳ
CI_WEBHOOK_TOKEN=your-random-secret-here
```

Tạo `CI_WEBHOOK_TOKEN` ngẫu nhiên:
```bash
python3 -c "import secrets; print(secrets.token_hex(16))"
```

---

## Bước 5 — Chạy với Docker Compose

```bash
docker compose up --build
```

Lần đầu sẽ:
1. Pull `postgres:17-alpine`
2. Build Python image
3. Chạy Alembic migration (tạo bảng `findings`)
4. Start FastAPI + Slack Socket Mode

Kiểm tra:
```bash
# API healthy
curl http://localhost:8000/health
# → {"status":"ok"}

# Logs
docker compose logs app --tail=20
# → ⚡️ Bolt app is running!
```

---

## Bước 6 — Expose ra ngoài (để GitHub Actions gọi được)

### Dùng VS Code Dev Tunnels (khuyên dùng)

1. VS Code → tab **Ports** (bottom panel)
2. **Add Port** → nhập `8000`
3. Cột **Visibility** → đổi thành **Public**
4. Copy URL dạng `https://xxxx-8000.asse.devtunnels.ms`

### Test tunnel

```bash
curl https://xxxx-8000.asse.devtunnels.ms/health
# → {"status":"ok"}
```

---

## Bước 7 — Thêm Secrets vào repo essay

Vào **github.com/[owner]/[repo] → Settings → Secrets and variables → Actions → New repository secret**:

| Secret | Giá trị |
|---|---|
| `DEVSEC_AGENT_URL` | URL tunnel (vd: `https://xxxx-8000.asse.devtunnels.ms`) |
| `DEVSEC_AGENT_TOKEN` | Giá trị `CI_WEBHOOK_TOKEN` trong `.env` |

---

## Bước 8 — Invite bot vào Slack channel

Trong Slack, vào channel muốn nhận alert (vd: `#security-alerts`):
```
/invite @devsec-agent
```

---

## Bước 9 — Test end-to-end

### Test webhook thủ công

```bash
# Lấy run_id thật từ GitHub Actions
RUN_ID=27149107149

curl -X POST https://xxxx-8000.asse.devtunnels.ms/webhook/pipeline-complete \
  -H "Content-Type: application/json" \
  -H "X-Webhook-Token: your-ci-webhook-token" \
  -d "{\"run_id\": $RUN_ID, \"repository\": \"owner/repo\", \"pipeline_status\": \"passed\"}"
```

Xem log xử lý:
```bash
docker compose logs app -f
```

### Test Slack

```
# Trong channel (cần tag)
@devsec-agent liệt kê findings

# Slash commands
/secstats
/findings high
/explain 1

# Trong thread (không cần tag)
tạo PR fix finding 1
```

---

## Troubleshooting

| Lỗi | Nguyên nhân | Fix |
|---|---|---|
| `403 Forbidden` GitHub API | Token thiếu scope hoặc lifetime quá dài | Tạo lại classic PAT với scope `repo` + `workflow` |
| `not_in_channel` Slack | Bot chưa được invite | `/invite @devsec-agent` trong channel |
| Bot không reply trong thread | Thiếu scope `message.channels` | Add scope → Reinstall app |
| `unhealthy` container | `curl` không có trong image | Dùng Python healthcheck (đã fix trong `docker-compose.yml`) |
| Webhook 401 | Token không khớp | Kiểm tra `CI_WEBHOOK_TOKEN` trong `.env` và GitHub Secret |
| Findings không lưu được | Timezone mismatch | Đảm bảo migration `0002_timestamptz` đã chạy |
