"""
Human-in-the-Loop (HITL) helpers for LangGraph interrupt-based confirmation.

Destructive tools call request_confirmation() before their write operation.
LangGraph raises NodeInterrupt, suspending the graph. The Slack handler catches
it, sends the confirmation prompt to the user, and resumes the graph with
Command(resume=True) when the user confirms.
"""
from __future__ import annotations

import logging
import re

from langgraph.types import interrupt

logger = logging.getLogger(__name__)

DESTRUCTIVE_TOOLS = frozenset({"create_fix_pr", "approve_finding", "revoke_finding"})

# Matches affirmative replies from the user in Vietnamese and English.
_CONFIRM_RE = re.compile(
    r"^(confirm|yes|ok|được|đồng\s*ý|xác\s*nhận|ừ|oke|sure|có|tiến\s*hành|làm\s*đi|đi\s*thôi|go|proceed|tiếp\s*tục)\s*[!.]*$",
    re.IGNORECASE | re.UNICODE,
)


def request_confirmation(tool_name: str, summary: str) -> None:
    """Pause the graph and surface a confirmation request to the user.

    Called inside a destructive tool implementation before any write operation.
    Internally calls langgraph.types.interrupt(), which raises NodeInterrupt —
    the graph suspends at this point. The Slack handler catches GraphInterrupt,
    forwards the message field to the user, and calls
    graph.ainvoke(Command(resume=True), config=...) when the user replies with
    an affirmation. On resume, execution continues from the line AFTER this call
    (the actual write operation).

    See: https://langchain-ai.github.io/langgraph/concepts/human_in_the_loop/
    """
    logger.info("hitl interrupt tool=%s summary=%.100r", tool_name, summary)
    interrupt(
        {
            "tool": tool_name,
            "summary": summary,
            "requires_confirm": True,
            "message": (
                f"Xác nhận thực hiện: {summary}? "
                "(reply 'xác nhận' hoặc 'ok' để tiếp tục)"
            ),
        }
    )


def is_confirmation(text: str) -> bool:
    """Return True when the user message is an affirmative confirmation reply."""
    return bool(_CONFIRM_RE.match(text.strip()))
