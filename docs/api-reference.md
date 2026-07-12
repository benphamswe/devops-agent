# API Reference

Base URL: `http://localhost:8000` (local) or tunnel URL when exposed.

Interactive docs: `http://localhost:8000/docs` (Swagger UI)

---

## Health

### GET /health

```json
{"status": "ok"}
```

---

## Webhook

### POST /webhook/pipeline-complete

Receives an event from GitHub Actions after a CI scan completes. Kicks off artifact processing in the background.

**Headers**
```
X-Webhook-Token: <CI_WEBHOOK_TOKEN>
Content-Type: application/json
```

**Body**
```json
{
  "run_id": 27149107149,
  "repository": "owner/repo",
  "pipeline_status": "passed",
  "sha": "abc123",
  "ref": "refs/heads/main",
  "actor": "username"
}
```

**Response** `202 Accepted`
```json
{"accepted": true, "run_id": 27149107149}
```

**Background pipeline after receiving:**
```
GitHub API → artifacts list → download → Normalizer → Enricher → Guardrails L3
  → Dedup → PostgreSQL → Slack notify (critical/high)
```

---

## Findings

### GET /findings/

| Param | Type | Description |
|---|---|---|
| `severity` | string | `critical` / `high` / `medium` / `low` / `info` |
| `status` | string | `pending_review` / `ai_analyzed` / `approved` / `revoked` |
| `limit` | int | Maximum count (default 50) |

**Response** `200 OK`
```json
[
  {
    "id": 81,
    "rule_id": "CVE-2024-33151",
    "tool": "Trivy",
    "severity": "high",
    "message": "Package: socket.io-parser\nInstalled Version: 4.2.5",
    "file_path": "usr/local/lib/node_modules/...",
    "line_number": null,
    "cwe_id": "CWE-1104",
    "cvss_score": 7.5,
    "owasp_category": "A06:2021 - Vulnerable and Outdated Components",
    "status": "pending_review",
    "github_run_id": "27149107149",
    "ai_explanation": null,
    "approved_by": null
  }
]
```

### GET /findings/{id}

`200 OK` — same schema as the list response, `404` if not found.

---

## Slack Slash Commands

### /findings [severity]

```
/findings          → all pending_review
/findings high     → high severity only
/findings critical → critical only
```

### /explain \<id\>

Calls the LLM to analyze a finding and returns a response in Vietnamese: vulnerability explanation, impact, remediation diff.

```
/explain 81
```

### /approve \<id\> \<reason\>

```
/approve 81 Đã kiểm tra xác nhận không ảnh hưởng production
```

### /revoke \<id\> \<reason\>

```
/revoke 81 Phát hiện vẫn còn lỗ hổng trong branch mới
```

### /secstats

Overview: total findings, breakdown by severity and status.

---

## Slack Agent (free-text)

Mention the bot, send a DM, or reply in a thread.

```
@devsec-agent liệt kê findings critical
@devsec-agent tạo PR fix finding 81
@devsec-agent approve finding 5, lý do: đã xác nhận false positive

# In a thread — no tag needed
tạo PR fix đi
giải thích chi tiết hơn
```

### Router Logic (keyword matching)

| Pattern in message | Agent selected |
|---|---|
| `fix` · `patch` · `bump` · `create pr` (and Vietnamese equivalents: `tạo pr`, `vá lỗi`) | `RemediationAgent` |
| `approve` · `revoke` (and Vietnamese equivalents: `duyệt`, `phê duyệt`, `thu hồi`) | `AuditAgent` |
| Everything else | `AnalysisAgent` |

The router uses regex — no API calls consumed.

### Agent Tools

| Tool | Agent | Confirm? | Description |
|---|---|---|---|
| `list_findings(severity, status, limit)` | Analysis | No | Filter findings from DB |
| `get_finding(finding_id)` | All | No | Detail for a single finding |
| `get_stats()` | Analysis | No | Aggregate statistics |
| `approve_finding(id, reason)` | Audit | **Yes** | Approve + audit trail |
| `revoke_finding(id, reason)` | Audit | **Yes** | Revoke approval |
| `create_fix_pr(finding_id)` | Remediation | **Yes** | Create GitHub fix PR |

---

## create_fix_pr — Details

### Dependency CVE (Trivy / Snyk / DepCheck)

```
1. Parse package name + fixed version from finding message (regex)
   Fallback: LLM extraction if regex does not match
2. Locate package.json: be/ → fe/ → root
3. Bump version in dependencies / devDependencies
4. git commit: "fix(deps): bump {pkg} to {version} (#{id} {rule_id})"
5. Create PR
```

### Code Finding (Semgrep / CodeQL)

```
1. Fetch file content from GitHub API
2. LLM generates fixed_content + description
3. git commit: "fix(security): {rule_id} at line {n} (finding #{id})"
4. Create PR
```

### Branch naming

```
fix/devsec-{finding_id}-{rule_id_slug}
# Example: fix/devsec-81-cve-2024-33151
```

---

## GitHub PR Webhook

### POST /webhook/github

Receives `pull_request` events from GitHub when a PR is opened, updated, or reopened. Automatically runs a security review and posts a comment on the PR.

**Headers**
```
X-GitHub-Event: pull_request
X-Hub-Signature-256: sha256=<HMAC-SHA256>
Content-Type: application/json
```

**Triggers on action:** `opened` · `synchronize` · `reopened`

**Response** `202 Accepted` (immediate; review runs in background)
```json
{"accepted": true, "event": "pull_request", "action": "opened"}
```

**Background flow:**
```
get_pr_files(pr_number)
  → query findings WHERE file_path IN (changed_files) AND status IN (pending_review, ai_analyzed)
  → LLM generate review comment (Vietnamese)
  → post_pr_comment(pr_number, comment_body)
```

**GitHub webhook configuration:**
```
repo → Settings → Webhooks → Add webhook
  Payload URL:  https://<server>/webhook/github
  Content type: application/json
  Secret:       <GITHUB_WEBHOOK_SECRET>   ← same value as in .env
  Events:       Pull requests
```

**Environment variables:**
```env
GITHUB_WEBHOOK_SECRET=<40-char hex>   # leave empty to skip verification (dev only)
```

---

## LLM Provider API

Switching providers does not require a full stack restart — only:

```bash
# In .env
LLM_PROVIDER=anthropic   # deepseek | gemini | openai | anthropic

docker compose restart app
```

| Provider | Default model | Base URL |
|---|---|---|
| `deepseek` | `deepseek-chat` | `api.deepseek.com` |
| `gemini` | `gemini-2.5-flash` | `generativelanguage.googleapis.com/v1beta/openai/` |
| `openai` | `gpt-4o` | OpenAI default |
| `anthropic` | `claude-opus-4-8` | Anthropic default |
