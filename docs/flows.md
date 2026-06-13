# Luồng hoạt động chi tiết — DevSec Agent

---

## Mục lục

1. [Luồng 1 — CI/CD Ingest (Webhook)](#luồng-1--cicd-ingest-webhook)
2. [Luồng 2 — GitHub Poller (Fallback)](#luồng-2--github-poller-fallback)
3. [Luồng 3 — Slack Chat Agent](#luồng-3--slack-chat-agent)
4. [Luồng 4 — Auto Fix PR](#luồng-4--auto-fix-pr)
5. [Luồng 5 — Approve / Revoke Finding](#luồng-5--approve--revoke-finding)
6. [Luồng 6 — PR Review Bot](#luồng-6--pr-review-bot)

---

## Luồng 1 — CI/CD Ingest (Webhook)

Triggered khi GitHub Actions hoàn thành CI scan và gọi webhook.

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
  ├─ [Guard] Kiểm tra X-Webhook-Token khớp CI_WEBHOOK_TOKEN
  │   → 401 nếu không khớp
  │
  ├─ Return 202 Accepted ngay (GitHub không chờ)
  │
  └─ asyncio.create_task(process_run(run_id))  ← background
       │
       ▼
src/services/processor.py — process_run(run_id)
  │
  ├─ Bước 1: list_artifacts(run_id)
  │   GitHub API → GET /repos/{owner}/{repo}/actions/runs/{run_id}/artifacts
  │   Filter: chỉ lấy artifact có prefix khớp PARSEABLE_PREFIXES
  │   (trivy-*, semgrep-*, snyk-*, spotbugs-*, depcheck-*)
  │
  ├─ Bước 2: download_artifact_files(artifact)
  │   GitHub API → GET archive_download_url (follow redirect)
  │   Unzip → duyệt từng file .sarif / .json
  │   [Guard] Zip Bomb: bỏ qua file > 50MB
  │
  ├─ Bước 3: parse_file(filename, content)
  │   Normalizer nhận diện format theo tên file / nội dung:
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
  │   Mỗi file isolated: 1 file lỗi không kill cả batch
  │   Output: list[FindingRaw dict]
  │
  ├─ Bước 4: enrich(raw) — src/services/enricher.py
  │   Với mỗi finding:
  │   ├─ CWE name: cwe2.get_cwe(cwe_number).name (best-effort)
  │   ├─ OWASP Top 10 2021: lookup từ bảng 80 CWE → category
  │   │   Ví dụ: CWE-89 → "A03:2021 - Injection"
  │   └─ CVSS score: giữ nếu tool đã có, fallback từ severity:
  │       critical→9.5 · high→7.5 · medium→5.0 · low→2.5
  │
  ├─ Bước 5: scrubber.scrub(message) — src/core/guardrails.py
  │   [Guard L3] Loại bỏ PII trước khi lưu DB:
  │   ├─ detect-secrets scan (API keys, tokens, passwords)
  │   ├─ Regex email: user@domain.com → [REDACTED_EMAIL]
  │   └─ Regex IPv4: 192.168.x.x → [REDACTED_IP]
  │
  ├─ Bước 6: Dedup
  │   hash = SHA-256(rule_id + "|" + file_path + "|" + message[:200])
  │   INSERT INTO findings ... WHERE dedup_hash = hash
  │   → skip nếu IntegrityError (unique constraint) = finding đã tồn tại
  │
  ├─ Bước 7: INSERT findings vào PostgreSQL
  │   Lưu toàn bộ fields: rule_id, tool, severity, message (đã scrub),
  │   file_path, line_number, cwe_id, cvss_score, owasp_category,
  │   github_run_id, dedup_hash, status="pending_review"
  │
  └─ Bước 8: notify_new_finding() — chỉ critical/high
      Slack POST to #security-alerts:
      "🔴 New CRITICAL finding — #81
       Rule: CVE-2024-33151 (Trivy)
       File: usr/local/lib/node_modules/...
       Run /explain 81 để xem AI analysis."
```

---

## Luồng 2 — GitHub Poller (Fallback)

Chạy song song với webhook. Đảm bảo không bỏ sót run nào dù webhook fail.

```
src/main.py startup
  └─ asyncio.create_task(GitHubPoller().start())
       │
       ▼ loop mỗi POLLING_INTERVAL_SECONDS (default 300s)
src/services/poller.py — _poll()
  │
  ├─ Bước 1: Query DB
  │   SELECT MAX(github_run_id) FROM findings
  │   → last_processed_id (0 nếu DB trống)
  │
  ├─ Bước 2: list_workflow_runs(branch="main", per_page=20)
  │   GitHub API → GET /repos/{owner}/{repo}/actions/runs
  │   Filter nếu POLLING_WORKFLOW_NAME được set
  │
  ├─ Bước 3: Filter runs cần xử lý
  │   runs WHERE:
  │     run_id > last_processed_id          ← chỉ runs mới
  │     conclusion IN (success, failure)    ← skip in_progress/cancelled
  │
  └─ Bước 4: process_run(run_id) cho mỗi run mới
      → Cùng pipeline với Webhook (Bước 2→8 ở Luồng 1)
      → Dedup SHA-256 đảm bảo không lưu trùng
        dù webhook đã xử lý run đó trước
```

---

## Luồng 3 — Slack Chat Agent

Developer nhắn tin tự do với bot. Hệ thống định tuyến đến đúng specialist và nhớ context conversation.

```
Developer nhắn trong Slack
  │  "tạo thử pr cho finding 1"
  │  (mention @devsec-agent hoặc reply trong thread hoặc DM)
  ▼
src/slack/events.py
  │
  ├─ Xác định thread_id:
  │   thread_id = "{channel_id}:{thread_ts}"   ← scope memory
  │   DM: thread_id = "{dm_channel}:{ts}"
  │
  ├─ Strip bot mention prefix (<@BOTID>)
  │
  ├─ Thêm reaction ":thinking_face:" (user thấy bot đang xử lý)
  │
  └─ agent.run(message, user_id, thread_id)
       │
       ▼
src/agent/agent.py — DevSecAgent.run()
  │
  ├─ [Guard L4] InjectionGuardrail.check(message)
  │   8 patterns: script injection, "ignore previous instructions",
  │   jailbreak, DAN mode, role override...
  │   → Từ chối nếu match: "⚠️ Yêu cầu bị từ chối: ..."
  │
  ├─ InjectionGuardrail.sanitize(message)
  │   Truncate 2000 ký tự + strip control characters
  │
  └─ graph.ainvoke(
         messages=[HumanMessage(content=message)],
         config=RunnableConfig(configurable={
             "thread_id": thread_id,   ← MemorySaver key
             "user_id": user_id,
         })
     )
       │
       ▼
src/agent/graph.py — LangGraph StateGraph

  [MemorySaver] Load checkpoint theo thread_id
  → Restore state.messages = [toàn bộ lịch sử thread]
  → Append HumanMessage mới vào state.messages

  ┌─────────────────────────────────────────────────┐
  │  router_node                                    │
  │                                                 │
  │  text = state["messages"][-1].content           │
  │                                                 │
  │  Nếu là affirmation ngắn (confirm/ok/được/...): │
  │    → Scan ngược history tìm intent trước đó     │
  │    → Route về agent đang chờ confirm            │
  │                                                 │
  │  Nếu không:                                     │
  │  ├─ match "tạo pr/fix/patch/bump"  → remediation│
  │  ├─ match "approve/revoke/duyệt"   → audit      │
  │  └─ default                        → analysis   │
  │                                                 │
  │  0 API call — thuần regex                       │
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
     │  LLM nhận: system_prompt + messages history │
     │  → Quyết định gọi tool nào                 │
     │                                             │
     │  LLM → ToolCall: tool_get_finding(id=1)     │
     │                                             │
     │  Round 2:                                   │
     │  ToolNode thực thi tool_get_finding(1)      │
     │  → Query PostgreSQL → trả finding dict      │
     │  → Append ToolMessage vào messages          │
     │                                             │
     │  LLM nhận kết quả tool                     │
     │  → Tạo AIMessage: "Tôi sẽ tạo PR fix..."   │
     │  → Hỏi xác nhận user (destructive action)  │
     │                                             │
     │  [END — chờ user confirm]                   │
     └─────────────────────────────────────────────┘

  [MemorySaver] Save checkpoint:
  state.messages bao gồm toàn bộ lượt vừa rồi

  ▼
  Return AIMessage cuối cùng có content

  ▼
src/slack/events.py
  ├─ Remove reaction ":thinking_face:"
  └─ say(reply, thread_ts=thread_ts)   ← reply trong cùng thread

Developer nhắn: "confirm"
  → Cùng luồng, thread_id giống nhau
  → MemorySaver restore history: thấy đang chờ confirm PR
  → Router thấy "confirm" là affirmation → scan history → "tạo pr" → remediation
  → RemediationAgent có context: biết đang confirm finding #1
  → Gọi tool_create_fix_pr(1)
  → Tạo branch + commit + PR trên GitHub
  → Trả URL PR
```

---

## Luồng 4 — Auto Fix PR

Chi tiết bên trong `tool_create_fix_pr(finding_id)`.

```
tool_create_fix_pr(finding_id=1)
  │
  ├─ Query DB: SELECT * FROM findings WHERE id = 1
  │
  ├─ Xác định loại finding:
  │
  │  [Case A] Dependency CVE (tool = Trivy/Snyk/DepCheck)
  │  ─────────────────────────────────────────────────────
  │  ├─ Parse message bằng regex:
  │  │   "Package: brace-expansion\nFixed Version: 2.0.3"
  │  │   → pkg_name="brace-expansion", fixed_ver="2.0.3"
  │  │   Fallback: gọi Gemini extract nếu regex không match
  │  │
  │  ├─ Tìm package.json trong repo:
  │  │   GitHub API → search: be/package.json → fe/package.json → package.json
  │  │   get_file(path, branch="main")
  │  │
  │  ├─ Bump version:
  │  │   json["dependencies"]["brace-expansion"] = "^2.0.3"
  │  │   (hoặc devDependencies)
  │  │
  │  └─ Commit message:
  │      "fix(deps): bump brace-expansion to 2.0.3 (#1 CVE-2024-33151)"
  │
  │  [Case B] Code finding (tool = Semgrep/CodeQL/SpotBugs)
  │  ─────────────────────────────────────────────────────
  │  ├─ get_file(finding.file_path, branch="main")
  │  │   → file content hiện tại
  │  │
  │  ├─ Gemini generate fix:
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
  └─ Agent trả lời Slack:
      "✅ Đã tạo PR: https://github.com/owner/repo/pull/42
       Branch: fix/devsec-1-cve-2024-33151
       Thay đổi: bump brace-expansion 2.0.2 → 2.0.3"
```

---

## Luồng 5 — Approve / Revoke Finding

```
Developer: "@devsec-agent approve finding 5"
  │
  ▼ Router → AuditAgent (keyword: "approve")
  │
  ├─ Round 1: LLM → tool_get_finding(5)
  │   Query DB → trả finding detail
  │
  ├─ Round 2: LLM tóm tắt finding + hỏi xác nhận + yêu cầu lý do
  │   "Finding #5: SQL Injection tại src/api/user.py:134
  │    Bạn có muốn approve không? Vui lòng cung cấp lý do (tối thiểu 20 ký tự)."
  │
  Developer: "đã xác nhận false positive, không ảnh hưởng vì có WAF"
  │
  ├─ Round 3: LLM nhận lý do (> 20 ký tự ✅)
  │   → tool_approve_finding(5, reason="đã xác nhận false positive...")
  │
  ├─ Query DB: UPDATE findings SET
  │     status = "approved",
  │     approved_by = user_id,     ← Slack user ID
  │     approved_at = NOW(),
  │     approval_reason = reason
  │   WHERE id = 5
  │
  └─ Agent trả lời:
      "✅ Finding #5 đã được approve.
       Người duyệt: @user
       Lý do: đã xác nhận false positive..."
```

---

## Luồng 6 — PR Review Bot

Tự động chạy khi developer mở Pull Request. Không cần thao tác thủ công.

```
Developer mở Pull Request trên GitHub
  │  (action: opened / synchronize / reopened)
  ▼
GitHub gửi webhook event
  POST https://<server>/webhook/github
  Header: X-GitHub-Event: pull_request
  Header: X-Hub-Signature-256: sha256=<HMAC>
  Body: { action, pull_request: { number, title, user }, repository }
  │
  ▼
src/api/webhook.py — github_events()
  │
  ├─ [Guard] Verify HMAC-SHA256 (nếu GITHUB_WEBHOOK_SECRET được set):
  │   expected = "sha256=" + hmac(secret, raw_body, sha256).hexdigest()
  │   hmac.compare_digest(expected, X-Hub-Signature-256)
  │   → 401 nếu không khớp (ngăn giả mạo)
  │
  ├─ Return 202 Accepted ngay
  │   (GitHub timeout sau 10s — không được block)
  │
  └─ asyncio.create_task(review_pr(...))  ← background
       │
       ▼
src/services/pr_reviewer.py — review_pr()
  │
  ├─ Bước 1: Lấy danh sách files thay đổi
  │   GitHub API → GET /repos/{owner}/{repo}/pulls/{n}/files
  │   → ["src/api/user.py", "package.json", "be/routes/auth.js", ...]
  │
  ├─ Bước 2: Query findings liên quan
  │   SELECT * FROM findings
  │   WHERE file_path IN (changed_files)
  │     AND status IN ('pending_review', 'ai_analyzed')
  │   ORDER BY severity
  │   → findings có thể ảnh hưởng đến PR này
  │
  ├─ Bước 3: Build prompt cho LLM
  │   Input:
  │   ├─ PR title + author
  │   ├─ Danh sách files thay đổi
  │   └─ Findings tìm được (severity, rule_id, file, message)
  │
  ├─ Bước 4: LLM generate review (DeepSeek/Gemini/...)
  │   System prompt: "Bạn là DevSec Agent — bot review bảo mật tự động..."
  │   → Review comment tiếng Việt:
  │     + Tóm tắt severity
  │     + Giải thích từng finding liên quan
  │     + Gợi ý fix cụ thể
  │     + Khuyến nghị: merge được hay nên fix trước
  │
  ├─ Bước 5: Tạo comment body
  │   ## 🤖 DevSec Agent — Security Review
  │   **Findings liên quan:** 1 high, 2 medium
  │   ---
  │   [nội dung LLM generate]
  │   ---
  │   *Tự động bởi DevSec Agent • /explain <id> để xem chi tiết*
  │
  └─ Bước 6: Post comment lên PR
      GitHub API → POST /repos/{owner}/{repo}/issues/{n}/comments
      Body: { body: comment_text }
      → Comment xuất hiện trên PR trong GitHub UI

Developer thấy comment review bảo mật ngay trên PR
  ← Toàn bộ flow hoàn thành trong < 30 giây
```

---

## Tổng hợp — Điểm kiểm soát bảo mật

| Layer | Vị trí | Kiểm soát |
|---|---|---|
| **L1** | `/webhook/pipeline-complete` | `X-Webhook-Token` header auth |
| **L2** | FastAPI request parsing | Pydantic schema validation — reject malformed payload |
| **L3** | `processor.py` trước khi lưu DB | PII scrub: email + IP + secrets (detect-secrets) |
| **L4** | `agent.py` trước khi vào LangGraph | Injection guard: 8 patterns + 2000 char limit |
| **L5** | `/webhook/github` | HMAC-SHA256 signature verify |
| **L6** | `lc_tools.py` approve/revoke | Yêu cầu lý do ≥ 20 ký tự + ghi audit trail |
| **L7** | `processor.py` unzip | Zip Bomb guard: skip file > 50MB |
| **L8** | DB schema | `dedup_hash UNIQUE` — ngăn duplicate findings |
