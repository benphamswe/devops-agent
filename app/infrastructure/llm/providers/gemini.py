"""
Google Gemini provider via OpenAI-compatible endpoint.
No langchain-google-genai needed — langchain-openai is sufficient.
Docs: https://ai.google.dev/gemini-api/docs/openai
"""
from langchain_openai import ChatOpenAI

from app.shared.config import settings

_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


def get_model(temperature: float = 0) -> ChatOpenAI:
    """
    Return a ChatOpenAI model pointed at the Gemini OpenAI-compatible endpoint.

    Args:
        temperature: Sampling temperature (0 = deterministic, 1 = creative).

    Returns:
        Configured ChatOpenAI instance with Gemini base URL.

    Raises:
        ValueError: If GEMINI_API_KEY is not set.
    """
    if not settings.gemini_api_key:
        raise ValueError(
            "GEMINI_API_KEY is not set. "
            "Add it to .env or set the environment variable."
        )
    return ChatOpenAI(
        model=settings.gemini_model,
        api_key=settings.gemini_api_key,
        base_url=_BASE_URL,
        temperature=temperature,
    )
