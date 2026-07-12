"""
Grok provider (xAI) via OpenAI-compatible API.
Docs: https://docs.x.ai/api
"""
from langchain_openai import ChatOpenAI

from app.shared.config import settings

_BASE_URL = "https://api.x.ai/v1"


def get_model(temperature: float = 0) -> ChatOpenAI:
    """
    Return a ChatOpenAI model pointed at the xAI Grok API endpoint.

    Args:
        temperature: Sampling temperature (0 = deterministic, 1 = creative).

    Returns:
        Configured ChatOpenAI instance with xAI base URL.

    Raises:
        ValueError: If GROK_API_KEY is not set.
    """
    if not settings.grok_api_key:
        raise ValueError(
            "GROK_API_KEY is not set. "
            "Add it to .env or set the environment variable."
        )
    return ChatOpenAI(
        model=settings.grok_model,
        api_key=settings.grok_api_key,
        base_url=_BASE_URL,
        temperature=temperature,
    )
