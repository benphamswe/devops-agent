"""
DeepSeek provider via OpenAI-compatible API.
Docs: https://platform.deepseek.com/api-docs/
"""
from langchain_openai import ChatOpenAI

from app.shared.config import settings

_BASE_URL = "https://api.deepseek.com"


def get_model(temperature: float = 0) -> ChatOpenAI:
    """
    Return a ChatOpenAI model pointed at the DeepSeek API endpoint.

    Args:
        temperature: Sampling temperature (0 = deterministic, 1 = creative).

    Returns:
        Configured ChatOpenAI instance with DeepSeek base URL.

    Raises:
        ValueError: If DEEPSEEK_API_KEY is not set.
    """
    if not settings.deepseek_api_key:
        raise ValueError(
            "DEEPSEEK_API_KEY is not set. "
            "Add it to .env or set the environment variable."
        )
    return ChatOpenAI(
        model=settings.deepseek_model,
        api_key=settings.deepseek_api_key,
        base_url=_BASE_URL,
        temperature=temperature,
    )
