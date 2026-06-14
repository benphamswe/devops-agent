# Spec 3 — RAG over Findings History

## Summary

Retrieval-augmented context for the agent: given a finding, return the most similar
**previously resolved** findings together with how they were handled (status, approval
reason, triage verdict, fix outcome). This grounds triage and explanations in the team's
own history instead of judging each finding from scratch.

## Why

The same rule fires across many files and many CI runs. Once a team decides "CWE-89 in this
DAO layer is a real injection, fix by parameterising" or "this Bandit B105 is a test
fixture, revoke", that decision should inform every similar future finding. RAG makes the
agent consistent over time.

## Retrieval model

Port `FindingRetriever.find_similar(finding, k) -> list[SimilarFindingDTO]`.

Default adapter `LexicalFindingRetriever` (no vector DB — see
[ADR-0003](../adr/0003-retrieval-without-vector-db.md)) scores a candidate against the query
finding with a transparent additive score:

- same `rule_id`: +3
- same `cwe_id`: +2
- same `owasp_category`: +1
- same file directory: +1
- Jaccard token overlap of `message` (stop-tokens stripped): + overlap * 2

Candidates are restricted to findings that carry a **resolution signal** (status in
`approved`/`revoked`, or `ai_triage_verdict` set, or `fix_status` set) and exclude the query
finding itself. Top `k` by score, ties broken by most recent `created_at`.

`score_similarity(query, candidate) -> float` is a pure function (unit-tested without a DB).

## Contracts

- Use case: `FindSimilarFindingsUseCase.execute(finding_id: int, k: int) -> list[SimilarFindingDTO]`
- DTO `SimilarFindingDTO`: `finding_id`, `rule_id`, `severity`, `file_path`, `status`,
  `resolution` (str — how it was handled: approval reason / triage verdict / fix status),
  `score` (float).
- Agent tool: `tool_find_similar_findings(finding_id, k=5) -> list[dict]` on Triage +
  Analysis agents; also called internally by `TriageFindingUseCase`.

## Acceptance criteria

- Returns at most `k` results, never the query finding itself.
- Only findings with a resolution signal are returned (unresolved noise is not "precedent").
- `score_similarity` is deterministic and ranks same-`rule_id` candidates above same-`cwe_id`
  above message-overlap-only.
- The port allows swapping in an embedding/pgvector retriever with no use-case change.

## Future work

Swap `LexicalFindingRetriever` for an embedding retriever (pgvector + provider embeddings).
The use case and tool are unaffected — only the adapter and DB image change.
