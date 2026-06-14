"""EmbeddingGateway adapter (layer 3).

Wraps an OpenAI-compatible embeddings client. Gemini exposes an OpenAI-compatible
embeddings endpoint (text-embedding-004, dim 768), so the same langchain-openai
client serves both Gemini and OpenAI by swapping base_url + key. Never raises:
embed() returns [] on any failure so callers fall back to the lexical retriever.
"""
from __future__ import annotations

import logging

from langchain_openai import OpenAIEmbeddings

from ..core.config import settings
from ..usecases.ports import EmbeddingGateway

logger = logging.getLogger(__name__)


class OpenAICompatEmbeddingGateway(EmbeddingGateway):
    def __init__(self) -> None:
        self._client: OpenAIEmbeddings | None = None

    def _provider_key(self) -> str:
        if settings.embedding_provider.lower() == "openai":
            return settings.openai_api_key
        return settings.gemini_api_key  # gemini (default)

    def available(self) -> bool:
        return bool(self._provider_key())

    def dimension(self) -> int:
        return settings.embedding_dim

    def _embeddings(self) -> OpenAIEmbeddings:
        if self._client is None:
            provider = settings.embedding_provider.lower()
            kwargs = {
                "model": settings.embedding_model,
                "api_key": self._provider_key(),
            }
            # Gemini reuses the OpenAI-compatible endpoint; OpenAI uses its default.
            if provider != "openai":
                kwargs["base_url"] = settings.embedding_base_url
            self._client = OpenAIEmbeddings(**kwargs)
        return self._client

    async def embed(self, text: str) -> list[float]:
        text = (text or "").strip()
        if not text or not self.available():
            return []
        try:
            return await self._embeddings().aembed_query(text)
        except Exception:
            logger.exception("Embedding call failed")
            return []
