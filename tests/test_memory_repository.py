"""Unit tests for SqlAlchemyMemoryRepository.

No real DB or LLM calls: repositories and gateways are replaced with fakes.
asyncio_mode = auto (set in pytest.ini) — no explicit event loop management needed.
"""
from __future__ import annotations

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.infrastructure.repositories.memory_repository import SqlAlchemyMemoryRepository


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_row(key="k1", value="sql injection found", user_id="u1", score=0.85):
    row = MagicMock()
    row.key = key
    row.value = value
    row.user_id = user_id
    row.created_at = datetime(2024, 1, 1)
    row.score = score
    return row


# ---------------------------------------------------------------------------
# test_search_falls_back_to_ilike_when_no_embedding
# ---------------------------------------------------------------------------

async def test_search_falls_back_to_ilike_when_no_embedding():
    """When the embedding gateway reports available()=False, search() must
    delegate to _ilike_search and never call vector_search."""
    repo = SqlAlchemyMemoryRepository()

    ilike_result = [{"key": "k1", "value": "sql injection", "user_id": "u1", "created_at": None}]

    mock_gw = MagicMock()
    mock_gw.available.return_value = False

    with (
        patch.object(repo, "_ilike_search", new=AsyncMock(return_value=ilike_result)) as mock_ilike,
        patch.object(repo, "vector_search", new=AsyncMock()) as mock_vector,
        patch.dict(
            "sys.modules",
            {
                "app.infrastructure.embeddings.embedding_gateway": MagicMock(
                    OpenAICompatEmbeddingGateway=MagicMock(return_value=mock_gw)
                )
            },
        ),
    ):
        result = await repo.search("sql injection", limit=3)

    mock_ilike.assert_awaited_once_with("sql injection", limit=3)
    mock_vector.assert_not_awaited()
    assert result == ilike_result


# ---------------------------------------------------------------------------
# test_search_uses_vector_when_embedding_available
# ---------------------------------------------------------------------------

async def test_search_uses_vector_when_embedding_available():
    """When the embedding gateway is available, search() delegates to vector_search."""
    repo = SqlAlchemyMemoryRepository()

    vector_result = [{"key": "k2", "value": "rce vuln", "user_id": "u2", "created_at": None}]

    mock_gw = MagicMock()
    mock_gw.available.return_value = True

    with (
        patch.object(repo, "vector_search", new=AsyncMock(return_value=vector_result)) as mock_vector,
        patch.object(repo, "_ilike_search", new=AsyncMock()) as mock_ilike,
    ):
        # Patch the import of OpenAICompatEmbeddingGateway inside the method body.
        with patch.dict(
            "sys.modules",
            {
                "app.infrastructure.embeddings.embedding_gateway": MagicMock(
                    OpenAICompatEmbeddingGateway=MagicMock(return_value=mock_gw)
                )
            },
        ):
            result = await repo.search("rce", limit=5)

    mock_vector.assert_awaited_once_with("rce", limit=5)
    mock_ilike.assert_not_awaited()
    assert result == vector_result


# ---------------------------------------------------------------------------
# test_vector_search_filters_by_min_score
# ---------------------------------------------------------------------------

async def test_vector_search_filters_by_min_score():
    """vector_search() must exclude rows whose score is below min_score."""
    repo = SqlAlchemyMemoryRepository()

    row_above = _make_row(key="k_above", value="above threshold", score=0.75)
    row_below = _make_row(key="k_below", value="below threshold", score=0.45)
    row_exact = _make_row(key="k_exact", value="exactly at threshold", score=0.60)

    mock_gw = MagicMock()
    mock_gw.available.return_value = True
    # embed() returns a flat list[float] for a single text query
    mock_gw.embed = AsyncMock(return_value=[0.1, 0.2, 0.3])

    mock_db_result = MagicMock()
    mock_db_result.fetchall.return_value = [row_above, row_below, row_exact]

    mock_execute = AsyncMock(return_value=mock_db_result)
    mock_session = AsyncMock()
    mock_session.execute = mock_execute
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock(return_value=False)

    with (
        patch(
            "app.infrastructure.repositories.memory_repository.AsyncSessionLocal",
            return_value=mock_session,
        ),
        patch.dict(
            "sys.modules",
            {
                "app.infrastructure.embeddings.embedding_gateway": MagicMock(
                    OpenAICompatEmbeddingGateway=MagicMock(return_value=mock_gw)
                )
            },
        ),
    ):
        results = await repo.vector_search("test query", limit=10, min_score=0.6)

    returned_keys = {r["key"] for r in results}
    assert "k_above" in returned_keys, "row above min_score should be included"
    assert "k_exact" in returned_keys, "row exactly at min_score should be included"
    assert "k_below" not in returned_keys, "row below min_score should be excluded"


# ---------------------------------------------------------------------------
# test_vector_search_returns_empty_when_embed_fails
# ---------------------------------------------------------------------------

async def test_vector_search_returns_empty_when_embed_fails():
    """vector_search() returns [] when the embedding call returns an empty list."""
    repo = SqlAlchemyMemoryRepository()

    mock_gw = MagicMock()
    mock_gw.available.return_value = True
    mock_gw.embed = AsyncMock(return_value=[])

    with patch.dict(
        "sys.modules",
        {
            "app.infrastructure.embeddings.embedding_gateway": MagicMock(
                OpenAICompatEmbeddingGateway=MagicMock(return_value=mock_gw)
            )
        },
    ):
        results = await repo.vector_search("test query", limit=5)

    assert results == []
