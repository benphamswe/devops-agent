# Getting Started — A to Z

Step-by-step guide to setting up DevSec Agent from scratch until findings appear in Slack.

---

## Requirements

| Tool | Version | Where to get it |
|---|---|---|
| Docker Desktop | 4.x+ | docker.com/products/docker-desktop |
| VS Code | — | code.visualstudio.com |
| Git | — | git-scm.com |
| GitHub account | — | github.com |
| Slack account (Workspace admin) | — | slack.com |
| API key for at least 1 LLM provider | — | see Step 2 |

---

## Step 1 — Get a GitHub Token

1. Go to **github.com → Settings → Developer settings → Personal access tokens → Tokens (classic)**
2. Click **Generate new token (classic)**
3. Name: `devsec-agent`, Expiration: **90 days**
4. Check scopes: `repo` · `workflow`
5. Click **Generate token** → Copy immediately (shown only once)

> Use a classic PAT. Fine-grained PATs are often blocked by org policy.

---

## Step 2 — Get an LLM API Key

Choose **one of four providers** (multiple can be configured simultaneously):

### DeepSeek (recommended — low cost, no free-tier rate limit)

1. Go to **platform.deepseek.com → API Keys**
2. Click **Create new API key** → Copy `sk-...`

### Google Gemini

1. Go to **aistudio.google.com/apikey**
2. Click **Create API key** → Copy `AIza...`

### OpenAI

1. Go to **platform.openai.com/api-keys**
2. Click **Create new secret key** → Copy `sk-...`

### Anthropic

1. Go to **console.anthropic.com/settings/keys**
2. Click **Create Key** → Copy `sk-ant-...`

---

## Step 3 — Create a Slack App

### 3.1 Create a new app

1. Go to **api.slack.com/apps** → **Create New App** → **From scratch**
2. App Name: `devsec-agent`, Workspace: select your workspace → **Create App**

### 3.2 Enable Socket Mode

1. Sidebar → **Socket Mode** → Toggle ON
2. Token Name: `socket-token`, Add Scope: `connections:write` → **Generate**
3. Copy token `xapp-1-...` → this is `SLACK_APP_TOKEN`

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

### 3.4 Subscribe to Events

Sidebar → **Event Subscriptions** → Toggle ON → **Subscribe to bot events**:
```
app_mention
message.im
message.channels
```
→ **Save Changes**

### 3.5 Create Slash Commands

Sidebar → **Slash Commands** → **Create New Command** (repeat 5 times):

| Command | Short Description |
|---|---|
| `/findings` | List security findings |
| `/explain` | AI explain a finding |
| `/approve` | Approve a finding |
| `/revoke` | Revoke a finding |
| `/secstats` | Security dashboard stats |

> Request URL: leave empty — Socket Mode does not need a URL.

### 3.6 Get the Signing Secret

Sidebar → **Basic Information** → **App Credentials** → **Show** next to **Signing Secret** → Copy the 32-character hex string → `SLACK_SIGNING_SECRET`

### 3.7 Install App

Sidebar → **OAuth & Permissions** → **Install to Workspace** → **Allow** → Copy **Bot User OAuth Token** `xoxb-...` → `SLACK_BOT_TOKEN`

---

## Step 4 — Configure .env

```bash
cd devsec-agent
cp .env.example .env
```

Fill in all values:

```env
# PostgreSQL (Docker Compose handles this automatically)
DATABASE_URL=postgresql+asyncpg://devsec:devsec@db:5432/devsec
POSTGRES_PASSWORD=devsec

# GitHub (from Step 1)
GITHUB_TOKEN=ghp_xxxxxxxxxxxxxxxxxxxx
GITHUB_OWNER=your-github-username
GITHUB_REPO=your-repo-name

# LLM Provider — choose one: deepseek | gemini | openai | anthropic
LLM_PROVIDER=deepseek

# DeepSeek (from Step 2)
DEEPSEEK_API_KEY=sk-xxxxxxxxxxxxxxxxxxxx
DEEPSEEK_MODEL=deepseek-chat

# Gemini (also used for dependency parsing in tools.py)
GEMINI_API_KEY=AIzaxxxxxxxxxxxxxxxxxxxx
GEMINI_MODEL=gemini-2.5-flash

# OpenAI (leave empty if not used)
OPENAI_API_KEY=
OPENAI_MODEL=gpt-4o

# Anthropic (leave empty if not used)
ANTHROPIC_API_KEY=
ANTHROPIC_MODEL=claude-opus-4-8

# Slack (from Step 3)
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
# Generate a random CI_WEBHOOK_TOKEN
python3 -c "import secrets; print(secrets.token_hex(16))"
```

---

## Step 5 — Run with Docker Compose

```bash
docker compose up --build
```

Docker Compose automatically handles: PostgreSQL healthy → Alembic migration → FastAPI + Slack + GitHub Poller.

```bash
# Verify
curl http://localhost:8000/health
# → {"status":"ok"}

docker compose logs app --tail=20
# → DevSec Agent started — Slack Socket Mode + GitHub Poller active
# → Poller started — interval=300s
```

---

## Step 6 — Expose Publicly (so GitHub Actions can call it)

### VS Code Dev Tunnels (recommended)

1. VS Code → **Ports** tab → **Add Port** → `8000`
2. **Visibility** column → **Public**
3. Copy URL `https://xxxx-8000.asse.devtunnels.ms`

```bash
curl https://xxxx-8000.asse.devtunnels.ms/health
# → {"status":"ok"}
```

---

## Step 7 — Add Secrets to the Target Repo

**github.com/[owner]/[repo] → Settings → Secrets and variables → Actions**:

| Secret | Value |
|---|---|
| `DEVSEC_AGENT_URL` | Tunnel URL or server URL |
| `DEVSEC_AGENT_TOKEN` | Value of `CI_WEBHOOK_TOKEN` from `.env` |

---

## Step 8 — Invite the Bot to a Slack Channel

```
/invite @devsec-agent
```

---

## Step 9 — End-to-End Test

```bash
# Manually trigger processing
curl -X POST https://xxxx-8000.asse.devtunnels.ms/webhook/pipeline-complete \
  -H "Content-Type: application/json" \
  -H "X-Webhook-Token: <CI_WEBHOOK_TOKEN>" \
  -d '{"run_id": <RUN_ID>, "repository": "owner/repo", "pipeline_status": "passed"}'

# View findings
curl https://xxxx-8000.asse.devtunnels.ms/findings/ | python3 -m json.tool
```

```
# In Slack
@devsec-agent how many critical findings are there?
@devsec-agent list findings not yet reviewed
@devsec-agent create a fix PR for finding 1

/secstats
/findings high
/explain 1
```

---

## Switch LLM Provider

Change one line in `.env`:

```env
LLM_PROVIDER=anthropic   # deepseek | gemini | openai | anthropic
```

Then restart:
```bash
docker compose restart app
```

No image rebuild needed, no code changes.

---

## Adding a New LLM Provider

1. Create `src/llm/providers/<name>.py`:
```python
from langchain_openai import ChatOpenAI  # or langchain_xxx
from ...core.config import settings

def get_model(temperature: float = 0):
    return ChatOpenAI(
        model=settings.<name>_model,
        api_key=settings.<name>_api_key,
        base_url="https://api.<name>.com",
        temperature=temperature,
    )
```

2. Register in `src/llm/factory.py`:
```python
_REGISTRY = {
    ...
    "<name>": "src.llm.providers.<name>",
}
```

3. Add to `config.py` and `.env`, then rebuild the image.

---

## Troubleshooting

| Error | Cause | Fix |
|---|---|---|
| `403 Forbidden` GitHub API | Token missing scope | Regenerate classic PAT with `repo` + `workflow` |
| `not_in_channel` Slack | Bot not invited | `/invite @devsec-agent` |
| Bot does not reply in thread | Missing `message.channels` scope | Add scope → Reinstall app |
| Gemini API busy / rate-limit error | Free-tier rate limit | Switch to DeepSeek or wait 1 minute |
| `Unknown LLM_PROVIDER` | Wrong LLM_PROVIDER value | Valid values: `deepseek\|gemini\|openai\|anthropic` |
| Webhook 401 | Token mismatch | Check `CI_WEBHOOK_TOKEN` |
| Findings missing CVSS | `cwe2` could not map the CWE | Normal when the tool does not return a CWE ID |
