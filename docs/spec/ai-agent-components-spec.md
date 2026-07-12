# AI Agent Components — Implementation Spec

Six missing components to bring the LangGraph multi-agent system up to production-grade
AI agent standards. Each section follows the 5W1H format and specifies exact files,
interfaces, and acceptance criteria.

---

## Component 1 — Human-in-the-Loop via LangGraph `interrupt`

**Status: IMPLEMENTED (with scope change for approve/revoke)**

### What

LangGraph `interrupt` pauses the graph before `create_fix_pr`. The graph persists state via
`AsyncPostgresSaver` and resumes only when the user sends an explicit confirmation in the
same Slack thread.

`approve_finding` and `revoke_finding` use a different mechanism: a mandatory `reason`
argument (>= 20 chars). The reason itself acts as both the human confirmation signal and
the stored audit trail, avoiding the two-round-trip overhead of interrupt for these
lower-risk write operations.

### Why

`interrupt` is enforced at the graph layer — the LLM cannot bypass it regardless of prompt
content. For approve/revoke, requiring a substantive reason (not just "ok") provides an
equivalent safety guarantee while reducing conversational friction.

### Current Implementation

**AsyncPostgresSaver** (`src/agent/graph.py` — `init_checkpointer()`): done. State persists
across restarts; pending interrupts survive process bounces.

**HITL interrupt scope** (`src/agent/hitl.py` — `request_confirmation()`):

```python
DESTRUCTIVE_TOOLS = {"tool_create_fix_pr"}   # approve/revoke excluded — use reason instead

def request_confirmation(tool_name: str, summary: str) -> None:
    interrupt({"tool": tool_name, "message": summary, "requires_confirm": True})
```

**Resume handler** (`src/slack/events.py`): checks `snapshot.tasks[0].interrupts` on each
incoming message. If the graph is suspended, `is_confirmation(text)` decides whether to
call `graph.ainvoke(Command(resume=True))` or surface the pending prompt again.

**Slack markup stripping** (`src/agent/hitl.py` — `is_confirmation()`): NFC-normalize,
strip Slack `*_~`` formatting, strip invisible Unicode before regex match — handles
`_*ok*_` and similar patterns that Slack wraps around bold/italic user copies.

### Files

- `src/agent/hitl.py` — `request_confirmation()`, `is_confirmation()`, `_SLACK_MARKUP_RE`
- `src/agent/graph.py` — `init_checkpointer()`, `AsyncPostgresSaver`
- `src/agent/lc_tools.py` — `tool_approve_finding`/`tool_revoke_finding` use reason only; `tool_create_fix_pr` calls `request_confirmation()`
- `src/slack/events.py` — interrupt detection + resume logic

### Acceptance Criteria (all met)

- Calling `create_fix_pr` without prior user confirmation raises `NodeInterrupt`.
- State is persisted; restarting the process does not lose a pending interrupt.
- User confirming in Slack resumes the graph and completes the tool call.
- `approve_finding`/`revoke_finding` require reason >= 20 chars; no interrupt needed.

Reference: https://langchain-ai.github.io/langgraph/concepts/human_in_the_loop/

---

## Component 2 — LLM-based Supervisor Router

**Status: IMPLEMENTED**

### What

Two-stage router: keyword regex fast path (0 API calls) + LLM supervisor (plain JSON output)
for ambiguous or multi-intent messages. The supervisor returns an ordered list of agents;
the primary runs immediately, the rest queue in `agent_queue` and drain one by one.

### Why

The regex router fails on:
- Split-intent messages ("triage finding #5 then create a fix PR")
- Paraphrases not in the pattern list
- Mixed-language inputs

The LLM supervisor handles nuance while the regex fast path keeps common queries free of
LLM calls.

### Current Implementation

`src/agent/supervisor.py` — `SupervisorRouter.route()`: plain `ainvoke()` + `json.loads()` 
with markdown-fence stripping. `RouterDecision` (Pydantic `with_structured_output`) was
removed because DeepSeek returns `400` for `json_schema` response format. Plain JSON parsing
is provider-agnostic.

```python
data = json.loads(raw)   # raw stripped of ```json fences
agents = [a for a in (data.get("agents") or []) if a in VALID_AGENTS]
```

`src/agent/graph.py` — `router_node`: stage 1 regex → single match or affirmation returns
immediately; stage 2 calls `SupervisorRouter`. All return paths reset `reflection_retry_count: 0`.

`src/agent/state.py` — `agent_queue: list[str]` (plain list, last-write-wins reducer; 
NOT `operator.add` — that caused an infinite drain loop).

### Files

- `src/agent/supervisor.py`
- `src/agent/graph.py` — `router_node`, `drain_queue_node`
- `src/agent/state.py` — `agent_queue`

### Acceptance Criteria (all met)

- "triage finding #5 then create a fix PR" routes to `[triage, remediation]` in sequence.
- Simple "list findings" routes via regex (zero LLM calls).
- Routing decision is logged with `reasoning` for debuggability.
- Works across all LLM providers (no `json_schema` format dependency).

### Implementation Note — dropped RouterDecision

1. **Define router output schema** (`src/agent/supervisor.py`, removed):

   ```python
   # REMOVED — DeepSeek 400 error with json_schema response_format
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

- "triage finding #5 then create a fix PR" routes to `[triage, remediation]` in sequence.
- Simple "list findings" still routes via regex (zero LLM calls).
- Routing decision is logged with `reasoning` for debuggability.

Reference: https://langchain-ai.github.io/langgraph/concepts/multi_agent/

---

## Component 3 — Context Window Management

**Status: IMPLEMENTED**

### What

Automatic conversation history trimming so that long Slack threads do not silently
overflow the LLM context window. When the message count exceeds a threshold, the oldest
messages are dropped before the specialist sees the history.

### Why

`AsyncPostgresSaver` appends every message indefinitely. LLMs have context limits
(Gemini Flash: 1M tokens, but cost scales linearly). At 50+ messages, tool call
accuracy degrades because the model attends to irrelevant old turns.

### Implementation

`trim_context_node` runs as the first graph node after `START`:

   ```
   START → trim_context → memory_load → router → specialist(s) → drain_queue → memory_save → END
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

**Status: IMPLEMENTED**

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
   `SystemMessage` with a "Similar history:" prefix.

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

**Status: IMPLEMENTED**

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
   specialist → reflection → drain_queue → memory_save → END
   ```

   Reflection can loop back to the specialist at most once (`reflection_retry_count`
   field in `AgentState`, reset to 0 by `router_node` on each new turn).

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
