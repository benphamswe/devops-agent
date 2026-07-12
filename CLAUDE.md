# DevSec Agent

AI-assisted DevSecOps: ingests security findings from CI/CD (Trivy, Semgrep, Snyk,
DepCheck, SpotBugs), enriches + stores them, and lets developers triage via a Slack
LangGraph multi-agent. FastAPI + PostgreSQL + Socket Mode Slack + pluggable LLM providers.
No separate frontend. Full design: `docs/architecture.md`.
Visual architecture overview (HTML, dark/light theme): `docs/arch-overview.html`.

## Rules

@.claude/rules/ai-agent-architecture.md
@.claude/rules/conventions.md
@.claude/rules/imports.md
@.claude/rules/local-dev.md
@.claude/rules/testing.md
@.claude/rules/live-verify.md
