# Integration with the Essay Project

Guide for connecting DevSec Agent to the `essay` repo (NestJS + Next.js).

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

The file `.github/workflows/security.yml` in the essay repo has been updated with the following step:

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

This step uses `if: always()` — it runs whether the scan passes or fails. If `DEVSEC_AGENT_URL` is empty, the step is skipped automatically (non-blocking).

---

## Required GitHub Secrets

Go to **github.com/[owner]/essay -> Settings -> Secrets and variables -> Actions**:

| Secret | Value | Required |
|---|---|---|
| `DEVSEC_AGENT_URL` | Public URL of the DevSec Agent | Yes |
| `DEVSEC_AGENT_TOKEN` | Value of `CI_WEBHOOK_TOKEN` in `.env` | Recommended |
| `SNYK_TOKEN` | Snyk API token (already present) | Yes |

---

## Artifacts Parsed

| Artifact name pattern | Tool | Format |
|---|---|---|
| `trivy-fs-results-*` | Trivy filesystem | SARIF |
| `trivy-image-results-*` | Trivy container image | SARIF |
| `semgrep-results-*` | Semgrep SAST | SARIF |
| `codeql-*` | CodeQL | SARIF |
| `dependency-check-*` | OWASP DepCheck | JSON/XML |
| `snyk-*` | Snyk (JSON format) | JSON |

> Snyk HTML reports are skipped (not parseable). To parse Snyk output, the tool must be configured to produce JSON format.

---

## Adding Snyk JSON Output (optional)

In `.github/actions/sca-scan/action.yml`, add a step to upload the JSON artifact:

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

## Full Data Flow

```
1. Developer pushes code to the essay repo
        ↓
2. GitHub Actions triggers security.yml
   - Trivy scan → trivy-fs-results-{sha}.sarif (artifact)
   - Semgrep scan → semgrep-results-{sha}.sarif (artifact)
   - Snyk scan → snyk-report-{sha}.html (artifact)
        ↓
3. Step "Notify DevSec Agent" POST /webhook/pipeline-complete
   {"run_id": 27149107149, "pipeline_status": "passed", ...}
        ↓
4. DevSec Agent receives webhook → asyncio background task
        ↓
5. GitHub API: GET /repos/owner/essay/actions/runs/{id}/artifacts
   → filter: trivy-*, semgrep-*, snyk-*, codeql-*, ...
        ↓
6. Download + unzip each artifact
   → parse SARIF/JSON → normalize → dedup
        ↓
7. INSERT INTO findings (skip duplicates)
        ↓
8. Slack notify: critical/high findings → #security-alerts
   "New HIGH finding — #81
    Rule: CVE-2026-33151 (Trivy)
    Run /explain 81 to view AI analysis."
        ↓
9. Developer uses Slack:
   /explain 81  →  AI analysis + fix guidance
   @devsec-agent create PR fix finding 81  →  GitHub PR created automatically
```

---

## Verifying the Integration

```bash
# 1. Get the most recent run ID from the GitHub API
curl -s -H "Authorization: Bearer $GITHUB_TOKEN" \
  "https://api.github.com/repos/lqtnghiaDev/essay/actions/runs?per_page=1" \
  | python3 -c "import sys,json; r=json.load(sys.stdin)['workflow_runs'][0]; print(r['id'], r['name'])"

# 2. Trigger processing manually
curl -X POST https://<tunnel-url>/webhook/pipeline-complete \
  -H "Content-Type: application/json" \
  -H "X-Webhook-Token: <CI_WEBHOOK_TOKEN>" \
  -d '{"run_id": <RUN_ID>, "repository": "lqtnghiaDev/essay", "pipeline_status": "passed"}'

# 3. Check that findings were written to the DB
curl https://<tunnel-url>/findings/ | python3 -m json.tool | head -50

# 4. Check logs
docker compose logs app -f
```
