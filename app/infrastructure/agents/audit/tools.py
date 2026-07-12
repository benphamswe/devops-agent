from app.infrastructure.graph.tools import (
    tool_approve_finding,
    tool_get_finding,
    tool_revoke_finding,
)

TOOLS = [
    tool_get_finding,
    tool_approve_finding,
    tool_revoke_finding,
]
