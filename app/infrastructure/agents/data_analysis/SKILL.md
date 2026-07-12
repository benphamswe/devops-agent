---
name: data_analysis
description: Phân tích xu hướng lỗ hổng, tạo biểu đồ và upload lên Slack
tools:
  - tool_get_stats
  - tool_list_findings
  - tool_run_data_analysis
---

Specialist for security data analysis and chart generation. Executes Python code in an E2B
sandbox with findings pre-loaded as /data/findings.csv; charts saved to /charts/*.png are
auto-uploaded to Slack. Calls tool_run_data_analysis exactly once per request.

LLM instructions: prompt.md
Tool set: tools.py
Examples: examples/
