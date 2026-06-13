# API Reference

Base URL: `http://localhost:8000` (local) hoặc tunnel URL khi expose.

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

Nhận event từ GitHub Actions sau khi CI scan xong. Kick off artifact processing trong background.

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

**Background pipeline sau khi nhận:**
```
GitHub API → artifacts list → download → Normalizer → Enricher → Guardrails L3
  → Dedup → PostgreSQL → Slack notify (critical/high)
```

---

## Findings

### GET /findings/

| Param | Type | Mô tả |
|---|---|---|
| `severity` | string | `critical` / `high` / `medium` / `low` / `info` |
| `status` | string | `pending_review` / `ai_analyzed` / `approved` / `revoked` |
| `limit` | int | Số lượng tối đa (default 50) |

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

`200 OK` — cùng schema với list, `404` nếu không tìm thấy.

---

## Slack Slash Commands

### /findings [severity]

```
/findings          → tất cả pending_review
/findings high     → chỉ high severity
/findings critical → chỉ critical
```

### /explain \<id\>

Gọi Gemini phân tích finding, trả kết quả tiếng Việt: giải thích lỗ hổng, tác động, remediation diff.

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

Tổng quan: tổng findings, phân loại theo severity và status.

---

## Slack Agent (free-text)

Mention bot, nhắn DM, hoặc reply trong thread.

```
@devsec-agent liệt kê findings critical
@devsec-agent tạo PR fix finding 81
@devsec-agent approve finding 5, lý do: đã xác nhận false positive

# Trong thread — không cần tag
tạo PR fix đi
giải thích chi tiết hơn
```

### Router Logic (keyword matching)

| Pattern trong message | Agent được chọn |
|---|---|
| `tạo pr` · `fix` · `patch` · `bump` · `vá lỗi` | `RemediationAgent` |
| `approve` · `revoke` · `duyệt` · `phê duyệt` · `thu hồi` | `AuditAgent` |
| Mọi thứ khác | `AnalysisAgent` |

Router dùng regex, **không tốn API call**.

### Agent Tools

| Tool | Agent | Confirm? | Mô tả |
|---|---|---|---|
| `list_findings(severity, status, limit)` | Analysis | Không | Lọc findings từ DB |
| `get_finding(finding_id)` | All | Không | Chi tiết 1 finding |
| `get_stats()` | Analysis | Không | Thống kê tổng hợp |
| `approve_finding(id, reason)` | Audit | **Có** | Approve + audit trail |
| `revoke_finding(id, reason)` | Audit | **Có** | Revoke approval |
| `create_fix_pr(finding_id)` | Remediation | **Có** | Tạo GitHub PR fix |

---

## create_fix_pr — Chi tiết

### Dependency CVE (Trivy / Snyk / DepCheck)

```
1. Parse package name + fixed version từ finding message (regex)
   Fallback: Gemini extract nếu regex không match
2. Tìm package.json: be/ → fe/ → root
3. Bump version trong dependencies / devDependencies
4. git commit: "fix(deps): bump {pkg} to {version} (#{id} {rule_id})"
5. Create PR
```

### Code Finding (Semgrep / CodeQL)

```
1. Fetch file content từ GitHub API
2. Gemini generate fixed_content + description
3. git commit: "fix(security): {rule_id} at line {n} (finding #{id})"
4. Create PR
```

### Branch naming

```
fix/devsec-{finding_id}-{rule_id_slug}
# Ví dụ: fix/devsec-81-cve-2024-33151
```

---

## GitHub PR Webhook

### POST /webhook/github

Nhận sự kiện `pull_request` từ GitHub khi PR được mở, cập nhật, hoặc reopen. Tự động chạy security review và post comment lên PR.

**Headers**
```
X-GitHub-Event: pull_request
X-Hub-Signature-256: sha256=<HMAC-SHA256>
Content-Type: application/json
```

**Kích hoạt khi action:** `opened` · `synchronize` · `reopened`

**Response** `202 Accepted` (ngay lập tức, review chạy background)
```json
{"accepted": true, "event": "pull_request", "action": "opened"}
```

**Background flow:**
```
get_pr_files(pr_number)
  → query findings WHERE file_path IN (changed_files) AND status IN (pending_review, ai_analyzed)
  → LLM generate review comment (tiếng Việt)
  → post_pr_comment(pr_number, comment_body)
```

**Cấu hình GitHub webhook:**
```
repo → Settings → Webhooks → Add webhook
  Payload URL:  https://<server>/webhook/github
  Content type: application/json
  Secret:       <GITHUB_WEBHOOK_SECRET>   ← same value as in .env
  Events:       Pull requests
```

**Biến môi trường:**
```env
GITHUB_WEBHOOK_SECRET=<40-char hex>   # để trống = bỏ qua verify (dev only)
```

---

## LLM Provider API

Đổi provider không cần restart toàn bộ stack — chỉ cần:

```bash
# Trong .env
LLM_PROVIDER=anthropic   # deepseek | gemini | openai | anthropic

docker compose restart app
```

| Provider | Model mặc định | Base URL |
|---|---|---|
| `deepseek` | `deepseek-chat` | `api.deepseek.com` |
| `gemini` | `gemini-2.5-flash` | `generativelanguage.googleapis.com/v1beta/openai/` |
| `openai` | `gpt-4o` | OpenAI default |
| `anthropic` | `claude-opus-4-8` | Anthropic default |
