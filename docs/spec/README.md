# Spec: Agent Intelligence Upgrade

Spec-driven design for four agent-centric capabilities added to DevSec Agent. These
extend the existing LangGraph multi-agent system (Analysis / Remediation / Audit) with
reasoning that the current pipeline cannot do: judging whether a finding is real,
confirming a fix actually worked, learning from past triage decisions, and collapsing
duplicate noise into root-cause groups.

## Goals

| # | Capability | Problem it solves |
|---|---|---|
| 1 | [Autonomous Triage](triage.md) | Humans manually decide true vs false positive for every finding. |
| 2 | [Fix-PR Verification Loop](verification.md) | A generated fix PR is never confirmed to actually resolve the finding. |
| 3 | [RAG over Findings History](retrieval.md) | Every finding is judged from scratch; past decisions are not reused. |
| 4 | [Cross-Finding Correlation](correlation.md) | Scanners emit many rows for one root cause; reviewers drown in duplicates. |

## Non-goals

- No auto-approve / auto-revoke. Triage **proposes**; a human still confirms write actions
  (per `conventions.md`). Triage output is advisory metadata, never a status change.
- No new scanner. Verification reuses existing GitHub + findings data, not a fresh scan.
- Retrieval is semantic via **pgvector** (see [ADR-0004](../adr/0004-rag-with-pgvector.md)),
  behind a pluggable port, with a lexical retriever kept as the graceful fallback.

## Architecture fit (Clean Architecture)

All four features follow the repo's layering (`.claude/rules/clean-architecture.md`):

```
agent tool (lc_tools.py)        layer 3  thin wrapper, injects user_id
        |
   use case (usecases/)         layer 2  business rule, depends on ports only
        |
   port (usecases/ports.py)     layer 2  interface
        |
   adapter (repositories/,      layer 3  concrete impl: SQLAlchemy / GitHub / LLM
            services/)
        |
   entity (models/entities.py)  layer 1  Finding ORM + new columns
```

DTOs in `src/dto/` cross every boundary; no ORM entity leaks to a tool or LLM prompt.

## New ports (layer 2)

- `FindingRepository` — read/update findings without a use case touching a `Session`.
- `CodeContextGateway` — fetch the source lines around a finding (wraps GitHub).
- `LLMGateway` — structured LLM completion (wraps the provider factory).
- `FindingRetriever` — similarity search over historical findings (RAG retrieval port);
  pgvector primary, lexical fallback.
- `EmbeddingGateway` — text embeddings for RAG (wraps the embedding provider).

## New Finding columns (layer 1)

See [ADR-0002](../adr/0002-finding-schema-extension.md). Migration `0003`.

| Column | Type | Feature |
|---|---|---|
| `ai_triage_verdict` | str(32) | Triage — `likely_true_positive` / `likely_false_positive` / `uncertain` |
| `ai_triage_reason` | text | Triage — model justification |
| `triaged_at` | timestamptz | Triage |
| `fix_pr_url` | str(512) | Verification — PR opened by `create_fix_pr` |
| `fix_pr_branch` | str(256) | Verification — branch to re-check |
| `fix_status` | str(32) | Verification — `pr_open` / `verified_resolved` / `still_present` / `verification_failed` |
| `fix_verified_at` | timestamptz | Verification |
| `correlation_group` | str(64), indexed | Correlation — shared root-cause key |
| `embedding` | vector(N) | RAG — pgvector embedding of the finding text (migration `0004`) |

## Agent surface changes

- New specialist **TriageAgent** (read-only / non-destructive): owns triage + correlation +
  retrieval + code-context tools.
- **RemediationAgent** gains `tool_verify_fix`.
- **AnalysisAgent** gains `tool_find_similar_findings` and `tool_correlate_findings`.
- Router gains triage keywords (`triage`, `classify`, `false positive`, `assess`, and Vietnamese equivalents).

See each feature spec for tool contracts and acceptance criteria.
