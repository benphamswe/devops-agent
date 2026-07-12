# Live Verification Rule

Unit tests verify logic. Live verification confirms the feature works end-to-end
in the real running app. Both are required before a feature is done.

## Step 1 — Start the app locally

```fish
# Start only the DB (app runs locally, not in Docker)
docker compose up -d db
docker compose stop app migrate   # avoid Socket Mode conflict

# Run the app (DATABASE_URL must point to localhost)
env DATABASE_URL=postgresql+asyncpg://devsec:devsec@localhost:5432/devsec \
  uvicorn app.main:app --reload --reload-dir app --port 8000
```

Watch for this line in logs — if absent, DB or Slack failed:
```
DevSec Agent started — Slack Socket Mode + GitHub Poller active
```

## Step 2 — Trigger via the right entry point

### Features reachable via Slack (primary UI)
Open your Slack workspace and send a message to the bot:

```
# Trigger triage on a specific finding
@devsec triage finding 42

# Ask the agent to research a CVE
@devsec nghiên cứu CVE-2021-44228

# Check a finding's details
@devsec finding 42
```

### Features reachable via HTTP API

`/webhook/pipeline-complete` takes a GitHub Actions `run_id` and fetches scan
artifacts from GitHub — it does NOT accept findings directly. It is for CI only.

To seed a test finding locally, insert directly into the DB, then use the Slack
bot or the GET API to interact with it:

```fish
# Seed a finding via psql
docker compose exec db psql -U devsec -d devsec -c "
INSERT INTO findings (rule_id, tool, severity, message, file_path, line_number, cwe_id, status, created_at)
VALUES ('CVE-2021-44228', 'semgrep', 'critical', 'Log4Shell RCE', 'app/Main.java', 42, 'CWE-502', 'pending_review', now())
RETURNING id;
"

# Confirm the finding exists
curl -s http://localhost:8000/findings/ | python -m json.tool

# Get a specific finding
curl -s http://localhost:8000/findings/<id> | python -m json.tool
```

Then trigger triage from Slack:
```
@devsec triage finding <id>
```

### Features that run in the background (poller, async triage)
Check logs directly:
```fish
# Follow app logs
docker compose logs -f app

# Or if running locally, logs print to stdout
```

## Step 3 — Confirm the feature behaved correctly

For each feature, check the specific signals:

| Feature | What to look for |
|---|---|
| Deep CVE research in triage | Log line `deep_research` or Slack reply includes patch/PoC/CVSS info |
| Finding ingest | `GET /findings` returns the new finding with `owasp_category` and `cvss_score` filled |
| Triage verdict | Finding in DB has `ai_triage_verdict` set (not null); Slack shows reasoning |
| Fix PR creation | GitHub PR opened; Slack confirms with PR URL |
| Pentest scan | `GET /findings?tool=pentest` returns results after scan completes |

Query the DB directly to verify persisted state:
```fish
# Connect to local DB
docker compose exec db psql -U devsec -d devsec

# Check triage fields were written
SELECT id, rule_id, ai_triage_verdict, ai_triage_reason, triaged_at
FROM findings
ORDER BY id DESC LIMIT 5;

# Check deep research enriched the triage (reasoning should reference CVE data)
SELECT ai_triage_reason FROM findings WHERE id = 42;
```

## Step 4 — Check logs for errors

```fish
# Look for exceptions or WARNING/ERROR lines
grep -E "ERROR|WARNING|Traceback|Exception" /tmp/app.log

# Or stream and filter live
uvicorn ... 2>&1 | grep -E "ERROR|deep_research|triage"
```

## What counts as verified

A feature is live-verified when:
- The app starts without errors.
- The trigger (Slack command or HTTP call) completes without 500 / unhandled exception.
- The expected side effect is visible (DB row updated, Slack message sent, PR opened).
- No new ERROR lines appeared in logs that weren't there before.
