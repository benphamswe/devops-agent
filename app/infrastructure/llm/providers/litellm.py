"""
LiteLLM provider — proxy that routes to 100+ LLM backends.

Model strings use provider/model format, e.g.:
  anthropic/claude-sonnet-4-20250514
  azure/gpt-4o
  openai/gpt-4o
  ollama/llama3.2

drop_params=True is passed so unsupported parameters are silently ignored
instead of raising an error across different backends.

Docs: https://docs.litellm.ai/docs/providers
"""
from langchain_openai import ChatOpenAI

from app.shared.config import settings


def get_model(temperature: float = 0) -> ChatOpenAI:
    """
    Return a ChatOpenAI model pointed at the LiteLLM proxy endpoint.

    LiteLLM proxy must be running locally (LITELLM_BASE_URL) or provided
    as a hosted URL. The proxy handles routing to the actual backend.

    Args:
        temperature: Sampling temperature (0 = deterministic, 1 = creative).

    Returns:
        Configured ChatOpenAI instance pointed at the LiteLLM proxy.

    Raises:
        ValueError: If LITELLM_BASE_URL is not set.
    """
    if not settings.litellm_base_url:
        raise ValueError(
            "LITELLM_BASE_URL is not set. "
            "Start a LiteLLM proxy and set LITELLM_BASE_URL in .env."
        )
    return ChatOpenAI(
        model=settings.litellm_model,
        api_key=settings.litellm_api_key or "litellm",
        base_url=settings.litellm_base_url,
        temperature=temperature,
        # Silently drop params not supported by the backend model
        model_kwargs={"drop_params": True},
    )
