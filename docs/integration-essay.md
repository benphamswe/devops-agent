# Integration với Essay Project

Hướng dẫn kết nối DevSec Agent với repo `essay` (NestJS + Next.js).

---

## Overview

```
essay repo (GitHub)
  └── .github/workflows/security.yml
        ├── Trivy scan       → upload trivy-fs-results-{sha}.sarif
        ├── Semgrep scan     → upload semgrep-results-{sha}.sarif
        ├── Snyk scan        → upload snyk-report-{sha}.html
        └── Notify DevSec Agent → POST /webhook/pipeline-complete
```

---

## Workflow security.yml

File `.github/workflows/security.yml` trong repo essay đã được cập nhật thêm step:

```yaml
- name: Notify DevSec Agent
  if: always()
  shell: bash
  env:
    DEVSEC_AGENT_URL: ${{ secrets.DEVSEC_AGENT_URL }}
    DEVSEC_AGENT_TOKEN: ${{ secrets.DEVSEC_AGENT_TOKEN }}
  run: |
    PIPELINE_STATUS="passed"
    if [ "${{ job.status }}" != "success" ]; then PIPELINE_STATUS="failed"; fi

    AUTH_HEADER=()
    if [ -n "${DEVSEC_AGENT_TOKEN}" ]; then
      AUTH_HEADER=(-H "X-Webhook-Token: ${DEVSEC_AGENT_TOKEN}")
    fi

    STATUS=$(curl -s -w "%{http_code}" \
      --max-time 20 \
      -X POST "${DEVSEC_AGENT_URL%/}/webhook/pipeline-complete" \
      -H "Content-Type: application/json" \
      "${AUTH_HEADER[@]}" \
      -d "{\"run_id\": ${{ github.run_id }}, ...}") || STATUS=0

    [ "${STATUS}" = "202" ] && echo "::notice::Accepted" \
      || echo "::warning::HTTP ${STATUS} (non-blocking)"
```

Step này `if: always()` — chạy dù scan pass hay fail. Nếu `DEVSEC_AGENT_URL` rỗng thì skip tự động (non-blocking).

---

## GitHub Secrets cần thiết

Vào **github.com/[owner]/essay → Settings → Secrets and variables → Actions**:

| Secret | Giá trị | Bắt buộc |
|---|---|---|
| `DEVSEC_AGENT_URL` | URL public của DevSec Agent | ✅ |
| `DEVSEC_AGENT_TOKEN` | Giá trị `CI_WEBHOOK_TOKEN` trong `.env` | Khuyên dùng |
| `SNYK_TOKEN` | Snyk API token (đã có sẵn) | ✅ |

---

## Artifacts được parse

| Artifact name pattern | Tool | Format |
|---|---|---|
| `trivy-fs-results-*` | Trivy filesystem | SARIF |
| `trivy-image-results-*` | Trivy container image | SARIF |
| `semgrep-results-*` | Semgrep SAST | SARIF |
| `codeql-*` | CodeQL | SARIF |
| `dependency-check-*` | OWASP DepCheck | JSON/XML |
| `snyk-*` | Snyk (JSON format) | JSON |

> Snyk HTML report bị skip (không parseable). Nếu muốn parse Snyk, cần output JSON format.

---

## Thêm Snyk JSON output (optional)

Trong `.github/actions/sca-scan/action.yml`, thêm step upload JSON:

```yaml
- name: Upload Snyk JSON artifact
  if: always()
  uses: actions/upload-artifact@v7
  with:
    name: snyk-results-${{ github.sha }}
    path: snyk.json
    retention-days: 7
```

---

## Luồng dữ liệu đầy đủ

```
1. Developer push code lên essay repo
        ↓
2. GitHub Actions trigger security.yml
   - Trivy scan → trivy-fs-results-{sha}.sarif (artifact)
   - Semgrep scan → semgrep-results-{sha}.sarif (artifact)
   - Snyk scan → snyk-report-{sha}.html (artifact)
        ↓
3. Step "Notify DevSec Agent" POST /webhook/pipeline-complete
   {"run_id": 27149107149, "pipeline_status": "passed", ...}
        ↓
4. DevSec Agent nhận webhook → asyncio background task
        ↓
5. GitHub API: GET /repos/owner/essay/actions/runs/{id}/artifacts
   → filter: trivy-*, semgrep-*, snyk-*, codeql-*, ...
        ↓
6. Download + unzip từng artifact
   → parse SARIF/JSON → normalize → dedup
        ↓
7. INSERT INTO findings (skip duplicates)
        ↓
8. Slack notify: critical/high findings → #security-alerts
   "🟠 New HIGH finding — #81
    Rule: CVE-2026-33151 (Trivy)
    Run /explain 81 để xem AI analysis."
        ↓
9. Developer dùng Slack:
   /explain 81  →  AI phân tích + hướng fix
   @devsec-agent tạo PR fix finding 81  →  GitHub PR tự động
```

---

## Verify integration hoạt động

```bash
# 1. Lấy run ID gần nhất từ GitHub API
curl -s -H "Authorization: Bearer $GITHUB_TOKEN" \
  "https://api.github.com/repos/lqtnghiaDev/essay/actions/runs?per_page=1" \
  | python3 -c "import sys,json; r=json.load(sys.stdin)['workflow_runs'][0]; print(r['id'], r['name'])"

# 2. Trigger xử lý thủ công
curl -X POST https://<tunnel-url>/webhook/pipeline-complete \
  -H "Content-Type: application/json" \
  -H "X-Webhook-Token: <CI_WEBHOOK_TOKEN>" \
  -d '{"run_id": <RUN_ID>, "repository": "lqtnghiaDev/essay", "pipeline_status": "passed"}'

# 3. Xem findings đã vào DB
curl https://<tunnel-url>/findings/ | python3 -m json.tool | head -50

# 4. Check logs
docker compose logs app -f
```
