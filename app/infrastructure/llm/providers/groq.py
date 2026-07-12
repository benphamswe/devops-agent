"""
Groq provider via OpenAI-compatible API.
Groq runs open-source models (Llama, Mixtral, Gemma) at high speed.
Docs: https://console.groq.com/docs/openai
"""
from langchain_openai import ChatOpenAI

from app.shared.config import settings

_BASE_URL = "https://api.groq.com/openai/v1"


def get_model(temperature: float = 0) -> ChatOpenAI:
    """
    Return a ChatOpenAI model pointed at the Groq API endpoint.

    Args:
        temperature: Sampling temperature (0 = deterministic, 1 = creative).

    Returns:
        Configured ChatOpenAI instance with Groq base URL.

    Raises:
        ValueError: If GROQ_API_KEY is not set.
    """
    if not settings.groq_api_key:
        raise ValueError(
            "GROQ_API_KEY is not set. "
            "Add it to .env or set the environment variable."
        )
    return ChatOpenAI(
        model=settings.groq_model,
        api_key=settings.groq_api_key,
        base_url=_BASE_URL,
        temperature=temperature,
    )
