# Code conventions

- **Async everywhere.** All I/O is `async` (asyncpg, httpx, slack-bolt async, LangGraph
  `ainvoke`/`astream_events`). Never block the event loop with sync I/O.
- **Config via `src/core/config.py`** (pydantic-settings, reads `.env`). Never read
  `os.environ` ad hoc; add a typed field to `Settings`.
- **User-facing text is Vietnamese.** Slack replies, agent prompts, and command output are
  in Vietnamese. The emoji in Slack output and agent system prompts (severity icons, status
  markers) are an intentional product UX convention — keep them in user-facing strings.
- **Code/comments/docs you author stay plain text** — no emoji or icon characters in source,
  comments, commit messages, or markdown. The only exception is the Vietnamese *user-facing*
  Slack/agent strings above.
- **Guardrails are layered** (`docs/architecture.md`): L1 webhook token, L2 Pydantic, L3
  PII/secret scrub before DB+LLM, L4 prompt-injection check before the graph. New ingress
  or LLM-facing paths must respect the relevant layer.
- **Agent tools are function tools** (`@tool` in `src/agent/lc_tools.py`). The docstring is
  the model-facing spec; write it for the LLM. `user_id` is injected via
  `RunnableConfig.configurable`, never taken as an LLM-supplied argument.
- **Write actions need confirmation.** `approve_finding`, `revoke_finding`, `create_fix_pr`
  must ask the user to confirm first and write an audit trail.
