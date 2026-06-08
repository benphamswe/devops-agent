# API Reference

Base URL: `http://localhost:8000` (local) hoặc tunnel URL khi expose.

Interactive docs: `http://localhost:8000/docs` (Swagger UI)

---

## Health

### GET /health

Kiểm tra server đang chạy.

**Response**
```json
{"status": "ok"}
```

---

## Webhook

### POST /webhook/pipeline-complete

Nhận event từ GitHub Actions sau khi CI scan xong. Kick off artifact processing trong background.

**Headers**
```
X-Webhook-Token: <CI_WEBHOOK_TOKEN>   (bắt buộc nếu CI_WEBHOOK_TOKEN được set)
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

**Sau khi nhận webhook**, agent sẽ background:
1. Gọi GitHub API lấy danh sách artifacts của `run_id`
2. Download + unzip SARIF/JSON files
3. Parse → dedup → lưu PostgreSQL
4. Notify Slack kênh `SLACK_NOTIFY_CHANNEL` cho mỗi critical/high finding mới

---

## Findings

### GET /findings/

Lấy danh sách findings, có filter.

**Query params**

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
    "rule_id": "CVE-2026-33151",
    "tool": "Trivy",
    "severity": "high",
    "message": "Package: socket.io-parser\nInstalled Version: 4.2.5\n...",
    "file_path": "usr/local/lib/node_modules/...",
    "line_number": null,
    "cwe_id": null,
    "cvss_score": null,
    "status": "pending_review",
    "github_run_id": "27149107149",
    "ai_explanation": null,
    "approved_by": null
  }
]
```

### GET /findings/{id}

Lấy chi tiết một finding.

**Response** `200 OK` — cùng schema với list, `404` nếu không tìm thấy.

---

## Slack Slash Commands

### /findings [severity]

Liệt kê findings đang `pending_review`.

```
/findings          → tất cả pending
/findings high     → chỉ high severity
/findings critical → chỉ critical
```

### /explain \<id\>

Gọi Gemini phân tích finding, trả về giải thích + hướng dẫn fix bằng tiếng Việt.

```
/explain 81
```

Output gồm: giải thích lỗ hổng, tác động, hướng khắc phục, remediation diff (nếu có), confidence level.

### /approve \<id\> \<reason\>

Approve finding. `reason` tối thiểu 20 ký tự.

```
/approve 81 Đã kiểm tra và xác nhận không ảnh hưởng đến production
```

### /revoke \<id\> \<reason\>

Revoke finding đã approved.

```
/revoke 81 Phát hiện vẫn còn lỗ hổng trong branch mới
```

### /secstats

Dashboard tổng quan: tổng findings, phân loại theo severity và status.

---

## Slack Agent (free-text)

Mention bot hoặc nhắn DM để dùng AI agent với tool use.

**Trong channel** — cần tag:
```
@devsec-agent liệt kê các finding critical
@devsec-agent tạo PR fix finding 81
@devsec-agent có bao nhiêu lỗi chưa review?
```

**Trong thread** — không cần tag (bot tự reply theo context):
```
giải thích finding này chi tiết hơn
tạo PR fix đi
approve luôn nhé, lý do: đã xác nhận không ảnh hưởng production environment
```

**DM** — nhắn thẳng, không cần tag.

### Agent Tools

Agent tự quyết định gọi tool nào dựa trên ý định user:

| Ý định | Tool được gọi |
|---|---|
| "có bao nhiêu lỗi" | `get_stats()` |
| "liệt kê findings high" | `list_findings(severity="high")` |
| "giải thích finding 5" | `get_finding(5)` |
| "approve finding 5" | hỏi confirm → `approve_finding(5, reason, user)` |
| "tạo PR fix finding 81" | hỏi confirm → `create_fix_pr(81)` |

---

## create_fix_pr — Chi tiết

### Dependency CVE (Trivy / Snyk / DepCheck)

```
1. Parse package name + fixed version từ finding message (regex)
   Fallback: Gemini extract nếu regex không match
2. Tìm package.json theo thứ tự: be/ → fe/ → root
3. Bump version trong dependencies hoặc devDependencies
4. git commit: "fix(deps): bump {pkg} to {version} (#{id} {rule_id})"
5. Tạo PR với title + body đầy đủ
```

### Code Finding (Semgrep / CodeQL)

```
1. Fetch file content từ GitHub API
2. Gemini generate fixed_content + description
3. git commit: "fix(security): {rule_id} at line {n} (finding #{id})"
4. Tạo PR
```

### Branch naming convention

```
fix/devsec-{finding_id}-{rule_id_slug}
# Ví dụ: fix/devsec-81-cve-2026-33151
```
