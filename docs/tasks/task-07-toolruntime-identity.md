# Task 7: ToolRuntime Identity

## Problem
The deep agent context tools (`write_todos`, `read_todos`, `ls_files`, `read_file`, `write_file`) needed access to the current user's identity (`user_id`) and thread (`thread_id`) for logging and future auditing. LangChain 0.x required separate `InjectedState` and `InjectedToolCallId` type annotations on tool function parameters to inject these values. The LangChain 1.x API consolidates both into a single `ToolRuntime` parameter, reducing annotation boilerplate and aligning with the upstream deep-agents pattern.

## Solution
All five context tools were migrated to accept a single `runtime: ToolRuntime` parameter instead of separate `InjectedState` and `InjectedToolCallId` annotations. `ToolRuntime` exposes `runtime.state` (the full `AgentState`), `runtime.tool_call_id` (the call ID for constructing the `ToolMessage` reply), and `runtime.config` (the `RunnableConfig` carrying `configurable` fields). A `RunContext` TypedDict and `get_run_context(config)` helper were introduced in `app/shared/run_context.py` to extract `user_id`, `thread_id`, and `channel_id` from `config["configurable"]` in a typed, centralized way. The `create_task_tool` factory in `sub_agents.py` was updated to pass `runtime.config` to `get_run_context` in the same manner.

## Files Changed
- `app/infrastructure/tools/agent/context_tools.py` — all five tools (`write_todos`, `read_todos`, `ls_files`, `read_file`, `write_file`) now take `runtime: ToolRuntime` as their last parameter; `runtime.state` replaces `InjectedState`; `runtime.tool_call_id` replaces `InjectedToolCallId`; `get_run_context(runtime.config)` is called for identity logging
- `app/infrastructure/graph/sub_agents.py` — the `task` tool function uses `runtime: ToolRuntime`; calls `get_run_context(runtime.config)` to log user identity; reads `runtime.state` for message history and files
- `app/shared/run_context.py` — new file; defines `RunContext` TypedDict with `thread_id`, `user_id`, `channel_id`, `thread_ts`; `get_run_context(config)` extracts from `config["configurable"]`; `make_config(...)` builds a `RunnableConfig` from RunContext fields

## How It Works

```
Slack handler calls graph.ainvoke(state, config=make_config(thread_id, user_id, ...))

Inside a tool call:
  @tool
  def write_file(file_path: str, content: str, runtime: ToolRuntime) -> Command:
      ctx = get_run_context(runtime.config)
      # ctx["user_id"] == "U12345" (from config["configurable"])
      files = dict(((runtime.state or {}).get("files") or {}))
      files[file_path] = content
      return Command(
          update={
              "files": files,
              "messages": [ToolMessage("Saved ...", tool_call_id=runtime.tool_call_id)],
          }
      )
```

`ToolRuntime` is constructed by `create_react_agent` at call time and injected automatically; tool authors declare the parameter type and LangGraph handles the injection. The `state_schema=AgentState` argument on `create_react_agent` is required for `runtime.state` to carry `todos` and `files`.

## Tests
`tests/test_toolruntime_identity.py`:
- `test_write_file_logs_user_id` — constructs a `ToolRuntime` with a `RunnableConfig` carrying `user_id="u42"` and verifies `write_file.func(...)` completes without exception and returns a `Command` with the correct `files` update
- `test_get_run_context_from_toolruntime_config` — verifies `get_run_context` returns a dict with `user_id`, `thread_id`, and `channel_id` matching the values in `configurable`
- `test_get_run_context_defaults_on_empty_config` — verifies `get_run_context(RunnableConfig())` returns empty strings rather than raising

## References
- LangChain 1.x ToolRuntime: https://python.langchain.com/api_reference/core/tools/langchain_core.tools.structured.StructuredTool.html
- LangGraph deep agents from scratch (reference implementation): https://github.com/langchain-ai/deep-agents-from-scratch
- LangChain RunnableConfig: https://python.langchain.com/api_reference/core/runnables/langchain_core.runnables.config.RunnableConfig.html
- `create_react_agent` state_schema: https://langchain-ai.github.io/langgraph/reference/prebuilt/#langgraph.prebuilt.chat_agent_executor.create_react_agent
