# Quality Attributes Assessment — DevSec Agent

Evidence-based evaluation of six system quality attributes for KLTN thesis defense.
Each section maps the claim to a specific code location and provides a demo command.

---

## 1. Memory

### Architecture (two-tier)

| Tier | Scope | Implementation | Storage |
|---|---|---|---|
| Short-term | Within one Slack thread | `add_messages` reducer in `AgentState` | LangGraph checkpoint (PostgreSQL) |
| Long-term | Across sessions, any thread | `memory_load_node` / `memory_save_node` | `AsyncPostgresStore` + `SqlAlchemyMemoryRepository` |
| Semantic | Finding precedents (RAG) | `HybridFindingRetriever` (pgvector + lexical) | `pgvector` extension |
| Working | Current turn planning state | `todos`, `files`, `loaded_memories` in `AgentState` | Checkpoint |

### Short-term memory flow (graph.py:111-160)

```
START → trim_context → memory_load → router → specialist → reflection → drain_queue → memory_save → END
```

`AgentState.messages` uses `add_messages` (LangGraph's message accumulator) — each node appends without overwriting. The full message history within a thread checkpoint survives across agent restarts.

### Long-term memory (nodes/memory.py:29-135)

`memory_load_node` fires before the router on every request:
1. Queries `AsyncPostgresStore` for the 5 most relevant past memories (vector similarity on user's namespace).
2. Keyword-searches `SqlAlchemyMemoryRepository` for CVE IDs, CWE IDs, finding references.
3. Restores cross-session `todos` list if the thread has no in-progress todos.

`memory_save_node` fires after every response:
- Regex-extracts `finding #N verdict: X` patterns → persists as key-value entry.
- Persists `todos` and `files` for cross-thread recall.

### Semantic memory / RAG (infrastructure/graph/tools.py:73-80)

`HybridFindingRetriever` = `PgVectorFindingRetriever` (RRF re-ranking) + `LexicalFindingRetriever` (fallback). Feeds `TriageFindingUseCase` with the 5 most similar past findings and their resolutions.

### Demo — cross-session recall

```fish
# Session 1: triage finding 1 in Slack
@devsec triage finding 1

# Session 2 (new Slack thread, new instance restart): ask about same finding
@devsec finding 1 was triaged before?
# Expected: bot recalls verdict from memory_load_node (long-term store)
```

### Metrics to cite

```fish
# Count long-term memory entries
docker compose exec db psql -U devsec -d devsec -c "
SELECT count(*) FROM store;
SELECT namespace, key, value->>'content' FROM store LIMIT 10;
"
# Count short-term checkpoints
SELECT count(*) FROM checkpoints;
SELECT count(DISTINCT thread_id) FROM checkpoints;
```

---

## 2. Checkpointing

### Implementation (graph.py:59-94)

`AsyncPostgresSaver` backed by a dedicated `psycopg` connection pool (`min=2, max=10`, `autocommit=True`).
LangGraph calls `checkpointer.setup()` at startup — creates `checkpoints` and `checkpoint_migrations` tables automatically.

### What gets checkpointed

Every node transition writes a checkpoint snapshot of the full `AgentState`:
- All accumulated messages
- Current routing decision (`next`, `agent_queue`)
- Loaded memories and planning state (`todos`, `files`)
- HITL suspension state (when `interrupt()` fires)

### Thread isolation

```python
# events.py:48
thread_id = f"{event['channel']}:{event['ts']}"
# config passed to ainvoke() — each thread has its own checkpoint namespace
```

Each Slack thread maps to a unique `thread_id` → checkpoints are fully isolated. Concurrent conversations from different users never share state.

### Crash recovery

If the app restarts mid-triage:
1. User sends a new message in the same thread.
2. LangGraph loads the checkpoint for that `thread_id`.
3. Execution resumes from the last completed node.

The HITL suspend/resume path depends entirely on checkpointing (see Section 6).

### Demo

```fish
# Check checkpoint count per thread
docker compose exec db psql -U devsec -d devsec -c "
SELECT thread_id, count(*) AS checkpoint_count, max(created_at) AS last_at
FROM checkpoints
GROUP BY thread_id
ORDER BY last_at DESC
LIMIT 10;
"
```

---

## 3. Fault Tolerance

### Defense layers

| Layer | Location | What it handles |
|---|---|---|
| L1 Webhook token | `interfaces/api/webhook.py` | Unauthorized CI webhook calls |
| L2 Pydantic validation | All API routes | Malformed request bodies |
| L3 PII / secret scrub | `shared/guardrails.py` | Secrets in user input before DB + LLM |
| L4 Injection guard | `agent.py:56-60` | Prompt injection before entering graph |
| LLM retry + backoff | `infrastructure/llm/manager.py` | Rate limits, transient failures |
| Triage never raises | `application/use_cases/triage.py:134-146` | Any exception → `uncertain` + human_review |
| Memory nodes non-fatal | `nodes/memory.py:75, 133` | Memory failures don't block agent response |
| Reflection self-correction | `graph/reflection.py:77-151` | Short / incomplete specialist responses |
| GraphRecursionError recovery | `agent.py:107-113` | Runaway tool-call loops |

### LLM retry (manager.py)

```python
_RETRY_COUNT = 3
_RETRY_BACKOFF = 2  # doubles each attempt: 2s, 4s, 8s
_RATE_LIMIT_MARKERS = {"429", "ResourceExhausted", "rate_limit_exceeded", ...}
```

Handles provider-specific error formats (Gemini `ResourceExhausted`, OpenAI `RateLimitError`, HTTP 429) via string matching on exception repr.

### Triage degradation (triage.py:134-146)

```python
except Exception:
    return TriageResultDTO(
        verdict="uncertain", confidence="low",
        reasoning="An error occurred...; human review required.",
        recommended_action="human_review",
    )
```

The use case NEVER raises. Any LLM error, DB error, or code-context failure silently degrades to `uncertain / human_review` — the finding stays in `pending_review` until a human acts.

### Reflection self-correction (reflection.py)

After every specialist response, `reflection_node` checks:
1. Length >= 30 characters.
2. Required keywords present (`verdict`, `confidence`, `recommended_action` for triage).
3. Triage-specific: LLM rubric check (reasoning grounded in evidence?).

On failure, injects a correction `HumanMessage` and re-routes to the same specialist (max 1 retry to prevent loops).

### Demo

```fish
# Simulate LLM failure: set a bad API key
env DEEPSEEK_API_KEY=bad-key uvicorn app.main:app --port 8000
# Send a triage request in Slack — bot should respond with "uncertain" verdict, not crash

# Check triage result shows degradation
docker compose exec db psql -U devsec -d devsec -c "
SELECT id, ai_triage_verdict, ai_triage_reason FROM findings ORDER BY triaged_at DESC LIMIT 3;
"
```

---

## 4. Scalability

### Async I/O (everywhere)

Every I/O path is `async`:
- Database: `asyncpg` via SQLAlchemy `create_async_engine`
- HTTP: `httpx.AsyncClient` for GitHub, CVE lookups
- Slack: `slack-bolt` Socket Mode async handler
- LangGraph: `ainvoke`, `astream_events`, `aget_state`
- LLM providers: `BaseChatModel.ainvoke` → non-blocking

### Connection pooling

| Pool | Size | Config location |
|---|---|---|
| SQLAlchemy (app queries) | min=10, max=30 | `databases/engine.py` |
| psycopg checkpointer | min=2, max=10 | `graph.py:63-68` |
| psycopg long-term store | min=1, max=5 | `graph.py:77-82` |

Total potential DB connections at full load: 45.

### Context bound (scalability ceiling guard)

`trim_context_node` (nodes/context.py) enforces `agent_max_messages=40` cap:
- Keeps the most recent messages (strategy="last").
- Inserts a `SystemMessage` notice when truncation occurs.
- Prevents unbounded memory and token-cost growth on long-running threads.

### Multi-agent fan-out

`AgentState.agent_queue` + `drain_queue_node`: the LLM supervisor can schedule multiple agents in sequence without blocking the Slack event handler — each agent runs after the previous drains.

`AgentState.parallel_queue`: batches of agents that run concurrently in one turn (parallel fan-out for complex multi-tool requests).

### Background tasks (webhook.py)

`process_run()` and `review_pr()` are registered as FastAPI `BackgroundTasks` — the webhook responds immediately with 202, processing happens asynchronously. The Slack event loop is never blocked.

### Demo — concurrent threads

```fish
# Open multiple Slack DMs and send requests simultaneously
# Each thread gets its own checkpoint; async graph handles concurrent ainvoke() calls
# Check DB for concurrent checkpoint writes
docker compose exec db psql -U devsec -d devsec -c "
SELECT count(DISTINCT thread_id) AS active_threads FROM checkpoints
WHERE created_at > now() - interval '5 minutes';
"
```

---

## 5. Streaming

### Implementation (agent.py:22-44, 118-170)

`ainterleave_events()` is a custom async generator over `graph.astream_events(version="v2")`:

```python
async for event in graph.astream_events(inputs, config=config, version="v2", durability="async"):
    if event["event"] == "on_chat_model_stream":
        text = _chunk_text(event["data"]["chunk"])   # yields incremental text
        yield ("messages", text)
    elif event["event"] == "on_tool_start":
        yield ("tool_calls", {"name": ..., "input": ...})
```

Two event types surface to the caller:
- `("messages", str)` — incremental text tokens as the model generates them.
- `("tool_calls", dict)` — notifies when a tool starts executing (`_[tool_name]_` indicator to user).

### Multi-provider content normalization (_chunk_text, agent.py:173-185)

LLM providers return different chunk formats:
- OpenAI / DeepSeek / Groq: `chunk.content` is a `str`
- Anthropic Claude: `chunk.content` is a `list[{"type": "text", "text": "..."}]`

`_chunk_text()` handles both formats transparently — callers get a plain string regardless of provider.

### Silent tool suppression

```python
_SILENT_TOOLS = frozenset({"read_todos", "ls_files"})
```

Housekeeping tools that run on every turn are filtered from the stream — users only see meaningful tool calls (triage, search, create_pr).

### Use cases

| Path | Method | Used by |
|---|---|---|
| Slack (default) | `agent.run()` | All Slack commands/events — full response after graph completes |
| WebSocket / streaming clients | `agent.run_stream()` | Future streaming UI, REST streaming endpoint |

### Demo — streaming output

```python
# Programmatic streaming (from a test or CLI)
async for chunk in agent.run_stream("triage finding 1", user_id="demo"):
    print(chunk, end="", flush=True)
```

---

## 6. Human-in-the-Loop (HITL)

### Mechanism (hitl.py, langgraph.types.interrupt)

```
Tool fires request_confirmation()
  → interrupt() raises NodeInterrupt
    → LangGraph suspends graph, saves checkpoint
      → Slack handler catches GraphInterrupt
        → Sends confirmation prompt to user
          → User replies (ok / confirm / yes / ...)
            → is_confirmation() returns True
              → graph.ainvoke(Command(resume=True))
                → Execution resumes after interrupt()
                  → Tool completes its write
```

### Destructive tools that require confirmation (hitl.py:19)

```python
DESTRUCTIVE_TOOLS = {"create_fix_pr", "approve_finding", "revoke_finding"}
```

All three call `request_confirmation(tool_name, summary)` BEFORE executing any write. If the user never confirms, the checkpoint remains suspended and no write ever occurs.

### Confirmation detection (hitl.py:62-70)

`is_confirmation()` normalizes the text before matching:
1. Unicode NFC normalization.
2. Remove invisible Slack-injected characters (`​`, `‌`, `‍`).
3. Strip Slack markdown (`*`, `_`, `` ` ``, `~`).
4. Regex match against 15+ Vietnamese and English affirmations.

This handles copy-paste artifacts from Slack and mixed-encoding edge cases.

### Cancellation (events.py:147-159)

If the graph is suspended (waiting for confirmation) and the user sends a NEW, non-confirmation message, `agent.run()` is called with the new message — this overwrites the interrupted checkpoint for that thread, effectively cancelling the pending write. No explicit "cancel" command needed.

### Audit trail

Write actions require a minimum 20-character reason (conventions.md). The reason is stored in `approval_reason` and linked to `approved_by` + `approved_at` on the `Finding` entity.

### Demo

```fish
# 1. Ask the agent to approve a finding
@devsec approve finding 1

# Expected bot response: "Confirm action: Approve finding #1 ...?"
# 2. Confirm
ok
# Expected: finding status updated to "approved", audit fields written

# 3. Verify audit trail
docker compose exec db psql -U devsec -d devsec -c "
SELECT id, status, approved_by, approved_at, approval_reason
FROM findings WHERE id = 1;
"
```

### Comparison with simple bot (value of HITL)

| | Simple bot (no HITL) | DevSec Agent (with HITL) |
|---|---|---|
| Approve finding | Executes immediately on request | Requires explicit user confirmation |
| Revoke finding | Immediate write | Requires confirmation |
| Create fix PR | Opens PR without asking | Confirms before opening |
| Crash during write | State lost | Checkpoint survives; can re-confirm later |
| Accidental trigger | Irreversible | Always reversible before confirmation |
