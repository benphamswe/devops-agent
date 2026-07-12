# DevSec Agent — Architectural Components Review

This document reviews every major architectural component present in the codebase,
assesses production-readiness of the technology choices, and explains each agent tool
through the 5W1H (Who, What, When, Where, Why, How) framework.

---

## 1. Component Inventory

### 1.1 Knowledge and Data Store

**Status: present**

| Item          | Detail                                                                                                        |
| ------------- | ------------------------------------------------------------------------------------------------------------- |
| Primary store | PostgreSQL 17 (`pgvector/pgvector:pg17` image)                                                                |
| ORM           | SQLAlchemy 2.0 async (`asyncpg` driver)                                                                       |
| Entity model  | `src/models/entities.py` — `Finding` table                                                                    |
| Vector column | `embedding: Vector(768)` (pgvector extension)                                                                 |
| Dedup         | SHA-256 of `rule_id + file_path + message[:200]` before each insert                                           |
| Key AI fields | `ai_explanation`, `ai_triage_verdict`, `ai_triage_reason`, `ai_confidence`, `correlation_group`, `fix_status` |
| Migrations    | Alembic — `migrations/versions/0004_pgvector_embedding.py` adds the vector column                             |

**Production assessment.**
PostgreSQL with pgvector is the industry standard for combined relational + semantic storage.
The async driver (asyncpg) is suitable for high-concurrency FastAPI workloads.
The dedup hash prevents duplicate findings from repeated CI runs.
Missing for production: connection pooling config (PgBouncer or SQLAlchemy pool settings),
backup/restore runbook, index on `(status, severity)` for dashboard queries.

Reference: <https://github.com/pgvector/pgvector>

---

### 1.2 Prompt Filtering and Safety

**Status: present — 4-layer guardrails**

| Layer                       | Location                                        | Mechanism                                                                                     |
| --------------------------- | ----------------------------------------------- | --------------------------------------------------------------------------------------------- |
| L1 Webhook token            | `src/api/webhook.py`                            | `X-Webhook-Token` header checked against `CI_WEBHOOK_TOKEN` env var                           |
| L2 Schema validation        | FastAPI edge                                    | Pydantic `PipelineCompletePayload` rejects malformed bodies                                   |
| L3 PII and secret scrubbing | `src/core/guardrails.py` — `ScrubbingService`   | Regex strips email and IPv4; `detect-secrets` removes API keys and tokens                     |
| L4 Injection guard          | `src/core/guardrails.py` — `InjectionGuardrail` | 8 regex patterns block jailbreak phrases; input capped at 2 000 chars; control chars stripped |

L3 runs before every DB write and every LLM call inside the ingest pipeline.
L4 runs on every Slack message before it enters the LangGraph graph (`src/slack/events.py`).

GitHub PR webhook separately uses HMAC-SHA256 (`X-Hub-Signature-256`) at `src/api/webhook.py:58`.

**Production assessment.**
The layered model is correct. Two gaps to close before go-live:

- `detect-secrets` is optional — if the package is missing, secret scrubbing silently skips.
  Make the install mandatory or fail fast at startup.
- The injection regex list covers common patterns but not adversarial Unicode homoglyphs.
  A lightweight ML-based classifier (e.g., Rebuff, LLM Guard) would add a second detection pass.

Reference: <https://docs.detect-secrets.io/> | <https://owasp.org/www-project-llm-ai-security-and-governance-checklist/>

---

### 1.3 Memory and State

**Status: present — LangGraph AsyncPostgresSaver**

| Item                 | Detail                                                                                                           |
| -------------------- | ---------------------------------------------------------------------------------------------------------------- |
| State schema         | `src/agent/state.py` — `AgentState` TypedDict (see fields below)                                                 |
| Checkpointer         | `langgraph.checkpoint.postgres.aio.AsyncPostgresSaver` — initialized in `src/agent/graph.py:init_checkpointer()` |
| Thread key           | `{"configurable": {"thread_id": "{channel}:{thread_ts}"}}` — one conversation per Slack thread                   |
| Message accumulation | `add_messages` reducer automatically appends turns without overwriting                                           |
| HITL persistence     | Graph interrupt state survives restarts — `create_fix_pr` confirmation survives process bounces                  |

State survives restarts and is safe for horizontal scaling. HITL resume requires a persistent checkpointer; `AsyncPostgresSaver` fulfills this.

**AgentState fields:**

| Field                    | Type                  | Purpose                                                         |
| ------------------------ | --------------------- | --------------------------------------------------------------- |
| `messages`               | `list` (add_messages) | Full conversation history per thread                            |
| `user_id`                | `str`                 | Slack user ID, injected via `RunnableConfig.configurable`       |
| `next`                   | `str`                 | Routing decision: `analysis`, `remediation`, `audit`, `triage`  |
| `agent_queue`            | `list[str]`           | Multi-intent overflow queue; supervisor fills, drain_queue pops |
| `loaded_memories`        | `list[str]`           | Cross-session episodic facts prepended to specialist context    |
| `reflection_retry_count` | `int`                 | Reflection retry counter; reset to 0 by `router_node` each turn |

Reference: <https://langchain-ai.github.io/langgraph/concepts/persistence/>

---

### 1.4 Tools and Integration

**Status: present — 13 LangChain function tools**

All tools are defined with `@tool` in `src/agent/lc_tools.py`.
Each specialist agent receives a restricted subset:

| Agent            | Tools                                                                                                                 |
| ---------------- | --------------------------------------------------------------------------------------------------------------------- |
| AnalysisAgent    | `list_findings`, `get_finding`, `get_stats`, `find_similar_findings`, `correlate_findings`, `search_web`, `fetch_url` |
| RemediationAgent | `get_finding`, `search_web`, `create_fix_pr`, `verify_fix`                                                            |
| AuditAgent       | `get_finding`, `approve_finding`, `revoke_finding`                                                                    |
| TriageAgent      | `get_finding`, `get_code_context`, `find_similar_findings`, `triage_finding`, `correlate_findings`                    |

Detailed 5W1H breakdown for every tool is in Section 3.

**Production assessment.**
Tool scoping per agent is a strong safety practice — agents cannot call tools outside
their responsibility. The `user_id` audit injection via `RunnableConfig.configurable`
is correct and cannot be spoofed by the LLM.
Gap: `tool_fetch_url` blocks internal addresses but the allowlist is implicit
(only `http/https`). Adding an explicit deny-list of RFC 1918 ranges would harden SSRF protection.

---

### 1.5 Foundation Model

**Status: present — pluggable multi-provider factory**

| Provider  | Model (default)    | Adapter                                                    |
| --------- | ------------------ | ---------------------------------------------------------- |
| DeepSeek  | `deepseek-chat`    | `langchain_openai.ChatOpenAI` (OpenAI-compatible)          |
| Gemini    | `gemini-2.5-flash` | `langchain_openai.ChatOpenAI` (OpenAI-compatible endpoint) |
| OpenAI    | `gpt-4o`           | `langchain_openai.ChatOpenAI`                              |
| Anthropic | `claude-opus-4-8`  | `langchain_anthropic.ChatAnthropic`                        |

Factory entry point: `src/llm/factory.py` — `get_llm()`.
Provider selected at runtime via `LLM_PROVIDER` env var; no code change required to switch.

**Production assessment.**

| Provider                  | Production readiness | Notes                                                      |
| ------------------------- | -------------------- | ---------------------------------------------------------- |
| OpenAI GPT-4o             | High                 | Fastest tool-call support; widest LangChain compatibility  |
| Anthropic Claude Opus 4.8 | High                 | Strongest reasoning; best for security analysis            |
| Gemini 2.5 Flash          | High                 | Best cost-to-quality ratio; native OpenAI-compat endpoint  |
| DeepSeek Chat             | Medium               | Strong quality; data-residency risk (Chinese jurisdiction) |

For a security product the recommended production default is **Anthropic Claude Opus 4.8**
(strongest reasoning, clear data-processing agreement) or **OpenAI GPT-4o** for latency-sensitive paths.
DeepSeek should be avoided if findings contain proprietary source code.

Reference: <https://docs.anthropic.com/en/docs/about-claude/models/all-models>

---

### 1.6 External Integration

**Status: present**

| System                      | File                            | Auth                   | Capability                                                                                    |
| --------------------------- | ------------------------------- | ---------------------- | --------------------------------------------------------------------------------------------- |
| GitHub REST API             | `src/services/github_client.py` | `Bearer GITHUB_TOKEN`  | List runs/artifacts, download ZIPs, read files, create branch/commit/PR, post review comments |
| Slack Bolt                  | `src/slack/`                    | Socket Mode xapp token | Slash commands, DM events, channel notifications                                              |
| CI/CD webhook (inbound)     | `src/api/webhook.py`            | `X-Webhook-Token`      | Receive pipeline completion events from GitHub Actions                                        |
| GitHub PR webhook (inbound) | `src/api/webhook.py`            | HMAC-SHA256            | Trigger PR review bot on pull_request events                                                  |
| GitHub poller               | `src/services/poller.py`        | Same GitHub token      | Fallback poll every 5 min when webhook is not configured                                      |
| Web research                | `src/services/web_research.py`  | None (DuckDuckGo)      | CVE lookup, vendor advisory fetch                                                             |

**Production assessment.**
Socket Mode eliminates the need for a public ingress for Slack, which is appropriate for
on-prem or VPC deployments. The Zip Bomb guard (50 MB limit on artifact downloads) and
HMAC verification are correct production practices. The GitHub token should be a fine-grained
Personal Access Token or GitHub App installation token scoped to the minimum required permissions
(contents: read, pull-requests: write).

---

### 1.7 Knowledge Base (RAG Retrieval)

**Status: present — dual-mode retriever with automatic fallback**

| Mode               | Class                      | When active                                               |
| ------------------ | -------------------------- | --------------------------------------------------------- |
| Primary (semantic) | `PgVectorFindingRetriever` | `RAG_BACKEND=pgvector` and embedding provider key present |
| Fallback (lexical) | `LexicalFindingRetriever`  | embedding unavailable, or `RAG_BACKEND=lexical`           |

Both live in `src/repositories/finding_retriever.py`.

**Embedding pipeline**

```
Ingest → finding_embedding_text() → EmbeddingGateway.embed() → Finding.embedding (Vector(768))
```

`finding_embedding_text()` concatenates `rule`, `tool`, `severity`, `cwe`, `owasp`, `file`,
and `message` into a single string before embedding.

**Pgvector retrieval**

```sql
SELECT findings, embedding <-> :query_vec AS distance
FROM findings
WHERE (status IN ('approved','revoked') OR ai_triage_verdict IS NOT NULL ...)
  AND embedding IS NOT NULL
  AND id != :query_id
ORDER BY distance
LIMIT :k
```

Cosine distance is converted to a score as `max(0, 1 - distance)`.

**Lexical scoring (pure function)**

| Signal                                | Points |
| ------------------------------------- | ------ |
| Same `rule_id`                        | +3.0   |
| Same `cwe_id`                         | +2.0   |
| Same `owasp_category`                 | +1.0   |
| Same top-level directory              | +1.0   |
| Jaccard token overlap (message field) | x 2.0  |

**Production assessment.**
The dual-mode design with automatic fallback is correct for graceful degradation.
Storing embeddings at ingest time (rather than computing on demand during retrieval)
is the right architecture for query latency.
Gap: no background re-embedding job for findings that were ingested before the
embedding column was added (migration 0004). A one-time backfill script is needed.

---

## 2. Technology Production Readiness Summary

| Component          | Technology                       | Readiness | Missing for production                                            |
| ------------------ | -------------------------------- | --------- | ----------------------------------------------------------------- |
| Database           | PostgreSQL 17 + pgvector         | High      | Connection pooling, backup runbook, covering indexes              |
| ORM / async        | SQLAlchemy 2.0 + asyncpg         | High      | Pool size tuning                                                  |
| Agent framework    | LangGraph 1.2+                   | High      | `AsyncPostgresSaver` in use; HITL active for create_fix_pr        |
| LLM provider       | Anthropic Claude / OpenAI GPT-4o | High      | Rate-limit retry, cost budget alerts                              |
| Embedding          | Gemini embedding-001 (768d)      | High      | Backfill job for pre-migration findings                           |
| Guardrails         | detect-secrets + regex           | Medium    | Make detect-secrets a hard dependency; add homoglyph check        |
| Slack integration  | Slack Bolt async + Socket Mode   | High      | Health-check endpoint for Slack reconnect monitoring              |
| GitHub integration | PyGithub / httpx                 | High      | Scope token to minimum permissions; add retry backoff             |
| Secret management  | .env file                        | Low       | Replace with Vault, AWS Secrets Manager, or GCP Secret Manager    |
| Observability      | Python logging                   | Low       | Add OpenTelemetry traces + Prometheus metrics                     |
| Testing            | pytest + pytest-asyncio          | Medium    | Integration tests need a real DB; add contract tests for webhooks |

---

## 3. Agent Tools — 5W1H Reference

Each tool is annotated with:

- **Who** — which agent(s) use it
- **What** — what it returns
- **When** — when the agent calls it
- **Where** — source file and use-case wiring
- **Why** — the business or security reason for the tool's existence
- **How** — the internal mechanism

---

### tool_list_findings

**Who:** AnalysisAgent

**What:** Returns a list of finding dicts (id, rule_id, severity, status, tool, file_path,
message, created_at, cve_id, cwe_id, owasp_category) filtered by optional severity and/or
status. Default limit is 10.

**When:** Called when the user asks to see findings — "list findings", "show critical issues",
"what vulnerabilities do we have", or as a first step before explaining or correlating them.

**Where:**

- Tool definition: `src/agent/lc_tools.py` — `tool_list_findings`
- Implementation: `src/agent/tools.py` — `list_findings()`
- Data access: `src/repositories/finding_repository.py` — `SqlAlchemyFindingRepository.list()`

**Why:** Developers need a filtered view of the security backlog without leaving Slack.
The severity and status filters prevent information overload when the finding count is large.

**How:**

1. LangGraph extracts `severity`, `status`, `limit` from the LLM's tool call.
2. `list_findings()` opens an async DB session and executes a `SELECT` with `WHERE` clauses
   built from non-None filter arguments.
3. Results are serialized to plain dicts and returned to the agent, which formats them
   with severity emoji for the Slack reply.

---

### tool_get_finding

**Who:** AnalysisAgent, RemediationAgent, AuditAgent, TriageAgent

**What:** Returns the full detail of one finding by numeric ID, including all AI-enriched
fields (`ai_explanation`, `ai_triage_verdict`, `ai_confidence`, `ai_remediation_diff`,
CVSS score, fix branch URL, fix PR URL).

**When:** Called when the user references a specific finding by ID — "explain finding 12",
"what is issue 5", or as a prerequisite step before approving, revoking, or creating a fix PR.

**Where:**

- Tool definition: `src/agent/lc_tools.py` — `tool_get_finding`
- Implementation: `src/agent/tools.py` — `get_finding()`
- Data access: `src/repositories/finding_repository.py` — `SqlAlchemyFindingRepository.get()`

**Why:** Every write action (approve, revoke, fix PR) requires the agent to read the full
finding first. Providing it as a separate tool avoids re-fetching data inside write tools
and keeps each tool's responsibility narrow.

**How:**

1. Agent calls `tool_get_finding(finding_id=N)`.
2. Repository executes `SELECT * FROM findings WHERE id = N`.
3. If not found, returns `None`; the agent reports "finding not found" to the user.
4. On success, returns a dict with all columns including computed fields.

---

### tool_get_stats

**Who:** AnalysisAgent

**What:** Returns an aggregate stats dict: `total` count, `by_severity` (critical/high/medium/low/info),
`by_status` (pending_review/ai_analyzed/approved/revoked), `by_tool` (Trivy/Semgrep/Snyk/...).

**When:** Called when the user asks for a dashboard view — "security stats", "how many critical
findings", "secstats", "give me an overview".

**Where:**

- Tool definition: `src/agent/lc_tools.py` — `tool_get_stats`
- Implementation: `src/agent/tools.py` — `get_stats()`
- Data access: `src/repositories/finding_repository.py` — aggregate COUNT queries

**Why:** Security managers need a numeric summary without having to paginate through all
findings. Aggregate counts also help the agent decide whether a situation is urgent.

**How:**

1. Repository runs multiple `SELECT COUNT(*) GROUP BY severity/status/tool` queries in a
   single async session.
2. Results are assembled into a nested dict.
3. Agent formats the dict into a Slack block with emoji indicators per severity level.

---

### tool_approve_finding

**Who:** AuditAgent only

**What:** Sets `status = 'approved'`, records `approved_by` (Slack user ID) and
`approval_reason`, and writes an audit trail entry. Returns `{ok, finding_id, status}`.

**When:** Called only after the AuditAgent has asked the user "Confirm?" and the user has
replied affirmatively. The agent must not call this tool speculatively.

**Where:**

- Tool definition: `src/agent/lc_tools.py` — `tool_approve_finding`
- Implementation: `src/agent/tools.py` — `approve_finding()`
- Data access: `src/repositories/finding_repository.py` — `update()`

**Why:** Approving a finding (marking it as accepted risk or a false positive) is an
irreversible audit event. It must be tied to a human identity and a written reason so
the decision can be reviewed in a compliance audit.

**How:**

1. `user_id` is injected from `RunnableConfig.configurable` — the LLM cannot supply or
   alter this value, preventing impersonation.
2. The repository updates the `Finding` row inside a transaction.
3. An `AuditLog` entry is written in the same transaction (atomic).
4. The Slack handler receives `ok=True` and confirms the action to the user.

---

### tool_revoke_finding

**Who:** AuditAgent only

**What:** Sets `status = 'revoked'` on a previously approved finding. Records the revoker
identity and reason in `approval_reason` (prefixed `[revoked by <user>]`) without
overwriting the original `approved_by`/`approved_at` fields. Returns `{ok, finding_id, status}`.

**When:** Called when a developer or security engineer determines that a previously approved
finding was approved in error and must be re-opened for review.

**Where:**

- Tool definition: `src/agent/lc_tools.py` — `tool_revoke_finding`
- Implementation: `src/agent/tools.py` — `revoke_finding()`
- Data access: `src/repositories/finding_repository.py` — `update()`

**Why:** Audit trails must be bidirectional. If an approval was made incorrectly (e.g.,
a finding was misclassified as a false positive but later confirmed exploitable), the
revocation creates an auditable correction record without deleting history.

**How:** Same mechanism as `approve_finding`. The `user_id` comes from the Slack
`RunnableConfig`, not from the LLM argument list, ensuring the identity cannot be
manipulated through prompt injection. The original `approved_by`/`approved_at` fields
are preserved (they record when the finding was first approved); only `status` and
`approval_reason` are updated on revocation.

---

### tool_create_fix_pr

**Who:** RemediationAgent only

**What:** Creates a GitHub branch, commits a fix (dependency version bump for CVEs,
or AI-generated patch for code findings), and opens a Pull Request. Returns
`{ok, pr_url, branch, fix_type, error}`.

**When:** Called only after the RemediationAgent has summarized the finding and the
user has explicitly confirmed. The system prompt says "MUST ask for user confirmation
before calling this tool."

**Where:**

- Tool definition: `src/agent/lc_tools.py` — `tool_create_fix_pr`
- Implementation: `src/agent/tools.py` — `create_fix_pr()`
- GitHub client: `src/services/github_client.py`

**Why:** Automated code changes carry risk. Requiring explicit confirmation before
any commit ensures a human is in the loop before production-branch history is altered.
The tool creates a PR (not a direct merge) so the change goes through normal code review.

**How:**

1. Fetches the full finding from the DB.
2. For dependency CVEs: reads `package.json`, updates the vulnerable version to the
   patched version (identified by web search or CVSS metadata), commits the change.
3. For code findings: uses the LLM gateway to generate a remediation diff
   (`ai_remediation_diff`), applies the patch to the affected file, commits.
4. Opens a PR with a title and body referencing the finding ID and CVE/CWE.
5. Records `fix_branch`, `fix_pr_url`, `fix_status = 'open'`, `fix_requested_by` in the DB.

---

### tool_search_web

**Who:** AnalysisAgent, RemediationAgent

**What:** Searches the web (DuckDuckGo) for security knowledge not in the local DB.
Returns a list of `{title, url, snippet}` with up to `max_results` entries (default 5).

**When:** Called when the agent needs context that the local DB does not have — CVE
details for an unfamiliar rule, patched version information for a dependency, exploit
availability, or remediation guidance for a code-level finding. Each agent system prompt
limits web calls to one search and one URL fetch per user turn to prevent runaway loops.

**Where:**

- Tool definition: `src/agent/lc_tools.py` — `tool_search_web`
- Use case: `src/usecases/research.py` — `SearchWebUseCase`
- Gateway: `src/services/web_research.py` — `LangChainWebResearchGateway`

**Why:** The local DB only stores findings from the project's own CI pipeline.
Vulnerability databases (NVD, GitHub Advisory), vendor patch notes, and exploit PoCs
are external and change over time. Web access keeps agent answers current without
requiring a static CVE database to be bundled and updated.

**How:**

1. `LangChainWebResearchGateway` wraps LangChain's `DuckDuckGoSearchRun` tool.
2. The query string is passed directly to the DuckDuckGo search API.
3. Raw results are parsed into `WebSearchResultDTO` objects (title, url, snippet).
4. The agent cites the source URL in its Slack reply.

---

### tool_fetch_url

**Who:** AnalysisAgent, RemediationAgent

**What:** Fetches the text content of a single public URL (NVD page, GitHub Security
Advisory, vendor bulletin). Returns the page text as a string.

**When:** Called immediately after `tool_search_web` when a specific result URL contains
the detail needed (e.g., full CVE description, exact patched version number).
Each agent is limited to one fetch per turn by its system prompt.

**Where:**

- Tool definition: `src/agent/lc_tools.py` — `tool_fetch_url`
- Use case: `src/usecases/research.py` — `FetchUrlUseCase`
- Gateway: `src/services/web_research.py`

**Why:** Search snippets are often too short to extract precise information (exact
version numbers, CVSS vector strings). Fetching the full page gives the agent the
data needed to produce an accurate remediation recommendation.

**How:**

1. `FetchUrlUseCase.execute()` validates the URL scheme is `http` or `https`
   (rejects `file://`, `ftp://`, internal addresses).
2. `LangChainWebResearchGateway` uses `httpx` (async) to fetch the page with a
   short timeout.
3. HTML is stripped to plain text; the result is returned as a string.
4. A `ValueError` (SSRF-blocked URL) is caught and returned as a user-readable error.

---

### tool_get_code_context

**Who:** TriageAgent only

**What:** Returns the source code surrounding a finding's `file_path:line_number`
from the GitHub repository. Struct: `{file_path, start_line, end_line, snippet, available}`.
`available=False` when the GitHub API cannot retrieve the file.

**When:** Called by the TriageAgent immediately after `tool_get_finding`, before
making a triage verdict. Reading the actual code allows the agent to judge
whether the flagged construct is reachable, actually dangerous, or a false positive.

**Where:**

- Tool definition: `src/agent/lc_tools.py` — `tool_get_code_context`
- Gateway: `src/services/code_context.py` — `GitHubCodeContextGateway`
- Config: `triage_code_context_lines` (default ±40 lines around the flagged line)

**Why:** Static analysis tools produce false positives — a SQL query flagged as
injection-prone may be parameterized in the surrounding code. Without reading context,
the triage verdict would rely only on the finding message, producing unreliable results.

**How:**

1. `GitHubCodeContextGateway.get_context(file_path, line_number)` calls the GitHub
   Contents API to read the file on the default branch.
2. The response is decoded from base64, split into lines.
3. Lines from `max(0, line - context_lines)` to `line + context_lines` are extracted.
4. Returned as `CodeContextDTO` (serialized to dict for the tool return).

---

### tool_find_similar_findings

**Who:** AnalysisAgent, TriageAgent

**What:** Returns up to `k` previously resolved findings (approved, revoked, triaged,
or fix-tracked) that are semantically or structurally similar to the query finding.
Each result includes `{finding_id, rule_id, severity, file_path, status, resolution, score}`.

**When:**

- TriageAgent: called before producing a triage verdict to provide historical precedent
  ("this same rule was approved as FP in auth/ last month").
- AnalysisAgent: called when the user asks "are there similar findings?" or to support
  a consistency review.

**Where:**

- Tool definition: `src/agent/lc_tools.py` — `tool_find_similar_findings`
- Use case: `src/usecases/retrieval.py` — `FindSimilarFindingsUseCase`
- Retrievers: `src/repositories/finding_retriever.py` — `PgVectorFindingRetriever` / `LexicalFindingRetriever`

**Why:** Security triage decisions should be consistent. If the same CVE was approved
as accepted risk three months ago, the agent should surface that precedent rather than
re-litigating the same decision. This also reduces alert fatigue by giving context that
shortens analyst review time.

**How:**

1. Use case calls `FindingRetriever.find_similar(finding, k)`.
2. If `RAG_BACKEND=pgvector`: embeds the query finding's canonical text, runs cosine
   distance query in pgvector, returns top-k by ascending distance.
3. If lexical or fallback: scores all resolved findings using the pure scoring function
   (rule_id, cwe_id, owasp_category, directory, Jaccard message overlap), returns top-k.
4. `_resolution_summary()` converts each precedent's outcome into a one-line string
   for the agent to include in its reasoning.

---

### tool_triage_finding

**Who:** TriageAgent only

**What:** Returns an advisory triage result:
`{finding_id, verdict (true_positive/false_positive/needs_review), confidence (0-1),
reason, recommended_action}`.
Does NOT change the finding's status in the DB — the verdict is advisory only.

**When:** Called after `tool_get_finding`, `tool_get_code_context`, and
`tool_find_similar_findings` have provided context. It is the synthesis step that
combines all retrieved context into a verdict.

**Where:**

- Tool definition: `src/agent/lc_tools.py` — `tool_triage_finding`
- Use case: `src/usecases/triage.py` — `TriageFindingUseCase`
- LLM call: `src/services/llm_gateway.py` — `LangChainLLMGateway.generate_json()`

**Why:** Manual triage of hundreds of findings per sprint is unsustainable.
The triage tool reduces analyst workload by pre-classifying findings with reasoning,
so the human reviewer can focus on confirming or overriding the verdict rather than
starting from scratch.

**How:**

1. `TriageFindingUseCase.execute()` assembles a structured prompt containing:
   - The finding's rule, severity, CWE, OWASP category, and message.
   - The code snippet from `tool_get_code_context`.
   - The top-k similar resolved findings and their resolutions.
2. The prompt is sent to the configured LLM via `LLMGateway.generate_json()`.
3. The LLM returns a JSON object; the use case validates it against `TriageResultDTO`.
4. The result is stored in the `Finding` row (`ai_triage_verdict`, `ai_triage_reason`,
   `ai_confidence`) for future retrieval by RAG.
5. The tool returns the DTO serialized to dict.

---

### tool_verify_fix

**Who:** RemediationAgent only

**What:** Checks whether the fix PR for a finding actually addresses the vulnerability.
Returns `{fix_status (verified/failed/pending), detail, pr_url, method}`.
Does not run a new scan — uses only GitHub API data.

**When:** Called after `tool_create_fix_pr` has been used in a prior turn, when the
user asks "did the fix work?" or when the PR has been merged and the developer wants
verification before closing the finding.

**Where:**

- Tool definition: `src/agent/lc_tools.py` — `tool_verify_fix`
- Use case: `src/usecases/verification.py` — `VerifyFixUseCase`
- GitHub client: `src/services/github_client.py`

**Why:** Creating a PR is not the same as fixing the vulnerability. The fix PR might
bump to an insufficient version, the patch might not modify the flagged file, or the
PR might be closed without merging. Verification closes the feedback loop.

**How:**

1. Reads the finding's `fix_pr_url` and `fix_branch` from the DB.
2. For dependency fixes: fetches `package.json` on the fix branch, checks that the
   patched version meets the minimum required version.
3. For code fixes: reads the file on the fix branch, checks that the line range
   containing the original vulnerability has changed.
4. Updates `fix_status` in the DB to `verified` or `failed`.
5. Returns a human-readable `detail` string explaining what was checked and the outcome.

---

### tool_correlate_findings

**Who:** AnalysisAgent, TriageAgent

**What:** Groups related findings that share a root cause into logical issues.
Returns a list of `{group_id, root_cause, finding_ids, count, max_severity}`.

**When:** Called when the user asks to de-duplicate or prioritize the finding backlog —
"group these findings", "correlate issues", or as part of sprint planning to understand
how many distinct problems need attention versus how many findings are repetitions.

**Where:**

- Tool definition: `src/agent/lc_tools.py` — `tool_correlate_findings`
- Use case: `src/usecases/correlation.py` — `CorrelateFindingsUseCase`
- LLM call: `src/services/llm_gateway.py`

**Why:** A single root cause (e.g., an outdated library) can generate dozens of
individual findings across multiple files and rules. Without correlation, the team
might fix them one by one (expensive) or miscount the actual risk surface (one library
upgrade fixes 30 findings, not 30 separate problems). Correlation maps noise to signal.

**How:**

1. `CorrelateFindingsUseCase` loads up to `correlation_max_findings` (default 200)
   findings filtered by the requested severity.
2. Findings are grouped by `(cwe_id, top_directory)` as a deterministic first pass.
3. An LLM prompt then refines the groups, identifying shared root causes that the
   structural grouping might miss (e.g., two different CWEs caused by the same
   misconfigured dependency).
4. Each group is assigned a stable `group_id` and stored in `Finding.correlation_group`.
5. The agent presents the groups ranked by `max_severity` to the user.

---

## 4. Recommended Production Upgrade Path

The following changes are needed to move from a working prototype to a production-grade system,
ordered by priority:

1. **Secret management** — move all credentials out of `.env` into Vault or a cloud secrets
   manager. Rotate tokens on a schedule. This is the highest-risk gap.

2. **Persistent checkpointer** — DONE. `AsyncPostgresSaver` is in use; state survives
   restarts and HITL resume works across process bounces.

3. **Observability** — add OpenTelemetry traces (LangChain and FastAPI both have OTEL
   instrumentation). Export to Grafana/Tempo or Datadog. Alert on LLM error rate
   and p99 latency per tool.

4. **detect-secrets hard dependency** — make the install mandatory; fail startup with a
   clear error if the package is absent rather than silently skipping secret scrubbing.

5. **Embedding backfill job** — write a one-shot Alembic data migration or a CLI script
   that iterates findings with `embedding IS NULL`, computes embeddings in batches,
   and stores them. Without this, older findings are invisible to pgvector retrieval.

6. **Rate-limit handling** — wrap LLM and GitHub API calls with exponential backoff.
   LangChain's `with_retry()` wrapper is the simplest path.

7. **Fine-grained GitHub token** — scope the token to `contents: read`,
   `pull-requests: write`, `actions: read` on the target repo only.

8. **Integration test suite** — add pytest fixtures that spin up a real PostgreSQL
   instance (via `pytest-docker` or Testcontainers) so repository and retriever
   tests run against actual SQL, not mocks.

9. **SSRF deny-list hardening** — add an explicit deny-list of RFC 1918 ranges and
   `169.254.169.254` (cloud metadata endpoint) in `FetchUrlUseCase` before the httpx call.

10. **LLM cost budget** — set `max_tokens` limits on every LLM call and add a monthly
    spend alert in the provider dashboard to prevent runaway costs from prompt-loop bugs.
