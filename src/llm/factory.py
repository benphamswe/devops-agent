"""
LLM Factory — single entry point for agent code.

Thêm provider mới:
  1. Tạo file src/llm/providers/<name>.py với hàm get_model()
  2. Đăng ký trong _REGISTRY bên dưới
  3. Thêm env vars vào config.py và .env
  Không cần sửa graph.py hay bất kỳ agent code nào.
"""
from __future__ import annotations

from typing import Callable

from langchain_core.language_models import BaseChatModel

from ..core.config import settings

# Registry: provider name → module path
_REGISTRY: dict[str, str] = {
    "deepseek":  "src.llm.providers.deepseek",
    "gemini":    "src.llm.providers.gemini",
    "openai":    "src.llm.providers.openai",
    "anthropic": "src.llm.providers.anthropic",
}


def get_llm(temperature: float = 0) -> BaseChatModel:
    """Return the configured LLM. Provider is set via LLM_PROVIDER env var."""
    provider = settings.llm_provider.lower()
    module_path = _REGISTRY.get(provider)
    if module_path is None:
        available = ", ".join(_REGISTRY)
        raise ValueError(
            f"Unknown LLM_PROVIDER={provider!r}. Available: {available}"
        )

    import importlib
    module = importlib.import_module(module_path)
    return module.get_model(temperature=temperature)
