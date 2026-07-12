---
name: audit
description: Approve hoặc revoke finding sau khi xem xét, ghi audit trail
tools:
  - tool_get_finding
  - tool_approve_finding
  - tool_revoke_finding
---

Write specialist for approving or revoking findings. Enforces a mandatory reason
(>= 20 chars) stored as the audit trail. Three-step flow: get finding → collect reason →
call approve/revoke. Handles two-turn flows where the reason arrives in the next message.

LLM instructions: prompt.md
Tool set: tools.py
Examples: examples/
