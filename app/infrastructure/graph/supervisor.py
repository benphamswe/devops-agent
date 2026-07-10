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


SUPERVISOR_SYSTEM = """Bạn là supervisor của một hệ thống multi-agent bảo mật.
Nhiệm vụ: phân loại intent của tin nhắn và quyết định agent(s) nào cần xử lý.

Agents:
- analysis: liệt kê findings, giải thích, thống kê, tìm kiếm, so sánh
- triage: phân loại TP/FP, thẩm định, gom nhóm lỗi trùng
- remediation: tạo PR fix, verify fix, vá lỗi
- audit: approve/revoke/phê duyệt finding
- pentest: chạy pentest lên URL mục tiêu, xem trạng thái scan, báo cáo lỗ hổng web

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
