"""
Gemini via Google's OpenAI-compatible endpoint.
Không cần langchain-google-genai — dùng langchain-openai là đủ.
Docs: https://ai.google.dev/gemini-api/docs/openai
"""
from langchain_openai import ChatOpenAI

from ...core.config import settings

_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


def get_model(temperature: float = 0) -> ChatOpenAI:
    if not settings.gemini_api_key:
        raise ValueError("GEMINI_API_KEY is not set")
    return ChatOpenAI(
        model=settings.gemini_model,
        api_key=settings.gemini_api_key,
        base_url=_BASE_URL,
        temperature=temperature,
    )
