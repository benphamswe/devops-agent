# Task 4: Cross-Thread Planning State

## Problem
LangGraph's `AsyncPostgresSaver` checkpointer scopes conversation state to a single thread (Slack thread). When a user started a new Slack thread, any `todos` or `files` accumulated by a deep agent in a previous thread were lost. Multi-step work that spanned multiple conversations had to be re-explained from scratch each time.

## Solution
`memory_save_node` was extended to persist the `todos` list (and a file name index) into the `agent_memories` table under a user-scoped key (`planning:todos:<user_id>`) with `thread_id="__cross_thread__"`. `memory_load_node` was extended to call `repo.get_by_key()` for that key when the current thread state has neither `todos` nor `files`, and to restore the deserialized todos list into the state update it returns. The restore is skipped when an active deep-agent session is already in progress (non-empty `todos` or `files`), so a live session is never overwritten.

## Files Changed
- `app/infrastructure/graph/graph.py` — `memory_save_node`: added a block that calls `repo.save(key=f"planning:todos:{user_id}", value=json.dumps(todos), thread_id="__cross_thread__")` when `state.get("todos")` is non-empty; also saves a file name index when `state.get("files")` is non-empty; `memory_load_node`: added a block after the keyword-based recall that calls `repo.get_by_key(f"planning:todos:{user_id}", user_id)` when `todos` and `files` are absent, deserializes the value, and returns `{"loaded_memories": memories, "todos": restored}`
- `app/infrastructure/repositories/memory_repository.py` — `get_by_key(key, user_id)` method returns the most recent row matching an exact key and user_id, or None; used by `memory_load_node` for deterministic lookup

## How It Works

```
End of any turn (memory_save_node):
  todos = state.get("todos")
  if todos:
      repo.save(key="planning:todos:<uid>",
                value=json.dumps(todos),
                user_id=uid, thread_id="__cross_thread__")

Start of new turn (memory_load_node):
  if not state.get("todos") and not state.get("files"):
      row = await repo.get_by_key("planning:todos:<uid>", uid)
      if row:
          restored = json.loads(row["value"])
          return {"loaded_memories": memories, "todos": restored}
```

`get_by_key` selects from `agent_memories` where `key = :key AND user_id = :user_id`, ordered by `created_at DESC`, limit 1. This returns the most recently saved planning state for that user across all threads.

## Tests
`tests/test_cross_thread_planning.py`:
- `test_memory_save_persists_todos` — verifies `repo.save()` is called with a key starting `planning:todos:` and that the saved value round-trips through `json.loads`
- `test_memory_save_skips_todos_when_empty` — verifies no `planning:todos:` save call is made when `todos` is absent from state
- `test_memory_load_restores_todos` — verifies `memory_load_node` returns `{"todos": [...]}` when `get_by_key` returns a valid JSON row and state has no existing todos
- `test_memory_load_skips_restore_when_todos_exist` — verifies `get_by_key` is not called when the state already has a non-empty todos list
- `test_memory_load_skips_restore_when_files_exist` — verifies `get_by_key` is not called when `state["files"]` is non-empty
- `test_memory_load_handles_missing_cross_thread_row_gracefully` — verifies the node returns `{"loaded_memories": []}` without raising when `get_by_key` returns None

## References
- LangGraph persistence and threads: https://langchain-ai.github.io/langgraph/concepts/persistence/
- LangGraph cross-thread memory: https://langchain-ai.github.io/langgraph/concepts/memory/#cross-thread-memory
- SQLAlchemy async session: https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html
