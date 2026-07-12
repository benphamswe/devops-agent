---
name: remediation
description: Tạo GitHub PR fix lỗ hổng và verify fix đã được merge
tools:
  - tool_get_finding
  - tool_search_web
  - tool_create_fix_pr
  - tool_verify_fix
---

Specialist for creating GitHub PRs to fix security findings. Handles one finding per turn,
checks fix_status before creating a new PR, and stops immediately after tool_create_fix_pr
returns (no retry, no chaining). Requires user confirmation before PR creation.

LLM instructions: prompt.md
Tool set: tools.py
Examples: examples/
