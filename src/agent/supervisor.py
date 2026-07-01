"""
LLM-based supervisor router for ambiguous multi-intent messages.

Used by router_node when more than one keyword category matches (multi-intent signal).
Falls back to ["analysis"] if the LLM call fails.
"""
from __future__ import annotations

import logging
import re
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

logger = logging.getLogger(__name__)

VALID_AGENTS = {"analysis", "remediation", "audit", "triage"}


class RouterDecision(BaseModel):
    agents: list[Literal["analysis", "remediation", "audit", "triage"]]
    reasoning: str


SUPERVISOR_SYSTEM = """Bạn là supervisor của một hệ thống multi-agent bảo mật.
Nhiệm vụ: phân loại intent của tin nhắn và quyết định agent(s) nào cần xử lý.

Agents:
- analysis: liệt kê findings, giải thích, thống kê, tìm kiếm, so sánh
- triage: phân loại TP/FP, thẩm định, gom nhóm lỗi trùng
- remediation: tạo PR fix, verify fix, vá lỗi
- audit: approve/revoke/phê duyệt finding

Trả về JSON: {"agents": ["agent1", "agent2"], "reasoning": "lý do ngắn"}
- Nếu message có nhiều intent → liệt kê đủ agents theo thứ tự thực hiện
- Nếu không rõ → ["analysis"]
"""


class SupervisorRouter:
    def __init__(self, llm):
        self._llm = llm

    async def route(self, message: str, history: list | None = None) -> list[str]:
        prompt = [
            SystemMessage(content=SUPERVISOR_SYSTEM),
            HumanMessage(content=f"Message: {message}"),
        ]
        try:
            structured = self._llm.with_structured_output(RouterDecision)
            decision = await structured.ainvoke(prompt)
            agents = [a for a in decision.agents if a in VALID_AGENTS]
            if not agents:
                agents = ["analysis"]
            logger.info("Supervisor routed to %s: %s", agents, decision.reasoning)
            return agents
        except Exception:
            logger.warning("Supervisor LLM failed, falling back to analysis", exc_info=True)
            return ["analysis"]
