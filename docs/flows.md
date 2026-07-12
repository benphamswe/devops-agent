# Detailed Flow Reference — DevSec Agent

---

## Table of Contents

1. [Flow 1 — CI/CD Ingest (Webhook)](#flow-1--cicd-ingest-webhook)
2. [Flow 2 — GitHub Poller (Fallback)](#flow-2--github-poller-fallback)
3. [Flow 3 — Slack Chat Agent](#flow-3--slack-chat-agent)
4. [Flow 4 — Auto Fix PR](#flow-4--auto-fix-pr)
5. [Flow 5 — Approve / Revoke Finding](#flow-5--approve--revoke-finding)
6. [Flow 6 — PR Review Bot](#flow-6--pr-review-bot)

---

## Flow 1 — CI/CD Ingest (Webhook)

Triggered when GitHub Actions finishes a CI scan and calls the webhook.

```
Developer
  │  git push → github.com/owner/repo
  ▼
GitHub Actions (.github/workflows/security.yml)
  │
  ├─ Job: trivy-scan     → trivy-results.sarif
  ├─ Job: semgrep-scan   → semgrep-results.sarif
  ├─ Job: snyk-scan      → snyk-results.json
  └─ Job: notify
       │  POST /webhook/pipeline-complete
       │  Header: X-Webhook-Token: <CI_WEBHOOK_TOKEN>
       │  Body: { run_id, repository, pipeline_status, sha, ref, actor }
       ▼
src/api/webhook.py — pipeline_complete()
  │
  ├─ [Guard] Verify X-Webhook-Token matches CI_WEBHOOK_TOKEN
  │   → 401 if mismatch
  │
  ├─ Return 202 Accepted immediately (GitHub does not wait)
  │
  └─ asyncio.create_task(process_run(run_id))  ← background
       │
       ▼
src/services/processor.py — process_run(run_id)
  │
  ├─ Step 1: list_artifacts(run_id)
  │   GitHub API → GET /repos/{owner}/{repo}/actions/runs/{run_id}/artifacts
  │   Filter: only artifacts whose prefix matches PARSEABLE_PREFIXES
  │   (trivy-*, semgrep-*, snyk-*, spotbugs-*, depcheck-*)
  │
  ├─ Step 2: download_artifact_files(artifact)
  │   GitHub API → GET archive_download_url (follow redirect)
  │   Unzip → iterate each .sarif / .json file
  │   [Guard] Zip Bomb: skip files > 50MB
  │
  ├─ Step 3: parse_file(filename, content)
  │   Normalizer detects format by filename / content:
  │   ┌──────────────────────────────────────────────────────┐
  │   │ SARIF 2.1.x  → parse runs[].results[]               │
  │   │   rule_id, message, locations[0] → file_path + line │
  │   │   level → severity mapping                          │
  │   │                                                      │
  │   │ Trivy JSON   → parse Results[].Vulnerabilities[]     │
  │   │   VulnerabilityID, Severity, PkgName, Description   │
  │   │                                                      │
  │   │ DepCheck JSON → parse dependencies[].vulnerabilities │
  │   │   cve, severity, description                        │
  │   │                                                      │
  │   │ SpotBugs XML → parse BugInstance[]                   │
  │   │   type, priority, SourceLine                        │
  │   └──────────────────────────────────────────────────────┘
  │   Each file is isolated: one file failing does not kill the whole batch
  │   Output: list[FindingRaw dict]
  │
  ├─ Step 4: enrich(raw) — src/services/enricher.py
  │   For each finding:
  │   ├─ CWE name: cwe2.get_cwe(cwe_number).name (best-effort)
  │   ├─ OWASP Top 10 2021: lookup from a table of 80 CWE → category
  │   │   Example: CWE-89 → "A03:2021 - Injection"
  │   └─ CVSS score: keep if the tool already provides it, otherwise fall back from severity:
  │       critical→9.5 · high→7.5 · medium→5.0 · low→2.5
  │
  ├─ Step 5: scrubber.scrub(message) — src/core/guardrails.py
  │   [Guard L3] Remove PII before writing to DB:
  │   ├─ detect-secrets scan (API keys, tokens, passwords)
  │   ├─ Regex email: user@domain.com → [REDACTED_EMAIL]
  │   └─ Regex IPv4: 192.168.x.x → [REDACTED_IP]
  │
  ├─ Step 6: Dedup
  │   hash = SHA-256(rule_id + "|" + file_path + "|" + message[:200])
  │   INSERT INTO findings ... WHERE dedup_hash = hash
  │   → skip if IntegrityError (unique constraint) = finding already exists
  │
  ├─ Step 7: INSERT findings into PostgreSQL
  │   Store all fields: rule_id, tool, severity, message (scrubbed),
  │   file_path, line_number, cwe_id, cvss_score, owasp_category,
  │   github_run_id, dedup_hash, status="pending_review"
  │
  └─ Step 8: notify_new_finding() — critical/high only
      Slack POST to #security-alerts:
      "🔴 New CRITICAL finding — #81
       Rule: CVE-2024-33151 (Trivy)
       File: usr/local/lib/node_modules/...
       Run /explain 81 để xem AI analysis."
```

---

## Flow 2 — GitHub Poller (Fallback)

Runs in parallel with the webhook. Ensures no run is missed even if the webhook fails.

```
src/main.py startup
  └─ asyncio.create_task(GitHubPoller().start())
       │
       ▼ loop every POLLING_INTERVAL_SECONDS (default 300s)
src/services/poller.py — _poll()
  │
  ├─ Step 1: Query DB
  │   SELECT MAX(github_run_id) FROM findings
  │   → last_processed_id (0 if DB is empty)
  │
  ├─ Step 2: list_workflow_runs(branch="main", per_page=20)
  │   GitHub API → GET /repos/{owner}/{repo}/actions/runs
  │   Filter by POLLING_WORKFLOW_NAME if set
  │
  ├─ Step 3: Filter runs that need processing
  │   runs WHERE:
  │     run_id > last_processed_id          ← new runs only
  │     conclusion IN (success, failure)    ← skip in_progress/cancelled
  │
  └─ Step 4: process_run(run_id) for each new run
      → Same pipeline as Webhook (Steps 2→8 in Flow 1)
      → SHA-256 dedup ensures no duplicate storage
        even if the webhook already processed the run first
```

---

## Flow 3 — Slack Chat Agent

A developer sends a free-form message to the bot. The system routes it to the correct specialist and retains conversation context.

```
Developer sends a message in Slack
  │  "tạo thử pr cho finding 1"
  │  (mention @devsec-agent, or reply in a thread, or DM)
  ▼
src/slack/events.py
  │
  ├─ Determine thread_id:
  │   thread_id = "{channel_id}:{thread_ts}"   ← scope memory
  │   DM: thread_id = "{dm_channel}:{ts}"
  │
  ├─ Strip bot mention prefix (<@BOTID>)
  │
  ├─ Add reaction ":thinking_face:" (user sees the bot is working)
  │
  └─ agent.run(message, user_id, thread_id)
       │
       ▼
src/agent/agent.py — DevSecAgent.run()
  │
  ├─ [Guard L4] InjectionGuardrail.check(message)
  │   8 patterns: script injection, "ignore previous instructions",
  │   jailbreak, DAN mode, role override...
  │   → Reject if matched: "⚠️ Yêu cầu bị từ chối: ..."
  │
  ├─ InjectionGuardrail.sanitize(message)
  │   Truncate to 2000 characters + strip control characters
  │
  └─ graph.ainvoke(
         messages=[HumanMessage(content=message)],
         config=RunnableConfig(configurable={
             "thread_id": thread_id,   ← AsyncPostgresSaver key
             "user_id": user_id,
         })
     )
       │
       ▼
src/agent/graph.py — LangGraph StateGraph

  [AsyncPostgresSaver] Load checkpoint by thread_id
  → Restore state.messages = [full thread history]
  → Append new HumanMessage to state.messages

  ┌─────────────────────────────────────────────────┐
  │  router_node                                    │
  │                                                 │
  │  text = state["messages"][-1].content           │
  │                                                 │
  │  If it is a short affirmation (confirm/ok/...): │
  │    → Scan history backward for the prior intent │
  │    → Route back to the agent waiting for confirm│
  │                                                 │
  │  Otherwise:                                     │
  │  ├─ match "tạo pr/fix/patch/bump"  → remediation│
  │  ├─ match "approve/revoke/duyệt"   → audit      │
  │  └─ default                        → analysis   │
  │                                                 │
  │  0 API calls — pure regex                       │
  └──────────────────┬──────────────────────────────┘
                     │
         ┌───────────┼───────────┐
         ▼           ▼           ▼
    analysis    remediation    audit
         │           │           │
         └─────────────────────────
                     │
                     ▼
     create_react_agent subgraph (LangGraph ReAct)
     ┌─────────────────────────────────────────────┐
     │  Round 1:                                   │
     │  LLM receives: system_prompt + message hist │
     │  → Decides which tool to call               │
     │                                             │
     │  LLM → ToolCall: tool_get_finding(id=1)     │
     │                                             │
     │  Round 2:                                   │
     │  ToolNode executes tool_get_finding(1)      │
     │  → Query PostgreSQL → returns finding dict  │
     │  → Append ToolMessage to messages           │
     │                                             │
     │  LLM receives tool result                   │
     │  → Generates AIMessage: "Tôi sẽ tạo PR fix…"│
     │  → Asks user to confirm (destructive action)│
     │                                             │
     │  [END — waiting for user confirmation]      │
     └─────────────────────────────────────────────┘

  [AsyncPostgresSaver] Save checkpoint:
  state.messages includes all turns from this round

  ▼
  Return the last AIMessage that has content

  ▼
src/slack/events.py
  ├─ Remove reaction ":thinking_face:"
  └─ say(reply, thread_ts=thread_ts)   ← reply in the same thread

Developer sends: "confirm"
  → Same flow, same thread_id
  → AsyncPostgresSaver restores history: sees a PR confirmation is pending
  → Router sees "confirm" is an affirmation → scans history → "tạo pr" → remediation
  → RemediationAgent has context: knows it is confirming finding #1
  → Calls tool_create_fix_pr(1)
  → Creates branch + commit + PR on GitHub
  → Returns PR URL
```

---

## Flow 4 — Auto Fix PR

Detail of what happens inside `tool_create_fix_pr(finding_id)`.

```
tool_create_fix_pr(finding_id=1)
  │
  ├─ Query DB: SELECT * FROM findings WHERE id = 1
  │
  ├─ Determine finding type:
  │
  │  [Case A] Dependency CVE (tool = Trivy/Snyk/DepCheck)
  │  ─────────────────────────────────────────────────────
  │  ├─ Parse message with regex:
  │  │   "Package: brace-expansion\nFixed Version: 2.0.3"
  │  │   → pkg_name="brace-expansion", fixed_ver="2.0.3"
  │  │   Fallback: call Gemini to extract if regex does not match
  │  │
  │  ├─ Locate package.json in the repo:
  │  │   GitHub API → search: be/package.json → fe/package.json → package.json
  │  │   get_file(path, branch="main")
  │  │
  │  ├─ Bump version:
  │  │   json["dependencies"]["brace-expansion"] = "^2.0.3"
  │  │   (or devDependencies)
  │  │
  │  └─ Commit message:
  │      "fix(deps): bump brace-expansion to 2.0.3 (#1 CVE-2024-33151)"
  │
  │  [Case B] Code finding (tool = Semgrep/CodeQL/SpotBugs)
  │  ─────────────────────────────────────────────────────
  │  ├─ get_file(finding.file_path, branch="main")
  │  │   → current file content
  │  │
  │  ├─ Gemini generates fix:
  │  │   Input: file content + finding message + rule_id
  │  │   Output: fixed_content + description
  │  │
  │  └─ Commit message:
  │      "fix(security): CVE-2024-89 at line 134 (finding #1)"
  │
  ├─ create_branch("fix/devsec-1-cve-2024-33151", from_sha=main_sha)
  │   GitHub API → POST /git/refs
  │
  ├─ update_file(path, branch, new_content, file_sha, commit_msg)
  │   GitHub API → PUT /contents/{path}
  │
  ├─ create_pull_request(
  │     title="fix(deps): bump brace-expansion to 2.0.3",
  │     body="Fixes finding #1 (CVE-2024-33151)...",
  │     head="fix/devsec-1-cve-2024-33151",
  │     base="main"
  │   )
  │   GitHub API → POST /pulls
  │   → Return PR URL
  │
  └─ Agent replies in Slack:
      "✅ Đã tạo PR: https://github.com/owner/repo/pull/42
       Branch: fix/devsec-1-cve-2024-33151
       Thay đổi: bump brace-expansion 2.0.2 → 2.0.3"
```

---

## Flow 5 — Approve / Revoke Finding

```
Developer: "@devsec-agent approve finding 5"
  │
  ▼ Router → AuditAgent (keyword: "approve")
  │
  ├─ Round 1: LLM → tool_get_finding(5)
  │   Query DB → returns finding detail
  │
  ├─ Round 2: LLM summarizes finding + asks for confirmation + requests reason
  │   "Finding #5: SQL Injection tại src/api/user.py:134
  │    Bạn có muốn approve không? Vui lòng cung cấp lý do (tối thiểu 20 ký tự)."
  │
  Developer: "đã xác nhận false positive, không ảnh hưởng vì có WAF"
  │
  ├─ Round 3: LLM receives reason (> 20 characters ✅)
  │   → tool_approve_finding(5, reason="đã xác nhận false positive...")
  │
  ├─ Query DB: UPDATE findings SET
  │     status = "approved",
  │     approved_by = user_id,     ← Slack user ID
  │     approved_at = NOW(),
  │     approval_reason = reason
  │   WHERE id = 5
  │
  └─ Agent replies:
      "✅ Finding #5 đã được approve.
       Người duyệt: @user
       Lý do: đã xác nhận false positive..."
```

---

## Flow 6 — PR Review Bot

Runs automatically when a developer opens a Pull Request. No manual action required.

```
Developer opens a Pull Request on GitHub
  │  (action: opened / synchronize / reopened)
  ▼
GitHub sends a webhook event
  POST https://<server>/webhook/github
  Header: X-GitHub-Event: pull_request
  Header: X-Hub-Signature-256: sha256=<HMAC>
  Body: { action, pull_request: { number, title, user }, repository }
  │
  ▼
src/api/webhook.py — github_events()
  │
  ├─ [Guard] Verify HMAC-SHA256 (if GITHUB_WEBHOOK_SECRET is set):
  │   expected = "sha256=" + hmac(secret, raw_body, sha256).hexdigest()
  │   hmac.compare_digest(expected, X-Hub-Signature-256)
  │   → 401 if mismatch (prevents spoofing)
  │
  ├─ Return 202 Accepted immediately
  │   (GitHub times out after 10s — must not block)
  │
  └─ asyncio.create_task(review_pr(...))  ← background
       │
       ▼
src/services/pr_reviewer.py — review_pr()
  │
  ├─ Step 1: Fetch list of changed files
  │   GitHub API → GET /repos/{owner}/{repo}/pulls/{n}/files
  │   → ["src/api/user.py", "package.json", "be/routes/auth.js", ...]
  │
  ├─ Step 2: Query related findings
  │   SELECT * FROM findings
  │   WHERE file_path IN (changed_files)
  │     AND status IN ('pending_review', 'ai_analyzed')
  │   ORDER BY severity
  │   → findings that may affect this PR
  │
  ├─ Step 3: Build prompt for LLM
  │   Input:
  │   ├─ PR title + author
  │   ├─ List of changed files
  │   └─ Findings retrieved (severity, rule_id, file, message)
  │
  ├─ Step 4: LLM generates review (DeepSeek/Gemini/...)
  │   System prompt: "Bạn là DevSec Agent — bot review bảo mật tự động..."
  │   → Review comment in Vietnamese:
  │     + Severity summary
  │     + Explanation of each related finding
  │     + Specific fix suggestions
  │     + Recommendation: safe to merge or fix first
  │
  ├─ Step 5: Build comment body
  │   ## 🤖 DevSec Agent — Security Review
  │   **Findings liên quan:** 1 high, 2 medium
  │   ---
  │   [LLM-generated content]
  │   ---
  │   *Tự động bởi DevSec Agent • /explain <id> để xem chi tiết*
  │
  └─ Step 6: Post comment on the PR
      GitHub API → POST /repos/{owner}/{repo}/issues/{n}/comments
      Body: { body: comment_text }
      → Comment appears on the PR in the GitHub UI

Developer sees the security review comment directly on the PR
  ← Entire flow completes in < 30 seconds
```

---

## Summary — Security Control Points

| Layer  | Location                           | Control                                               |
| ------ | ---------------------------------- | ----------------------------------------------------- |
| **L1** | `/webhook/pipeline-complete`       | `X-Webhook-Token` header auth                         |
| **L2** | FastAPI request parsing            | Pydantic schema validation — reject malformed payload |
| **L3** | `processor.py` before writing to DB| PII scrub: email + IP + secrets (detect-secrets)      |
| **L4** | `agent.py` before entering LangGraph | Injection guard: 8 patterns + 2000 char limit       |
| **L5** | `/webhook/github`                  | HMAC-SHA256 signature verify                          |
| **L6** | `lc_tools.py` approve/revoke       | Reason required >= 20 characters + audit trail written|
| **L7** | `processor.py` unzip               | Zip Bomb guard: skip files > 50MB                     |
| **L8** | DB schema                          | `dedup_hash UNIQUE` — prevents duplicate findings     |
