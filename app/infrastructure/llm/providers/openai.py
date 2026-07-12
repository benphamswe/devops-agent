"""
OpenAI provider.
"""
from langchain_openai import ChatOpenAI

from app.shared.config import settings


def get_model(temperature: float = 0) -> ChatOpenAI:
    """
    Return a ChatOpenAI model configured with the project's OpenAI credentials.

    Args:
        temperature: Sampling temperature (0 = deterministic, 1 = creative).

    Returns:
        Configured ChatOpenAI instance.

    Raises:
        ValueError: If OPENAI_API_KEY is not set.
    """
    if not settings.openai_api_key:
        raise ValueError(
            "OPENAI_API_KEY is not set. "
            "Add it to .env or set the environment variable."
        )
    return ChatOpenAI(
        model=settings.openai_model,
        api_key=settings.openai_api_key,
        temperature=temperature,
    )
