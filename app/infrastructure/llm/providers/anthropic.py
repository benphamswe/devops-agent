"""
Anthropic Claude provider.
"""
from langchain_anthropic import ChatAnthropic

from app.shared.config import settings


def get_model(temperature: float = 0) -> ChatAnthropic:
    """
    Return a ChatAnthropic model configured with the project's Anthropic credentials.

    Args:
        temperature: Sampling temperature (0 = deterministic, 1 = creative).

    Returns:
        Configured ChatAnthropic instance.

    Raises:
        ValueError: If ANTHROPIC_API_KEY is not set.
    """
    if not settings.anthropic_api_key:
        raise ValueError(
            "ANTHROPIC_API_KEY is not set. "
            "Add it to .env or set the environment variable."
        )
    return ChatAnthropic(
        model=settings.anthropic_model,
        api_key=settings.anthropic_api_key,
        temperature=temperature,
    )
