# PR Review Bot — Automated Security Review on GitHub Pull Requests

## Overview

PR Review Bot integrates security directly into the code review lifecycle. When a developer opens a Pull Request, the system **automatically analyzes** the changed files, cross-references them against the security findings database, and **posts a review comment** on the PR within seconds — no manual action required.

This is the practical realization of the **Shift Left Security** principle: bringing security analysis as early as possible in the development lifecycle, at the moment code is reviewed rather than after it is merged.

---

## Workflow

```
Developer opens a Pull Request on GitHub
          │
          │  GitHub sends webhook event (pull_request: opened)
          │  POST https://<server>/webhook/github
          │  Header: X-Hub-Signature-256: sha256=<HMAC>
          ▼
┌─────────────────────────────────────────────────────┐
│               DevSec Agent — Webhook Handler         │
│                                                     │
│  1. Verify HMAC-SHA256 signature                     │
│     hmac(GITHUB_WEBHOOK_SECRET, body) == signature  │
│     → Reject if mismatch (401 Unauthorized)          │
│                                                     │
│  2. Parse payload                                   │
│     pr_number, pr_title, pr_author, owner, repo     │
│                                                     │
│  3. Return 202 Accepted immediately                  │
│     (GitHub never waits for analysis to complete)    │
│                                                     │
│  4. Kick off async review task (asyncio)             │
└──────────────────────┬──────────────────────────────┘
                       │ background task
                       ▼
┌─────────────────────────────────────────────────────┐
│               PR Reviewer Service                    │
│                                                     │
│  Step 1: Fetch list of changed files                 │
│  GET /repos/{owner}/{repo}/pulls/{n}/files          │
│  → ["src/auth/login.js", "api/user.py", ...]        │
│                                                     │
│  Step 2: Query PostgreSQL                           │
│  SELECT findings WHERE file_path IN (changed_files) │
│    AND status IN ('pending_review', 'ai_analyzed')  │
│  → Relevant findings for this PR                    │
│                                                     │
│  Step 3: LLM analysis (DeepSeek/Gemini/...)         │
│  Input: PR title + changed files + findings         │
│  → Security review comment + fix suggestions         │
│                                                     │
│  Step 4: Post comment to GitHub PR                  │
│  POST /repos/{owner}/{repo}/issues/{n}/comments     │
└──────────────────────┬──────────────────────────────┘
                       │
                       ▼
          GitHub PR receives comment from @devsec-agent
```

### Example automatically generated comment

```
## 🤖 DevSec Agent — Security Review

**Related findings:** 1 high, 2 medium

---

### Summary

This PR changes 3 files that have 3 unresolved security findings.

### 🟠 HIGH — #45 `semgrep.sql-injection`
- **File:** `src/api/user.py:134`
- **Issue:** SQL query uses string concatenation with user input
- **Suggestion:** Use a parameterized query or ORM

### 🟡 MEDIUM — #52 `trivy.CVE-2024-28863`
- **File:** `package.json`
- **Issue:** Dependency `tar` version 6.1.0 has a Path Traversal vulnerability
- **Suggestion:** Upgrade to `tar >= 6.2.1`

### Recommendation

**Fix finding #45 before merging** — the SQL Injection vulnerability is directly exploitable.

---
*Automated by DevSec Agent • use `/explain <id>` for details*
```

---

## Integrated Security

### HMAC-SHA256 Signature Verification

GitHub signs every webhook request with HMAC-SHA256 using a secret key known only to the server. The server verifies the signature before processing any content, preventing third parties from forging PR events.

```
GitHub → POST /webhook/github
         Header: X-Hub-Signature-256: sha256=abc123...

Server: hmac(GITHUB_WEBHOOK_SECRET, raw_body, sha256) == "abc123..."
        → Valid → process request
        → Mismatch → 401 Unauthorized
```

### Non-blocking Webhook

The server returns `202 Accepted` immediately; all analysis runs in a background task. GitHub is never timed out (30s limit) even if the LLM takes 10–20 seconds to analyze.

---

## Advantages over conventional systems

### Compared to manual review comments

| | Manual | DevSec Agent PR Bot |
|---|---|---|
| **Time to detection** | When the reviewer remembers to check | Automatically on PR open |
| **Coverage** | Depends on reviewer experience | All findings in the DB |
| **Language** | English (typically) | Vietnamese, easy to read |
| **Consistency** | Varies by reviewer | Same standard on every PR |

### Compared to GitHub Code Scanning (native)

| | GitHub Code Scanning | DevSec Agent PR Bot |
|---|---|---|
| **Data source** | Runs a new scan when the PR is opened | Reuses findings already collected from CI |
| **Time** | 5–15 minutes waiting for a scan | < 30 seconds (query existing DB) |
| **Context** | Shows rule ID + location only | Vietnamese explanation + specific fix suggestion |
| **Integration** | GitHub UI only | Connected to Slack ChatOps |

### Compared to SonarQube PR Decoration

| | SonarQube PR Decoration | DevSec Agent PR Bot |
|---|---|---|
| **Infrastructure** | Requires a dedicated SonarQube server | Built into DevSec Agent |
| **Cost** | Enterprise license for private repos | LLM API cost (~$0.01/review) |
| **Language support** | Java, JS, Python, ... (limited) | Any — analysis is based on normalized findings |
| **Customization** | Requires complex configuration | Change the system prompt to change behavior |

---

## Configuration

### Add a webhook on GitHub

```
repo -> Settings -> Webhooks -> Add webhook
  Payload URL:   https://<server>/webhook/github
  Content type:  application/json
  Secret:        <GITHUB_WEBHOOK_SECRET>  (same value in .env)
  Events:        Pull requests
```

### Environment variables

```env
GITHUB_WEBHOOK_SECRET=<random 40-char hex>
```

```bash
# Generate secret
python3 -c "import secrets; print(secrets.token_hex(20))"
```

---

## Current limitations and future directions

| Limitation | Future direction |
|---|---|
| Only cross-references findings **already in the DB** | Trigger an inline Semgrep scan directly on the PR diff |
| Does not re-comment when a PR is updated | Handle the `synchronize` event; update the existing comment instead of posting a new one |
| Does not block merge | Integrate GitHub Required Status Check — fail if there are unresolved critical findings |
| Memory per-thread | Already implemented: `AsyncPostgresSaver` persists state by `thread_id` — survives restarts. |
