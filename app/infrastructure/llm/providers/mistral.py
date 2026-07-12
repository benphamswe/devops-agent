"""
Mistral AI provider via OpenAI-compatible API.
Docs: https://docs.mistral.ai/api/
"""
from langchain_openai import ChatOpenAI

from app.shared.config import settings

_BASE_URL = "https://api.mistral.ai/v1"


def get_model(temperature: float = 0) -> ChatOpenAI:
    """
    Return a ChatOpenAI model pointed at the Mistral AI API endpoint.

    Args:
        temperature: Sampling temperature (0 = deterministic, 1 = creative).

    Returns:
        Configured ChatOpenAI instance with Mistral base URL.

    Raises:
        ValueError: If MISTRAL_API_KEY is not set.
    """
    if not settings.mistral_api_key:
        raise ValueError(
            "MISTRAL_API_KEY is not set. "
            "Add it to .env or set the environment variable."
        )
    return ChatOpenAI(
        model=settings.mistral_model,
        api_key=settings.mistral_api_key,
        base_url=_BASE_URL,
        temperature=temperature,
    )
