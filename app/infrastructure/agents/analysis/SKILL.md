---
name: analysis
description: Phân tích, lọc, giải thích findings và cung cấp thống kê bảo mật
tools:
  - tool_list_findings
  - tool_get_finding
  - tool_get_stats
  - tool_find_similar_findings
  - tool_correlate_findings
  - tool_deep_research_cve
  - tool_search_web
  - tool_fetch_url
---

Read-only specialist for listing, filtering, and explaining security findings.
Supports web research (capped at one search + one fetch per question) to supplement
findings that lack CVE context. Advisory only — no writes.

LLM instructions: prompt.md
Tool set: tools.py
Examples: examples/
