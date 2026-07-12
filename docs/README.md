# Documentation — DevSec Agent

AI-powered DevSecOps agent: ingests SAST findings from CI/CD, analyzes them with a LangGraph multi-agent, interacts via Slack, and automatically creates fix PRs.

---

## Index

| Doc | Contents |
|---|---|
| [architecture.md](./architecture.md) | System diagram, component breakdown, data model SQL, tech stack, security design |
| [flows.md](./flows.md) | Detailed flow for each feature: Ingest, Poller, Chat Agent, Fix PR, Approve/Revoke, PR Review Bot |
| [getting-started.md](./getting-started.md) | A to Z: GitHub token, LLM API keys, Slack app setup, Docker, tunnel, testing |
| [api-reference.md](./api-reference.md) | REST endpoints, slash commands, agent tools, create_fix_pr flow in detail |
| [pr-review-bot.md](./pr-review-bot.md) | PR Review Bot: flow, HMAC auth, comparison with other systems |
| [integration-essay.md](./integration-essay.md) | Integration with the essay repo: workflow, secrets, artifacts, data flow |
| [spec/](./spec/README.md) | Spec-driven design for 4 agent capabilities: auto triage, verify fix PR, RAG, correlation |
| [adr/](./adr/0001-agent-intelligence-layering.md) | Architecture Decision Records: layering, schema extension, RAG without a vector DB |

---

## Quick Start

```bash
cp .env.example .env    # fill in LLM_PROVIDER + keys
docker compose up --build
curl http://localhost:8000/health
# → {"status":"ok"}
```

See [getting-started.md](./getting-started.md) for instructions on obtaining each token.

---

## Capabilities

| Feature | Description |
|---|---|
| **Auto ingest** | Webhook from GitHub Actions → pull SARIF artifacts → parse → enrich (CWE/CVSS/OWASP) → dedup SHA-256 → PostgreSQL |
| **GitHub Poller** | Fallback poll every 5 minutes, delta from `MAX(github_run_id)` |
| **4-layer guardrails** | Webhook auth → Pydantic → PII scrub (detect-secrets) → injection guard (8 patterns) |
| **Multi-agent chat** | Free-text Slack → keyword router → AnalysisAgent / RemediationAgent / AuditAgent / TriageAgent |
| **Auto triage** | Reads source code + history (RAG) → verdict true/false positive + reason (suggests only, does not change status) |
| **Verify fix PR** | After creating a fix PR → verifies dependency bump / changed code region → `fix_status` |
| **RAG findings history** | Retrieves similar previously resolved findings so the agent stays consistent over time |
| **Correlation** | Groups findings sharing the same root cause into one cluster to reduce duplicate noise |
| **Conversation memory** | LangGraph checkpointing — each Slack thread has its own memory, agent retains context across messages |
| **Pluggable LLM** | DeepSeek · Gemini · OpenAI · Anthropic — switching providers = 1 line in `.env` |
| **Auto fix PR** | "create a fix PR for finding \<id\>" → bump version / patch code → GitHub PR automatically |
| **PR Review Bot** | Open PR → GitHub webhook → query findings → LLM review → auto comment on PR (< 30 seconds) |
| **Slack-native** | Socket Mode — no public URL required, no frontend |
| **Audit trail** | approve/revoke records: who, when, reason (min 20 chars) |

---

## Architecture Summary

```
GitHub Actions (Trivy + Semgrep + Snyk)          Developer opens Pull Request
        │ POST /webhook/pipeline-complete                  │
        │ (+poller fallback every 5 minutes)               │ POST /webhook/github
        ▼                                                  ▼
FastAPI Gateway → asyncio background          PR Reviewer Service
        ↓                                       ↓ query findings for changed files
Normalizer → Enricher → Guardrails L3          ↓ LLM generate review comment
        ↓ dedup → PostgreSQL                   ↓ POST comment to GitHub PR
Slack notify (#security-alerts)
        ↓
Developer chat in Slack
        ↓
Guardrails L4 → Keyword Router (0 API calls)
        ↓
LangGraph ReAct subgraph + AsyncPostgresSaver (conversation memory per thread)
  AnalysisAgent / RemediationAgent / AuditAgent
        ↓
LLM Factory (DeepSeek / Gemini / OpenAI / Anthropic)
        ↓
create_fix_pr → GitHub Pull Request
```

See [architecture.md](./architecture.md) for details on each component.

---

## Adding a New LLM Provider

1. Create `src/llm/providers/<name>.py` with `def get_model(temperature) -> BaseChatModel`
2. Register it with one line in `src/llm/factory.py`
3. Add config to `src/core/config.py` and `.env`
4. Set `LLM_PROVIDER=<name>` + `docker compose restart app`

See [getting-started.md](./getting-started.md#adding-a-new-llm-provider) for example code.
