# ADR-0004 — RAG retrieval with pgvector

Status: Accepted (supersedes ADR-0003)
Date: 2026-06-14

## Context

ADR-0003 deferred a vector database and shipped a lexical retriever to avoid new
infrastructure. The decision was revisited: real RAG should retrieve on *semantic*
similarity, not just shared rule ids and token overlap. Two findings can describe the
same root cause in different words (a hand-written message vs a tool-generated one), and
lexical scoring misses that. Since the system already runs PostgreSQL, the natural vector
store is pgvector — no separate service to operate.

## Decision

Use **pgvector** as the primary RAG backend, behind the existing `FindingRetriever` port:

- DB image: `pgvector/pgvector:pg17`; migration `0004` runs `CREATE EXTENSION vector` and
  adds a nullable `embedding vector(N)` column to `findings` (N = `settings.embedding_dim`,
  default 768 for Gemini `text-embedding-004`).
- `EmbeddingGateway` port + `OpenAICompatEmbeddingGateway` adapter, reusing the
  OpenAI-compatible client (Gemini's `/openai/embeddings` endpoint, or OpenAI directly).
- Findings are embedded on ingest (`processor.py`, best-effort). The query finding is
  embedded on the fly if it has no stored vector.
- `PgVectorFindingRetriever` ranks resolved candidates by cosine distance in SQL
  (`embedding <=> :q`), returning similarity = `1 - distance`.

The lexical retriever is **kept as a graceful fallback**: when no embedding provider is
configured (`rag_backend != pgvector` or no key), or a query cannot be embedded, retrieval
degrades to `LexicalFindingRetriever`. The port means the use cases, agent tools, and the
TriageAgent are unchanged regardless of backend.

## Consequences

- Semantic retrieval: findings cluster by meaning, not just exact rule/CWE matches.
- New dependencies: the pgvector image, the `pgvector` Python package, and an embedding
  provider key. The fallback keeps the system functional without them.
- Embedding dimension is fixed at migration time. Switching provider (e.g. to OpenAI 1536)
  requires updating `embedding_dim` and re-running the column migration.
- Exact (brute-force) nearest neighbour, no ANN index — fine at thesis scale. An
  `ivfflat`/`hnsw` index can be added later for larger corpora without code changes.
