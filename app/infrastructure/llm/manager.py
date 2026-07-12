"""
LLMManager — app-wide AI provider manager.

Single source of truth for all LLM access in the app:
- Agent graph (LangGraph): call get_model() -> BaseChatModel
- Pentest modules: call generate(prompt) -> str with automatic failover

Adding a new provider:
  1. Add app/infrastructure/llm/providers/<name>.py with get_model()
  2. Register it in _REGISTRY below
  3. Add env vars to app/shared/config.py
"""
from __future__ import annotations

import importlib
import logging
import time
from typing import Optional

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from app.shared.config import settings

logger = logging.getLogger(__name__)

# Registry: provider name -> module path (same order = failover priority)
_REGISTRY: dict[str, str] = {
    "deepseek":    "app.infrastructure.llm.providers.deepseek",
    "openai":      "app.infrastructure.llm.providers.openai",
    "anthropic":   "app.infrastructure.llm.providers.anthropic",
    "gemini":      "app.infrastructure.llm.providers.gemini",
    "groq":        "app.infrastructure.llm.providers.groq",
    "mistral":     "app.infrastructure.llm.providers.mistral",
    "openrouter":  "app.infrastructure.llm.providers.openrouter",
    "grok":        "app.infrastructure.llm.providers.grok",
    "litellm":     "app.infrastructure.llm.providers.litellm",
    "ollama":      "app.infrastructure.llm.providers.ollama",
    "lmstudio":    "app.infrastructure.llm.providers.lmstudio",
}

_RETRY_COUNT = 3
_RETRY_BACKOFF = 2  # seconds; doubles each attempt

# Markers used to identify rate-limit / quota errors across all providers.
_RATE_LIMIT_MARKERS = frozenset({
    "429",
    "ResourceExhausted",
    "rate_limit_exceeded",
    "Too Many Requests",
    "RateLimitError",
})


def _is_rate_limit(exc: Exception) -> bool:
    """Return True if exc signals a provider rate-limit or quota error.

    Checks both the string representation of the exception and the exception
    class name so it works across providers (Gemini ResourceExhausted, OpenAI
    RateLimitError, HTTP 429 status strings, etc.).
    """
    text = str(exc) + type(exc).__name__
    return any(marker in text for marker in _RATE_LIMIT_MARKERS)

_SECURITY_SYSTEM_PROMPT = (
    "You are a security expert specializing in penetration testing and "
    "vulnerability research. Provide concise, technically accurate, and "
    "actionable responses."
)


class LLMManager:
    """
    Manages all LLM providers. Lazy-loads on first use.

    Usage (pentest modules):
        manager = LLMManager()
        manager.set_provider("deepseek")   # optional — auto-discovers if skipped
        text = manager.generate("explain this CVE")

    Usage (agent graph via factory.py):
        model = manager.get_model()   # returns BaseChatModel for LangGraph
    """

    def __init__(self) -> None:
        self._loaded: dict[str, BaseChatModel] = {}
        self._active_name: Optional[str] = None
        self._active_model: Optional[BaseChatModel] = None

    # ------------------------------------------------------------------
    # Provider loading
    # ------------------------------------------------------------------

    def _load(self, name: str, temperature: float = 0.3) -> Optional[BaseChatModel]:
        """Load a single provider by name, returning None if not configured."""
        module_path = _REGISTRY.get(name)
        if not module_path:
            logger.debug("LLMManager: unknown provider=%s", name)
            return None
        try:
            module = importlib.import_module(module_path)
            model = module.get_model(temperature=temperature)
            self._loaded[name] = model
            logger.info("LLMManager: loaded provider=%s", name)
            return model
        except ValueError as e:
            # Missing API key — expected when provider is not configured
            logger.warning("LLMManager: provider=%s not configured: %s", name, e)
            return None
        except Exception as e:
            logger.warning("LLMManager: provider=%s failed to load: %s", name, e)
            return None

    def set_provider(self, name: str, temperature: float = 0.3) -> bool:
        """Set the active provider. Returns False if the provider is not configured."""
        model = self._loaded.get(name) or self._load(name, temperature)
        if model is None:
            logger.error("LLMManager: provider=%s not available", name)
            return False
        self._active_name = name
        self._active_model = model
        return True

    def _auto_discover(self, temperature: float = 0.3) -> bool:
        """Try each registered provider in priority order until one loads."""
        for name in _REGISTRY:
            if self.set_provider(name, temperature):
                logger.info("LLMManager: auto-selected provider=%s", name)
                return True
        logger.error(
            "LLMManager: no provider available — set LLM_PROVIDER and the "
            "corresponding API key in .env (available: %s)",
            ", ".join(_REGISTRY),
        )
        return False

    def _ensure_active(self, temperature: float = 0.3) -> bool:
        if self._active_model is not None:
            return True
        return self._auto_discover(temperature)

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def get_model(self, temperature: float = 0) -> BaseChatModel:
        """Return the active BaseChatModel for LangGraph agents."""
        if not self._ensure_active(temperature):
            raise RuntimeError("No LLM provider is available. Check your API keys.")
        return self._active_model  # type: ignore[return-value]

    def generate(self, prompt: str, temperature: float = 0.3, **kwargs) -> str:
        """
        Generate a text response with the security expert system prompt.

        Tries the active provider with exponential backoff (up to _RETRY_COUNT
        attempts), then fails over to other loaded providers, then tries any
        remaining registered providers that have not been loaded yet.

        Args:
            prompt: User prompt to send to the model.
            temperature: Sampling temperature override (default 0.3).
            **kwargs: Reserved for future use.

        Returns:
            Generated text, or empty string if all providers fail.
        """
        if not self._ensure_active(temperature):
            return ""

        messages = [
            SystemMessage(content=_SECURITY_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]

        _PREVIEW = 300  # characters shown in DEBUG logs

        logger.debug(
            "LLMManager: generate — provider=%s temperature=%.1f prompt_len=%d\n"
            "  [PROMPT] %s%s",
            self._active_name,
            temperature,
            len(prompt),
            prompt[:_PREVIEW],
            "..." if len(prompt) > _PREVIEW else "",
        )

        # Attempt active provider with retries
        for attempt in range(_RETRY_COUNT):
            try:
                t0 = time.perf_counter()
                result = self._active_model.invoke(messages)  # type: ignore[union-attr]
                elapsed = time.perf_counter() - t0
                text = result.content if hasattr(result, "content") else str(result)

                logger.debug(
                    "LLMManager: response — provider=%s elapsed=%.2fs response_len=%d\n"
                    "  [RESPONSE] %s%s",
                    self._active_name,
                    elapsed,
                    len(text),
                    text[:_PREVIEW],
                    "..." if len(text) > _PREVIEW else "",
                )
                return text
            except Exception as e:
                # Rate-limit errors get a longer wait (60s, 120s) so the
                # provider quota window can reset before the next attempt.
                # Other errors use the standard exponential backoff.
                if _is_rate_limit(e):
                    wait = 60 * (attempt + 1)  # 60s first attempt, 120s second
                else:
                    wait = _RETRY_BACKOFF ** attempt
                logger.warning(
                    "LLMManager: provider=%s attempt=%d/%d failed: %s — retry in %ds",
                    self._active_name, attempt + 1, _RETRY_COUNT, e, wait,
                )
                if attempt < _RETRY_COUNT - 1:
                    time.sleep(wait)

        # Failover to already-loaded providers
        for name, model in self._loaded.items():
            if name == self._active_name:
                continue
            try:
                logger.info("LLMManager: failing over to provider=%s", name)
                t0 = time.perf_counter()
                result = model.invoke(messages)
                elapsed = time.perf_counter() - t0
                text = result.content if hasattr(result, "content") else str(result)
                self._active_name = name
                self._active_model = model
                logger.debug(
                    "LLMManager: response — provider=%s elapsed=%.2fs response_len=%d\n"
                    "  [RESPONSE] %s%s",
                    name, elapsed, len(text),
                    text[:_PREVIEW], "..." if len(text) > _PREVIEW else "",
                )
                return text
            except Exception as e:
                logger.warning("LLMManager: failover provider=%s failed: %s", name, e)

        # Failover to unloaded providers
        for name in _REGISTRY:
            if name in self._loaded:
                continue
            model = self._load(name, temperature)
            if model is None:
                continue
            try:
                t0 = time.perf_counter()
                result = model.invoke(messages)
                elapsed = time.perf_counter() - t0
                text = result.content if hasattr(result, "content") else str(result)
                self._active_name = name
                self._active_model = model
                logger.debug(
                    "LLMManager: response — provider=%s elapsed=%.2fs response_len=%d\n"
                    "  [RESPONSE] %s%s",
                    name, elapsed, len(text),
                    text[:_PREVIEW], "..." if len(text) > _PREVIEW else "",
                )
                return text
            except Exception as e:
                logger.warning("LLMManager: failover provider=%s failed: %s", name, e)

        logger.error("LLMManager: all providers exhausted")
        return ""

    def get_available_providers(self) -> list[str]:
        """Return names of providers that loaded successfully."""
        return list(self._loaded.keys())

    @property
    def active_provider(self) -> Optional[str]:
        return self._active_name


# Module-level singleton — shared across the app
_default_manager: Optional[LLMManager] = None


def get_manager() -> LLMManager:
    """Return the app-wide singleton LLMManager."""
    global _default_manager
    if _default_manager is None:
        _default_manager = LLMManager()
        _default_manager.set_provider(settings.llm_provider)
    return _default_manager
