from langchain_anthropic import ChatAnthropic

from ...core.config import settings


def get_model(temperature: float = 0) -> ChatAnthropic:
    if not settings.anthropic_api_key:
        raise ValueError("ANTHROPIC_API_KEY is not set")
    return ChatAnthropic(
        model=settings.anthropic_model,
        api_key=settings.anthropic_api_key,
        temperature=temperature,
    )
