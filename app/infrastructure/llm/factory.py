"""
LLM Factory — entry point for agent/graph code.

Returns a configured BaseChatModel from the app-wide LLMManager.
To add a new provider: see src/llm/manager.py (_REGISTRY) and
src/llm/providers/<name>.py.
"""
from __future__ import annotations

from langchain_core.language_models import BaseChatModel

from app.infrastructure.llm.manager import get_manager


def get_llm(temperature: float = 0) -> BaseChatModel:
    """Return the configured LLM for the active provider (LLM_PROVIDER env var)."""
    return get_manager().get_model(temperature=temperature)
