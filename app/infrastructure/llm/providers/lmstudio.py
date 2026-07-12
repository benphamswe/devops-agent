"""
LM Studio provider — local LLM inference via OpenAI-compatible API.

LM Studio must be running with the local server enabled:
  Open LM Studio -> Local Server tab -> Start Server

Default endpoint: http://localhost:1234/v1
The model name must match the model currently loaded in LM Studio.
Docs: https://lmstudio.ai/docs/local-server
"""
from langchain_openai import ChatOpenAI

from app.shared.config import settings


def get_model(temperature: float = 0) -> ChatOpenAI:
    """
    Return a ChatOpenAI model pointed at the local LM Studio server.

    No API key is required — LM Studio runs entirely on-device.
    The api_key is set to the dummy value "lm-studio" as required by
    the OpenAI client library.

    Args:
        temperature: Sampling temperature (0 = deterministic, 1 = creative).

    Returns:
        Configured ChatOpenAI instance with LM Studio base URL.

    Raises:
        ValueError: If LMSTUDIO_BASE_URL is not set.
    """
    if not settings.lmstudio_base_url:
        raise ValueError(
            "LMSTUDIO_BASE_URL is not set. "
            "Start LM Studio local server and set LMSTUDIO_BASE_URL in .env."
        )
    return ChatOpenAI(
        model=settings.lmstudio_model,
        api_key="lm-studio",
        base_url=settings.lmstudio_base_url,
        temperature=temperature,
    )
