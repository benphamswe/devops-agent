# ADR-0003 — RAG retrieval without a vector database (for now)

Status: Accepted
Date: 2026-06-14

## Context

The RAG feature needs "find similar past findings". The textbook approach is embeddings +
vector search (pgvector). But the deployment uses stock `postgres:17` (no pgvector
extension), each LLM provider has a different embeddings API, and embedding every finding on
ingest adds latency and a hard dependency on a model being reachable.

## Decision

Define retrieval behind a `FindingRetriever` port and ship a default
`LexicalFindingRetriever` that scores similarity from fields the system already has
(`rule_id`, `cwe_id`, `owasp_category`, file directory, message token overlap). No new
infrastructure, no embedding calls, fully deterministic.

The scoring weights are transparent and unit-tested (`score_similarity`), which also makes
the retrieval explainable — useful for a thesis ("why was this precedent retrieved").

## Consequences

- Runs on the existing Postgres image with zero new dependencies.
- Lexical similarity misses semantic matches (different wording, same concept). Accepted for
  this iteration; the security domain is rule-id-heavy, so exact-rule and CWE matches carry
  most of the signal.
- The port is the seam: a future `EmbeddingFindingRetriever` (pgvector +
  provider embeddings) drops in without touching the use case, the tool, or the agent. The
  swap is an adapter + the DB image + an embedding column.
