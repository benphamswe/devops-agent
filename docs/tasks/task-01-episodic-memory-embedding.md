# Task 1: Episodic Memory Embedding

## Problem
The agent's episodic memory (the `agent_memories` table) previously supported only ILIKE substring matching for recall. This made it impossible to retrieve semantically similar memories when the exact words did not match — for example, recalling a prior triage decision about "Log4Shell" when the user's new message referenced "CVE-2021-44228". There was no vector column on the table and no cosine similarity index.

## Solution
A `vector(1536)` column was added to `agent_memories` via migration `0008_agent_memory_embedding.py`, and an IVFFlat cosine similarity index was created on it. The `AgentMemory` ORM entity was updated to declare the column conditionally (only when the `pgvector` Python package is installed). `SqlAlchemyMemoryRepository` was extended with a `vector_search` method that embeds the query on the fly using `OpenAICompatEmbeddingGateway`, then executes a raw SQL query using pgvector's `<=>` cosine distance operator. The `search` method was updated to route to `vector_search` when the embedding gateway is available and fall back to `_ilike_search` otherwise.

## Files Changed
- `app/domain/entities/agent_memory.py` — added optional `embedding: Mapped[Optional[list[float]]]` column using `pgvector.sqlalchemy.Vector(1536)`, guarded by a try/except ImportError so the app still starts without the `pgvector` package
- `app/infrastructure/repositories/memory_repository.py` — added `vector_search` method (embeds query, raw SQL via `<=>` operator, filters by `min_score=0.6`); updated `search` to prefer vector search when the gateway is available
- `migrations/versions/0008_agent_memory_embedding.py` — adds the `embedding` column as `Text`, then casts it to `vector(1536)`, and creates an IVFFlat cosine index with `lists=100`

## How It Works
1. `search(query)` is called by `memory_load_node` in the graph.
2. It instantiates `OpenAICompatEmbeddingGateway` and calls `available()`.
3. If available, it delegates to `vector_search(query)`.
4. `vector_search` calls `gw.embed(query)` to get a 1536-dimensional float vector.
5. A raw SQL query computes `1 - (embedding <=> cast(:vec AS vector))` as cosine similarity score for every row where `embedding IS NOT NULL`, ordered by ascending distance, limited to `limit` rows.
6. Rows with score below `min_score` (default 0.6) are discarded before returning.
7. If the gateway is unavailable or embedding fails, `_ilike_search` runs a `ILIKE %query%` scan as the fallback.

## Tests
`tests/test_memory_repository.py`:
- `test_search_falls_back_to_ilike_when_no_embedding` — verifies that when `available()` returns False, `_ilike_search` is called and `vector_search` is not
- `test_search_uses_vector_when_embedding_available` — verifies that when `available()` returns True, `vector_search` is called and `_ilike_search` is not
- `test_vector_search_filters_by_min_score` — verifies that rows with score below `min_score` are excluded and rows at or above the threshold are included
- `test_vector_search_returns_empty_when_embed_fails` — verifies that an empty embedding response returns `[]` without raising

## References
- pgvector extension and operators: https://github.com/pgvector/pgvector
- pgvector Python package (SQLAlchemy integration): https://github.com/pgvector/pgvector-python
- IVFFlat index: https://github.com/pgvector/pgvector#ivfflat
- Alembic operations reference: https://alembic.sqlalchemy.org/en/latest/ops.html
