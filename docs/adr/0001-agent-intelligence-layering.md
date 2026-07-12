# ADR-0001 — Layering for the agent-intelligence features

Status: Accepted
Date: 2026-06-14

## Context

Four new capabilities (triage, fix verification, RAG retrieval, correlation) add real
business logic: code reasoning, version comparison, similarity scoring, grouping. The repo's
existing agent tools (`src/agent/tools.py`) open `AsyncSessionLocal` and run ORM queries
inline — grandfathered, but `.claude/rules/clean-architecture.md` requires **new** features
to use the use-case + repository + DTO + port pattern.

## Decision

Implement each capability as a use case in `src/usecases/` that depends only on ports:

- `FindingRepository` (data access), `CodeContextGateway` (GitHub source), `LLMGateway`
  (model calls), `FindingRetriever` (similarity). Interfaces live in `usecases/ports.py`.
- Concrete adapters live in `src/repositories/` (SQLAlchemy) and `src/services/` (GitHub,
  LLM). Agent tools in `src/agent/lc_tools.py` stay thin: inject `user_id`, call the use
  case, return a DTO `model_dump()`.
- All cross-boundary data is a Pydantic DTO in `src/dto/`. No ORM `Finding` reaches a tool
  return value or an LLM prompt.

This mirrors the existing web-research vertical (`usecases/research.py` +
`usecases/ports.py` + `dto/research.py` + `services/web_research.py`), which is the
reference example in the codebase.

## Consequences

- The pure decision logic (similarity scoring, correlation key, version compare, verdict
  parsing) is isolated as plain functions and unit-tested without a DB or network.
- Existing inline-DB tools are left untouched (no wholesale refactor, per the rule).
- One mixed cost: new use cases go through a repository while old code still queries inline,
  so two data-access styles coexist temporarily. Accepted.
