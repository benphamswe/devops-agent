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
import unicodedata

from langgraph.types import interrupt

logger = logging.getLogger(__name__)

DESTRUCTIVE_TOOLS = frozenset({"create_fix_pr", "approve_finding", "revoke_finding"})

# Invisible / zero-width characters that Slack sometimes embeds in message text.
_INVISIBLE_RE = re.compile(r"[​‌‍‎‏﻿­]")

# Slack markdown formatting chars that wrap text when users copy from bot messages.
_SLACK_MARKUP_RE = re.compile(r"[*_~`]")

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
                f"Xác nhận thực hiện: {summary}?\n"
                "Nhập: ok  |  xác nhận  |  có  — để xác nhận."
            ),
        }
    )


def is_confirmation(text: str) -> bool:
    """Return True when the user message is an affirmative confirmation reply."""
    # Normalize: NFC, remove invisible chars, strip Slack markdown (*bold* _italic_).
    t = unicodedata.normalize("NFC", text.strip())
    t = _INVISIBLE_RE.sub("", t).strip()
    t = _SLACK_MARKUP_RE.sub("", t).strip()
    matched = bool(_CONFIRM_RE.match(t))
    if not matched and len(t) <= 30:
        logger.debug("is_confirmation: no match text=%r bytes=%s", t, t.encode("utf-8").hex())
    return matched
