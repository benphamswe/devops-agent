"""
LLM-based supervisor router for ambiguous multi-intent messages.

Used by router_node when more than one keyword category matches (multi-intent signal).
Falls back to ["analysis"] if the LLM call fails.
"""
from __future__ import annotations

import json
import logging
import re

from langchain_core.messages import HumanMessage, SystemMessage

logger = logging.getLogger(__name__)

VALID_AGENTS = {"analysis", "remediation", "audit", "triage", "pentest"}


def _load_supervisor_system() -> str:
    from app.infrastructure.graph.skill_loader import load_system_prompt
    return load_system_prompt("supervisor")


SUPERVISOR_SYSTEM = _load_supervisor_system()


class SupervisorRouter:
    def __init__(self, llm):
        self._llm = llm

    async def route(self, message: str, history: list | None = None) -> list[str]:
        prompt = [
            SystemMessage(content=SUPERVISOR_SYSTEM),
            HumanMessage(content=f"Message: {message}"),
        ]
        try:
            response = await self._llm.ainvoke(prompt)
            raw = (response.content or "").strip()
            # Strip markdown fences if present
            raw = re.sub(r"^```(?:json)?\s*", "", raw)
            raw = re.sub(r"\s*```$", "", raw.strip())
            data = json.loads(raw)
            agents = [a for a in (data.get("agents") or []) if a in VALID_AGENTS]
            if not agents:
                agents = ["analysis"]
            logger.info("Supervisor routed to %s: %s", agents, data.get("reasoning", ""))
            return agents
        except Exception:
            logger.warning("Supervisor LLM failed, falling back to analysis", exc_info=True)
            return ["analysis"]
