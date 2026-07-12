"""
LLM-based supervisor router for ambiguous multi-intent messages.

Used by router_node when more than one keyword category matches (multi-intent signal).
Falls back to ["analysis"] if the LLM call fails.

Returns RouteResult which includes a confidence score. If confidence < CONFIDENCE_THRESHOLD
the caller should route to analysis and ask the user to clarify.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

from langchain_core.messages import HumanMessage, SystemMessage

logger = logging.getLogger(__name__)

VALID_AGENTS = {"analysis", "remediation", "audit", "triage", "pentest", "data_analysis"}
CONFIDENCE_THRESHOLD = 0.6


@dataclass
class RouteResult:
    agents: list[str]
    confidence: float
    reasoning: str = ""


def _load_supervisor_system() -> str:
    from app.infrastructure.graph.skill_loader import load_system_prompt
    return load_system_prompt("supervisor")


SUPERVISOR_SYSTEM = _load_supervisor_system()


class SupervisorRouter:
    def __init__(self, llm):
        self._llm = llm

    async def route(self, message: str, history: list | None = None) -> RouteResult:
        prompt = [
            SystemMessage(content=SUPERVISOR_SYSTEM),
            HumanMessage(content=f"Message: {message}"),
        ]
        try:
            response = await self._llm.ainvoke(prompt)
            raw = (response.content or "").strip()
            raw = re.sub(r"^```(?:json)?\s*", "", raw)
            raw = re.sub(r"\s*```$", "", raw.strip())
            data = json.loads(raw)
            agents = [a for a in (data.get("agents") or []) if a in VALID_AGENTS]
            if not agents:
                agents = ["analysis"]
            confidence = float(data.get("confidence", 1.0))
            confidence = max(0.0, min(1.0, confidence))
            reasoning = str(data.get("reasoning", ""))
            logger.info(
                "Supervisor routed to %s (confidence=%.2f): %s",
                agents, confidence, reasoning,
            )
            return RouteResult(agents=agents, confidence=confidence, reasoning=reasoning)
        except Exception:
            logger.warning("Supervisor LLM failed, falling back to analysis", exc_info=True)
            return RouteResult(agents=["analysis"], confidence=1.0)
