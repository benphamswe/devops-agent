"""
OpenRouter provider — routes to 200+ models from one API.

Supports OpenAI, Anthropic, Google, Meta, Mistral, and more.
HTTP-Referer and X-Title headers are sent for OpenRouter analytics.
Docs: https://openrouter.ai/docs
"""
from langchain_openai import ChatOpenAI

from app.shared.config import settings

_BASE_URL = "https://openrouter.ai/api/v1"


def get_model(temperature: float = 0) -> ChatOpenAI:
    """
    Return a ChatOpenAI model pointed at the OpenRouter API endpoint.

    OpenRouter requires HTTP-Referer and X-Title headers for usage tracking.
    These are injected as default_headers on the client.

    Args:
        temperature: Sampling temperature (0 = deterministic, 1 = creative).

    Returns:
        Configured ChatOpenAI instance with OpenRouter base URL and headers.

    Raises:
        ValueError: If OPENROUTER_API_KEY is not set.
    """
    if not settings.openrouter_api_key:
        raise ValueError(
            "OPENROUTER_API_KEY is not set. "
            "Add it to .env or set the environment variable."
        )
    return ChatOpenAI(
        model=settings.openrouter_model,
        api_key=settings.openrouter_api_key,
        base_url=_BASE_URL,
        temperature=temperature,
        default_headers={
            "HTTP-Referer": "https://github.com/devsec-agent",
            "X-Title": "DevSec Agent",
        },
    )
