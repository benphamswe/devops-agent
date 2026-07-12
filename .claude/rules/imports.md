# Import Rules

## Top-level imports only

All imports go at the top of the file, never inside a function or method body.

```python
# Wrong
def create_task_tool(...):
    from langgraph.prebuilt import create_react_agent  # deferred — not allowed
    ...

# Correct
from langgraph.prebuilt import create_react_agent

def create_task_tool(...):
    ...
```

This applies to all third-party packages (langchain, langgraph, sqlalchemy, httpx, slack_sdk, etc.)
and all internal `app.*` modules.

## Accepted exceptions

Deferred imports are allowed ONLY in these two cases:

**1. Breaking a circular import** — when a top-level import causes an `ImportError` or
`ImportError: cannot import name` at module load due to a circular dependency.
Add a comment explaining which circular dependency it avoids.

```python
async def router_node(state):
    # deferred: SupervisorRouter imports graph state which imports this module
    from app.infrastructure.graph.supervisor import SupervisorRouter
    ...
```

**2. Optional dependency with fallback** — when a package may not be installed and
the code has an explicit `try/except ImportError` fallback path.

```python
try:
    from e2b_code_interpreter import Sandbox
except ImportError:
    return {"error": "e2b-code-interpreter not installed"}
```

## Lazy-init (not a deferred import)

Deferring an import only to delay initialization (e.g. waiting for async setup) is
not a valid reason. Move the import to module level and keep the init logic in the
async function:

```python
# Wrong — deferring import just for lazy init
async def init_checkpointer():
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver  # not a circular dep
    ...

# Correct — import at top, lazy init in async function
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

async def init_checkpointer():
    checkpointer = AsyncPostgresSaver(...)
    ...
```
