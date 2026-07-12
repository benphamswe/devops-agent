"""EmbeddingGateway adapter (layer 3).

Wraps an OpenAI-compatible embeddings client. Supports jina (default, free),
openai, and gemini by swapping base_url + api_key. Never raises: embed() returns
[] on any failure so callers fall back to the lexical retriever.

Provider setup:
  jina   — get a free key at https://jina.ai (1M tokens/month)
  openai — standard OpenAI key, model text-embedding-3-small
  gemini — Gemini Developer API key, model gemini-embedding-001
"""
from __future__ import annotations

import logging

from langchain_openai import OpenAIEmbeddings

from app.shared.config import settings
from app.application.ports.ports import EmbeddingGateway

logger = logging.getLogger(__name__)

# Providers that use a non-OpenAI base_url and send raw text (no tiktoken tokenization).
_CUSTOM_ENDPOINT_PROVIDERS = {"jina", "gemini"}

_PROVIDER_KEYS = {
    "jina": lambda: settings.jina_api_key,
    "openai": lambda: settings.openai_api_key,
    "gemini": lambda: settings.gemini_api_key,
}

_PROVIDER_BASE_URLS = {
    "jina": "https://api.jina.ai/v1/",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
}


class OpenAICompatEmbeddingGateway(EmbeddingGateway):
    def __init__(self) -> None:
        self._client: OpenAIEmbeddings | None = None

    def _provider(self) -> str:
        return settings.embedding_provider.lower()

    def _provider_key(self) -> str:
        key_fn = _PROVIDER_KEYS.get(self._provider())
        return key_fn() if key_fn else ""

    def available(self) -> bool:
        return bool(self._provider_key())

    def dimension(self) -> int:
        return settings.embedding_dim

    def _embeddings(self) -> OpenAIEmbeddings:
        if self._client is None:
            provider = self._provider()
            kwargs: dict = {
                "model": settings.embedding_model,
                "api_key": self._provider_key(),
                "dimensions": settings.embedding_dim,
            }
            if provider in _CUSTOM_ENDPOINT_PROVIDERS:
                kwargs["base_url"] = _PROVIDER_BASE_URLS.get(provider, settings.embedding_base_url)
                # Non-OpenAI endpoints only accept raw text, not tiktoken token arrays.
                kwargs["check_embedding_ctx_length"] = False
            logger.debug("embedding provider=%s model=%s", provider, settings.embedding_model)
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
