---
name: supervisor
description: Router phân loại intent và điều phối agent phù hợp
---

LLM-based fallback router used only when two or more keyword categories match in a single
message (multi-intent). Returns an ordered agent list as JSON. Used by SupervisorRouter
in infrastructure/graph/supervisor.py; not a specialist agent itself.

LLM instructions: prompt.md
