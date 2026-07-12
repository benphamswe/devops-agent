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

Port `FindingRetriever.find_similar(finding, k) -> list[SimilarFindingDTO]`. Two adapters:

### Primary: `PgVectorFindingRetriever` (semantic, see [ADR-0004](../adr/0004-rag-with-pgvector.md))

- Findings are embedded on ingest into a pgvector `embedding` column (provider via
  `EmbeddingGateway`; default Gemini `text-embedding-004`, dim 768).
- The query finding is embedded (stored vector if present, else on the fly), then resolved
  candidates are ranked in SQL by cosine distance (`embedding <=> :q`), similarity =
  `1 - distance`.
- `finding_embedding_text(finding)` is the pure, testable text representation that is
  embedded (rule + tool + severity + CWE + OWASP + file + message).

### Fallback: `LexicalFindingRetriever` (no vector DB)

Used when `rag_backend != pgvector`, no embedding provider key is set, or a query cannot be
embedded. Transparent additive score: same `rule_id` +3, same `cwe_id` +2, same
`owasp_category` +1, same file directory +1, Jaccard token overlap of `message` * 2.
`score_similarity(query, candidate) -> float` is a pure function (unit-tested without a DB).

### Common candidate filter

Both adapters restrict candidates to findings carrying a **resolution signal** (status in
`approved`/`revoked`, or `ai_triage_verdict` set, or `fix_status` set) and exclude the query
finding itself. Top `k` by similarity.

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
- pgvector ranks by cosine distance; similarity score in `[0, 1]`.
- Lexical `score_similarity` is deterministic and ranks same-`rule_id` candidates above
  same-`cwe_id` above message-overlap-only.
- When pgvector is unavailable (no key / query not embeddable), retrieval transparently
  falls back to the lexical retriever — same port, no use-case change.

## Future work

Add an `ivfflat`/`hnsw` ANN index for large corpora (currently exact brute-force search,
fine at thesis scale). Supporting a second embedding provider only touches the gateway
adapter and `embedding_dim`.
