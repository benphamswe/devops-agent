# AI Agent Components — Implementation Spec

Six missing components to bring the LangGraph multi-agent system up to production-grade
AI agent standards. Each section follows the 5W1H format and specifies exact files,
interfaces, and acceptance criteria.

---

## Component 1 — Human-in-the-Loop via LangGraph `interrupt`

### What

Replace the current prompt-engineering confirmation ("agent phải hỏi xác nhận trước") with
LangGraph's built-in graph interrupt mechanism. The graph pauses before calling any
destructive tool, persists state, and only resumes when an explicit confirmation signal
arrives from the Slack thread.

### Why

The current approach relies on the LLM following the system prompt. A sufficiently
adversarial input or a model regression can cause the agent to skip the confirmation step.
`interrupt` is enforced at the graph execution layer — the LLM cannot bypass it regardless
of prompt content.

### How — Implementation Steps

1. **Swap checkpointer to `AsyncPostgresSaver`** (prerequisite — MemorySaver cannot persist
   across the suspend/resume cycle).

   ```python
   # src/agent/graph.py
   from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
   async with AsyncPostgresSaver.from_conn_string(settings.database_url) as checkpointer:
       graph = workflow.compile(checkpointer=checkpointer)
   ```

   Add Alembic migration: `alembic revision --autogenerate -m "langgraph_checkpointer_tables"`.

2. **Add `interrupt` before destructive tools.** LangGraph 0.3+ supports
   `interrupt(value)` called inside a tool or node to pause execution:

   ```python
   # src/agent/hitl.py  (new file)
   from langgraph.types import interrupt

   DESTRUCTIVE_TOOLS = {"tool_create_fix_pr", "tool_approve_finding", "tool_revoke_finding"}

   def hitl_interrupt(tool_name: str, summary: str) -> None:
       """Pause the graph and surface a confirmation request to the user."""
       interrupt({"tool": tool_name, "summary": summary, "requires_confirm": True})
   ```

   Wrap each destructive tool's implementation in `src/agent/tools.py` to call
   `hitl_interrupt()` before the write operation.

3. **Resume handler in Slack events** (`src/slack/events.py`): when a user replies
   "ok / xác nhận" to a pending thread, detect the `requires_confirm` interrupt value
   from the graph state and call `graph.ainvoke(Command(resume=True), config=config)`.

4. **Extend `AgentState`** (`src/agent/state.py`): add `pending_interrupt: dict | None`
   field to surface the interrupt payload to the Slack handler.

### Files Affected

- `src/agent/hitl.py` (new)
- `src/agent/graph.py` — checkpointer, compile call
- `src/agent/state.py` — add `pending_interrupt` field
- `src/agent/tools.py` — wrap `create_fix_pr`, `approve_finding`, `revoke_finding`
- `src/slack/events.py` — resume logic
- `migrations/versions/` — new Alembic migration for checkpointer tables

### Acceptance Criteria

- Calling `create_fix_pr` without prior user confirmation raises `NodeInterrupt`.
- State is persisted; restarting the process does not lose a pending interrupt.
- User confirming in Slack resumes the graph and completes the tool call.
- User ignoring or sending a different message does not resume the graph.

Reference: https://langchain-ai.github.io/langgraph/concepts/human_in_the_loop/

---

## Component 2 — LLM-based Supervisor Router

### What

Replace the keyword regex router with a small LLM call that receives the user message and
conversation history and returns a structured routing decision. The regex patterns are
demoted to a fast-path pre-filter only.

### Why

The regex router fails on:
- Split-intent messages ("triage finding #5 rồi fix luôn đi")
- Paraphrases not in the pattern list
- Mixed-language inputs

An LLM supervisor correctly handles nuance while keeping the regex as a zero-cost
short-circuit for the clear-cut common cases (reducing LLM calls on simple queries).

### How — Implementation Steps

1. **Define router output schema** (`src/agent/supervisor.py`, new):

   ```python
   from pydantic import BaseModel
   from typing import Literal

   class RouterDecision(BaseModel):
       agent: Literal["analysis", "remediation", "audit", "triage"]
       reasoning: str  # one-line, for logging only
   ```

2. **Two-stage routing logic:**

   ```
   Stage 1 (free): run existing regex → if unambiguous match, return immediately
   Stage 2 (LLM): call supervisor model with structured output when regex is ambiguous
                  or when message contains multiple keywords
   ```

3. **Supervisor prompt**: instruct the LLM to read the last user message and last 3
   conversation turns, then output `RouterDecision`. Use a small/fast model
   (Gemini Flash or GPT-4o-mini) for cost efficiency — not the main reasoning model.

4. **Multi-agent routing**: when `reasoning` contains evidence of multiple intents
   (e.g., "triage then fix"), return a sequence of agents to call. Extend `AgentState`
   with `agent_queue: list[str]` and add a queue-drain edge in the graph.

5. **Update `router_node`** in `graph.py` to call `SupervisorRouter.route()`.

### Files Affected

- `src/agent/supervisor.py` (new)
- `src/agent/graph.py` — router_node replacement
- `src/agent/state.py` — add `agent_queue: list[str]` field

### Acceptance Criteria

- "triage finding #5 rồi fix luôn đi" routes to `[triage, remediation]` in sequence.
- Simple "liệt kê findings" still routes via regex (zero LLM calls).
- Routing decision is logged with `reasoning` for debuggability.

Reference: https://langchain-ai.github.io/langgraph/concepts/multi_agent/

---

## Component 3 — Context Window Management

### What

Add automatic conversation history trimming so that long Slack threads do not silently
overflow the LLM context window. When the message count exceeds a threshold, replace the
full history with a compressed summary.

### Why

`MemorySaver`/`AsyncPostgresSaver` appends every message indefinitely. LLMs have context
limits (Gemini Flash: 1M tokens, but cost scales linearly). At 50+ messages, tool call
accuracy degrades because the model attends to irrelevant old turns.

### How — Implementation Steps

1. **Add `trim_messages` pre-processing node** in `graph.py`, inserted between `START`
   and `router`:

   ```
   START → trim_context → router → specialist → reflection → END
   ```

   Implementation uses LangChain's built-in `trim_messages()`:

   ```python
   from langchain_core.messages import trim_messages

   async def trim_context_node(state: AgentState) -> dict:
       trimmed = trim_messages(
           state["messages"],
           strategy="last",
           token_counter=len,         # token approximation: 1 message = 1 unit
           max_tokens=40,             # keep last 40 messages
           start_on="human",
           end_on=("human", "tool"),
           include_system=True,
       )
       return {"messages": trimmed}
   ```

2. **Summarization fallback**: if the oldest retained message references a finding ID
   that is no longer in the trimmed window, prepend a one-sentence summary
   "Earlier in this thread: [summary]" generated by a cheap LLM call.

3. **Config**: expose `AGENT_MAX_MESSAGES: int = 40` in `src/core/config.py`.

### Files Affected

- `src/agent/graph.py` — new `trim_context_node`, updated graph edges
- `src/core/config.py` — `AGENT_MAX_MESSAGES` setting

### Acceptance Criteria

- Thread with 100 messages: only the last 40 are sent to the specialist.
- System prompt is always included regardless of trim window.
- No finding IDs are silently dropped without a summary note.

Reference: https://langchain-ai.github.io/langgraph/how-tos/memory/manage-conversation-history/

---

## Component 4 — Cross-session Episodic Memory Store

### What

Add a persistent memory store (separate from the conversation checkpointer) that stores
facts about past decisions — which findings were approved as false positives, which rules
generate noise in this repo, which developers own which modules. The agent queries this
store at the start of each conversation to pre-load relevant context.

### Why

The checkpointer only restores a specific thread. A developer starting a new Slack
thread has no access to decisions made in prior threads. The memory store provides
cross-thread, cross-session learning that accumulates over time.

### How — Implementation Steps

1. **Define memory schema** (`src/agent/memory_store.py`, new):

   ```python
   from pydantic import BaseModel

   class AgentMemory(BaseModel):
       key: str            # e.g. "rule:semgrep.sql-injection:verdict"
       value: str          # free text summary
       user_id: str        # who created this memory
       thread_id: str      # originating thread
       created_at: str
   ```

2. **Persistence**: store memories in the `agent_memories` PostgreSQL table (new
   Alembic migration). Key is indexed for fast lookup.

3. **Memory port** (`src/usecases/ports.py`):

   ```python
   class AgentMemoryStore(ABC):
       async def save(self, memory: AgentMemory) -> None: ...
       async def search(self, query: str, limit: int = 5) -> list[AgentMemory]: ...
       async def delete(self, key: str) -> None: ...
   ```

4. **Memory injection node** in `graph.py`: runs before `router`, fetches relevant
   memories based on keywords in the current message, prepends them to context as a
   `SystemMessage` with prefix "Lịch sử tương tự:".

5. **Memory save node**: runs after specialist, before END. The specialist's final
   response is scanned for decision patterns (approved FP, created PR, triage verdict)
   and relevant facts are written to the store.

6. **LangGraph `InMemoryStore` for dev**, `AsyncPostgresStore` for prod — switchable
   via `AGENT_MEMORY_BACKEND=memory|postgres` env var.

### Files Affected

- `src/agent/memory_store.py` (new)
- `src/repositories/memory_repository.py` (new)
- `src/usecases/ports.py` — `AgentMemoryStore` port
- `src/agent/graph.py` — memory_load_node, memory_save_node
- `src/agent/state.py` — add `loaded_memories: list[str]` field
- `src/models/entities.py` — `AgentMemory` ORM model
- `migrations/versions/` — new migration

### Acceptance Criteria

- Approving finding #5 as FP in thread A surfaces as context in thread B when
  the same rule appears again.
- Memory entries are scoped by `user_id` — one user's memories do not pollute another's.
- `AGENT_MEMORY_BACKEND=memory` works without a DB (local dev / tests).

Reference: https://langchain-ai.github.io/langgraph/concepts/memory/

---

## Component 5 — Reflection Node

### What

Add a reflection node between every specialist and END. The node runs a lightweight
self-critique pass on the specialist's output before it reaches the user, catching
hallucinations and incomplete responses.

### Why

Specialist agents can return responses that reference tool output incorrectly, omit
required information (e.g., PR URL after `create_fix_pr`), or produce text that looks
confident but is factually wrong. A reflection node acts as a last-resort quality gate
without requiring a full re-run.

### How — Implementation Steps

1. **Add `reflection_node`** in `src/agent/reflection.py` (new):

   ```python
   REFLECTION_CHECKS = {
       "remediation": ["pr_url", "fix_branch"],   # required fields in response after create_fix_pr
       "audit":       ["finding_id", "status"],
       "triage":      ["verdict", "confidence"],
       "analysis":    [],                          # free-form, no hard requirements
   }

   async def reflection_node(state: AgentState) -> dict:
       last_ai = _last_ai_message(state["messages"])
       agent_type = state.get("next", "analysis")
       required = REFLECTION_CHECKS.get(agent_type, [])
       issues = [r for r in required if r not in (last_ai.content or "").lower()]
       if not issues:
           return {}   # pass through
       # Ask the specialist to self-correct
       correction_prompt = (
           f"Câu trả lời của bạn thiếu thông tin bắt buộc: {issues}. "
           "Bổ sung thông tin còn thiếu vào câu trả lời."
       )
       # Re-invoke the same specialist with a correction turn (max 1 retry)
       ...
   ```

2. **Graph topology**:

   ```
   specialist → reflection → END
   ```

   Reflection can loop back to the specialist at most once (`reflection_retry_count`
   field in `AgentState`).

3. **Lightweight check first**: before calling the LLM for self-critique, run the
   structural field checks (step 1). Only trigger an LLM correction call when a
   structural check fails — avoids adding latency to every response.

### Files Affected

- `src/agent/reflection.py` (new)
- `src/agent/graph.py` — insert reflection node, add retry edge
- `src/agent/state.py` — add `reflection_retry_count: int` field

### Acceptance Criteria

- `create_fix_pr` response without a PR URL triggers one correction attempt.
- Correction attempt succeeds: PR URL appears in final output.
- Correction attempt fails: agent returns error message, not the incomplete response.
- Analysis agent responses pass through without LLM reflection (no added latency).

---

## Component 6 — Agent Evaluation Framework

### What

A pytest-based evaluation suite with a golden dataset of input/expected-output pairs per
agent. Evaluations run in CI on every system prompt change and produce a pass/fail report
comparing agent behavior across LLM provider versions.

### Why

Without evals, any change to a system prompt, tool description, or LLM provider is
unverifiable. Regressions are discovered in production (wrong triage verdict, missed
confirmation step) rather than in CI.

### How — Implementation Steps

1. **Directory structure**:

   ```
   tests/
     evals/
       __init__.py
       conftest.py          # shared fixtures: in-memory DB, mock LLM, mock tools
       golden/
         analysis.json      # golden cases for AnalysisAgent
         triage.json        # golden cases for TriageAgent
         remediation.json   # golden cases for RemediationAgent
         audit.json         # golden cases for AuditAgent
       test_analysis_agent.py
       test_triage_agent.py
       test_remediation_agent.py
       test_audit_agent.py
       test_router.py
   ```

2. **Golden case format** (`golden/triage.json`):

   ```json
   [
     {
       "id": "triage-001",
       "input": "phân loại finding #1",
       "mock_finding": {"id": 1, "rule_id": "semgrep.sql-injection", "severity": "high", ...},
       "mock_code_context": "cursor.execute(f'SELECT * FROM users WHERE id={user_id}')",
       "expect_verdict": "true_positive",
       "expect_confidence_min": 0.7,
       "expect_mentions": ["sql injection", "parameterized"]
     }
   ]
   ```

3. **Mock LLM for determinism**: use LangChain's `FakeListChatModel` for structural
   tests (does the agent call the right tools in the right order?). Use the real LLM
   for quality tests (does the verdict match expected?), gated by `EVAL_USE_REAL_LLM=true`.

4. **Router eval** (`test_router.py`): table-driven test covering 30+ Vietnamese and
   English phrasings per agent intent. Asserts keyword regex routes correctly and that
   the LLM supervisor correctly handles ambiguous cases.

5. **CI integration** (`.github/workflows/ci.yml`): add `pytest tests/evals/ -m "not
   real_llm"` step. The `real_llm` marker gates tests that require actual API keys.

6. **LangSmith integration** (optional, `LANGSMITH_API_KEY` present): wrap eval runs
   with `langsmith.evaluate()` to track metrics over time.

### Files Affected

- `tests/evals/` (new directory, all files new)
- `.github/workflows/ci.yml` — add eval step
- `src/core/config.py` — `EVAL_USE_REAL_LLM`, `LANGSMITH_API_KEY` settings

### Acceptance Criteria

- `pytest tests/evals/ -m "not real_llm"` passes with zero API calls.
- Router test covers 30+ phrasings with >= 90% correct routing.
- Triage golden cases: verdict matches expected for >= 80% of cases when `EVAL_USE_REAL_LLM=true`.
- CI fails when a system prompt change drops triage accuracy below threshold.

Reference: https://docs.smith.langchain.com/evaluation
