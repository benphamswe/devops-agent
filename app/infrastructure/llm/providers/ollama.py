"""
Ollama provider — local LLM inference via OpenAI-compatible API.

Ollama must be running locally before use:
  ollama serve
  ollama pull llama3.2

Default endpoint: http://localhost:11434/v1
Docs: https://github.com/ollama/ollama/blob/main/docs/openai.md
"""
from langchain_openai import ChatOpenAI

from app.shared.config import settings


def get_model(temperature: float = 0) -> ChatOpenAI:
    """
    Return a ChatOpenAI model pointed at the local Ollama instance.

    No API key is required — Ollama runs entirely on-device.
    The api_key is set to the dummy value "ollama" as required by the
    OpenAI client.

    Args:
        temperature: Sampling temperature (0 = deterministic, 1 = creative).

    Returns:
        Configured ChatOpenAI instance with Ollama base URL.

    Raises:
        ValueError: If OLLAMA_BASE_URL is not reachable (checked at call time,
            not at model construction — LangChain connects lazily).
    """
    return ChatOpenAI(
        model=settings.ollama_model,
        api_key="ollama",
        base_url=settings.ollama_base_url,
        temperature=temperature,
    )
