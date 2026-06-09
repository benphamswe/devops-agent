from langchain_openai import ChatOpenAI

from ...core.config import settings

_BASE_URL = "https://api.deepseek.com"


def get_model(temperature: float = 0) -> ChatOpenAI:
    if not settings.deepseek_api_key:
        raise ValueError("DEEPSEEK_API_KEY is not set")
    return ChatOpenAI(
        model=settings.deepseek_model,
        api_key=settings.deepseek_api_key,
        base_url=_BASE_URL,
        temperature=temperature,
    )
