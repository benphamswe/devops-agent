"""LLMGateway adapter (layer 3) over the provider factory.

Wraps the configured LangChain chat model (get_llm) for one-shot structured calls.
generate_json tolerates ```json fences and returns {} on any failure, so use cases
degrade gracefully when the model is unavailable or returns malformed output.
"""
from __future__ import annotations

import json
import logging
import re

from langchain_core.messages import HumanMessage

from app.shared.config import settings
from .factory import get_llm
from app.application.ports.ports import LLMGateway

logger = logging.getLogger(__name__)

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)
_OBJ_RE = re.compile(r"\{.*\}", re.DOTALL)

# Which provider key must be present for the active provider to be usable.
_PROVIDER_KEY = {
    "deepseek": "deepseek_api_key",
    "gemini": "gemini_api_key",
    "openai": "openai_api_key",
    "anthropic": "anthropic_api_key",
}


class LangChainLLMGateway(LLMGateway):
    def available(self) -> bool:
        key_attr = _PROVIDER_KEY.get(settings.llm_provider.lower())
        return bool(key_attr and getattr(settings, key_attr, ""))

    async def generate_text(self, prompt: str) -> str:
        model = get_llm()
        resp = await model.ainvoke([HumanMessage(content=prompt)])
        content = getattr(resp, "content", resp)
        return content if isinstance(content, str) else str(content)

    async def generate_json(self, prompt: str) -> dict:
        try:
            raw = (await self.generate_text(prompt)).strip()
        except Exception:
            logger.exception("LLM generate_json call failed")
            return {}
        cleaned = _FENCE_RE.sub("", raw).strip()
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            m = _OBJ_RE.search(cleaned)
            if m:
                try:
                    return json.loads(m.group(0))
                except json.JSONDecodeError:
                    pass
        logger.warning("LLM did not return valid JSON: %.120s", raw)
        return {}
