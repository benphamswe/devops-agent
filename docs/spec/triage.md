# Spec 1 — Autonomous Triage

## Summary

Given a finding, an agent reads the surrounding source code, recalls how similar findings
were handled before (RAG), and produces a **verdict** on whether the finding is a real
issue or a likely false positive, with a written justification and a recommended action
(approve / revoke / needs human review). The verdict is stored as advisory metadata; it
does **not** change `status`. A human still confirms any approve/revoke.

## Why

Today a security lead opens every finding cold and decides true-vs-false positive by hand.
Scanners are noisy (test fixtures flagged as hardcoded secrets, unreachable code paths
flagged as injectable). An LLM that has the code context and the history can pre-sort the
queue so humans look at the verdicts, not the raw rows.

## Behaviour

1. Load the finding (`FindingRepository.get`).
2. Fetch code context around `file_path:line_number` (`CodeContextGateway`, ± N lines, N
   from `settings.triage_code_context_lines`). Missing file / no path is tolerated — triage
   proceeds with whatever context exists.
3. Retrieve up to `settings.similarity_top_k` resolved similar findings
   (`FindingRetriever`) to ground the judgment in prior decisions.
4. Build a Vietnamese prompt (finding + code + precedents) and call `LLMGateway` for a
   structured verdict.
5. Persist `ai_triage_verdict`, `ai_triage_reason`, `triaged_at`. Status is untouched.
6. Return `TriageResultDTO`.

## Contracts

- Use case: `TriageFindingUseCase.execute(finding_id: int) -> TriageResultDTO`
- DTO `TriageResultDTO`: `finding_id`, `verdict` (`likely_true_positive` |
  `likely_false_positive` | `uncertain`), `confidence` (`high`|`medium`|`low`),
  `reasoning` (str), `recommended_action` (`approve` | `revoke` | `human_review`),
  `similar_count` (int).
- Agent tool: `tool_triage_finding(finding_id) -> dict` on the TriageAgent.

## Acceptance criteria

- Triage never mutates `status`, `approved_by`, or `approval_reason`.
- A finding with no `file_path` still returns a verdict (degraded, `confidence` <= medium).
- Verdict + reason + `triaged_at` are persisted and visible via `get_finding`.
- The prompt includes retrieved precedents when any exist.
- `recommended_action=revoke` is only suggested when `verdict=likely_false_positive`.

## Out of scope

- Auto-applying the verdict. The Audit flow (human-confirmed) remains the only writer of
  `status`. Triage feeds it.
