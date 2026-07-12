# Agent Infrastructure Audit

## What Are the Three Categories?

A production AI agent system is not a single monolith — it is built from three distinct
layers that each solve a different class of problems. The Harness layer defines the
reasoning patterns an agent follows: does it loop, plan, delegate, or pause for human
input? The Framework layer is the execution engine that wires those patterns together
into a stateful graph with persistence, routing, and streaming. The Runtime layer is
everything that executes outside the reasoning loop: provider calls, credential
injection, retry logic, database access, and identity propagation. Separating these
layers makes the system easier to reason about and to evolve independently: you can
swap a framework without touching reasoning patterns, or change a provider without
touching routing logic.

The analogy holds well in practice. The Harness is the play — it contains the logic
and choreography of how an agent thinks. The Framework is the stage machinery — the
state machine, message bus, and checkpoint rails that let the play run consistently
night after night. The Runtime is the crew and equipment — the LLM API calls, database
writes, retries on network failure, and identity tokens that do the physical work
invisibly in the background.

---

## Category 1: Agent Harnesses

### What Is an Agent Harness?

A harness is a reusable behavioral pattern that determines how an agent reasons and
acts given a user request. It is independent of any specific framework: the same ReAct
loop, for example, can be built with LangGraph, with raw asyncio, or with a hand-rolled
`while True` loop. The harness answers the question: "given a user request, what
reasoning loop does the agent follow before producing an answer?" It is the intellectual
architecture of the agent, not its plumbing.

Harnesses are composable. A supervisor harness decides which specialist to invoke; the
specialist uses a ReAct loop; the ReAct loop may delegate to a sub-agent; the sub-agent
may pause for human confirmation. None of these require each other to know about the
underlying framework — they compose through shared state and tool conventions.

### Harness Patterns Used in This Project

**1. ReAct loop (Reason + Act)**

The ReAct pattern alternates between reasoning about the next step and executing a tool
call, iterating until the agent has enough information to produce a final answer. Each
specialist in this project follows this loop. The agent sees the current message
history, reasons about what tool to call next, executes it, observes the result, and
decides whether to continue or respond.

ReAct is used here because each specialist (triage, analysis, pentest, remediation,
audit, data_analysis) needs to call multiple tools in a dynamic sequence that depends
on intermediate results. A triage agent, for example, may first call `get_finding`,
then call `search_precedents`, then conditionally delegate CVE research to a sub-agent
before writing a verdict.

Implementation: `graph.py` lines 218-258, where `create_react_agent` is called for
each of the six specialists. Three research-heavy specialists (triage, analysis,
data_analysis) receive `state_schema=AgentState` so they can also read and write the
`todos` and `files` fields in shared state (lines 218-239). The three action-focused
specialists (remediation, audit, pentest) are created without `state_schema` because
they perform a single targeted action rather than multi-step research (lines 242-258).

Reference: https://arxiv.org/abs/2210.03629

**2. Supervisor routing**

The supervisor harness is a meta-agent that reads the incoming user request and decides
which specialist or sequence of specialists to invoke. It can be deterministic (regex
keyword matching) or semantic (LLM-based) when the request is ambiguous.

This harness is used because a single Slack message may need triage followed by
remediation, or pentest followed by analysis. The supervisor decouples intent detection
from execution, so specialists do not need to know about each other and remain focused
on their own domain.

The implementation is two-stage. Stage 1 is a regex fast path in `_classify_intent`
(`graph.py` lines 128-154): deterministic, zero API cost, handles unambiguous single-
keyword messages. Stage 2 delegates to `SupervisorRouter` (`graph.py` lines 355-396)
when two or more keyword categories match the same message, returning an ordered agent
list with a confidence score. If confidence falls below `CONFIDENCE_THRESHOLD`, the
router asks the user to clarify instead of guessing. The routing decision is written to
`state["next"]` and `state["agent_queue"]`.

**3. Sub-agent delegation (task tool)**

The sub-agent pattern allows a specialist to spawn a focused child agent for a sub-task
that requires isolated context. The child agent has its own tool set and its own ReAct
loop, and it receives only the sub-task description rather than the parent's full
message history. Its result is returned as a tool message, and any files it wrote are
merged back into the parent's file store.

CVE research is the canonical example here. Deep research on a CVE involves multiple
web searches, URL fetches, and structured extraction of CVSS scores, affected versions,
and patch notes. Running this inline in the triage agent's ReAct loop would pollute its
context with dozens of intermediate tool results. The sub-agent receives a clean slate
with only the research task description, the original user request for context, and the
shared file store.

Implementation: `sub_agents.py` lines 33-157, the `create_task_tool` factory. The
triage agent receives a `task` tool compiled from this factory at `graph.py` lines
201-215. The `task` tool is an async function decorated with `@tool` that dispatches to
the named sub-agent and merges the result back via a `Command(update=...)` return
(`sub_agents.py` lines 82-155).

Reference: https://github.com/langchain-ai/deep-agents-from-scratch

**4. HITL (Human-in-the-Loop)**

The HITL harness suspends graph execution mid-run and waits for explicit human
confirmation before a destructive write operation. The agent formats a confirmation
message, the framework persists the full state at the suspension point, and the Slack
handler forwards the prompt to the user. When the user replies with an affirmation, the
handler calls `ainvoke(Command(resume=True))` to replay from the interruption point.
Execution continues from the line immediately after the `interrupt()` call, so the
write operation proceeds only after confirmation.

This harness is required for `create_fix_pr`, `approve_finding`, and `revoke_finding`
(`hitl.py` line 19) because these operations write to GitHub or to the database and
cannot be undone without manual intervention. No other finding-state transitions require
HITL because they are read-only or advisory.

Implementation: `hitl.py` lines 34-58, the `request_confirmation` function calls
`interrupt()` from `langgraph.types`. The complement is `is_confirmation` (`hitl.py`
lines 61-70), which the Slack handler calls to detect whether the user's message is an
affirmation before resuming.

Reference: https://langchain-ai.github.io/langgraph/concepts/human_in_the_loop/

**5. Reflection / self-critique**

After each specialist responds, a dedicated reflection node evaluates the response
against a structural rubric before passing control to the next queued agent. If the
response fails the check (too short, missing required keywords, or failing a triage-
specific LLM rubric), the reflection node injects a correction `HumanMessage` and
increments a retry counter so the same specialist runs again. Retries are capped at one
pass to prevent infinite loops.

Reflection is used because LLM responses for triage can be vague, missing required
verdict/confidence fields, or relying on vague reasoning not grounded in the evidence
provided. The reflection node enforces structure before the response reaches the user.

Implementation: `reflection.py` lines 77-152, the `reflection_node` async function.
The required signals per agent type are declared in `REQUIRED_SIGNALS` (`reflection.py`
lines 12-17): triage requires `verdict`, `confidence`, and `recommended_action`;
analysis, remediation, audit, and pentest have no structural requirements. For triage,
an additional LLM rubric check (`_rubric_check_triage`, `reflection.py` lines 38-74)
asks the model whether the reasoning is grounded in concrete evidence. The conditional
edge `reflection_should_retry` (`reflection.py` lines 155-171) routes back to the
specialist or onward to `drain_queue`.

**6. Planning node**

Before a specialist runs, an LLM call decomposes the request into an ordered TODO list
that is written into `state["todos"]`. The specialist, which carries the deep-agent
tools (`write_todos`, `read_todos`), reads this list at the start of its ReAct loop and
marks items in-progress or completed as it works.

Planning is triggered when the request is either longer than 200 characters or contains
explicit multi-step keywords such as "from-step-by-step", "full analysis", or "all
findings" (`graph.py` lines 117-118, `_needs_planning`). For shorter, single-intent
requests, the planning node is skipped to avoid unnecessary API cost.

Implementation: `graph.py` lines 403-431, the `planning_node` async function. It calls
the LLM with a structured prompt asking for a JSON array of `{content, status}` objects,
strips any markdown fences, and writes the parsed list to `state["todos"]`. Parse
failures are logged at DEBUG and treated as non-fatal, so the specialist runs without a
pre-built plan rather than failing.

**7. Deep-agent pattern (TODO + virtual filesystem)**

The deep-agent pattern externalizes the agent's working memory into two first-class
state fields: `todos` (an ordered task list) and `files` (an in-memory key-value store
of filename to content). Both fields persist across all node invocations within a
session, and the `files` field survives across sessions by being serialized to episodic
memory.

This pattern is applied to the three research-heavy specialists (triage, analysis,
data_analysis). Without it, a triage agent handling 20+ findings would fill the LLM
context window with intermediate tool results, losing coherence toward the end of the
session. Writing partial results to files and tracking progress in todos keeps the
active context lean.

Implementation: `state.py` lines 37-47 for the `todos` and `files` fields (with
`file_reducer` at lines 21-27 for right-wins merge semantics). The deep-agent tool set
is defined in `app/infrastructure/tools/agent/context_tools.py` and imported as
`DEEP_AGENT_TOOLS` in `graph.py` line 47. Specialists receive these tools via
concatenation at graph construction time (`graph.py` lines 219-239).

Reference: https://github.com/langchain-ai/deep-agents-from-scratch

### Pre-8-tasks Status vs Post-8-tasks

| Harness | Before | After (Task) |
|---|---|---|
| ReAct loop | Functional | No change |
| Supervisor routing | Functional | No change |
| Sub-agent delegation | Functional | No change |
| HITL | Functional | No change |
| Reflection | Functional | No change |
| Planning node | Missing | Added (Task 8) |
| Deep-agent (TODO + FS) | Functional | No change |
| Inter-agent handoff | triage to remediation only | Generic agent_outputs (Task 2) |
| Parallel fan-out | Sequential only | parallel_queue + asyncio.gather (Task 5) |

---

## Category 2: Agent Frameworks

### What Is an Agent Framework?

The framework is the execution engine — the state machine, message bus, checkpointer,
and routing wires that connect harness patterns together. If the harness is the "what",
the framework is "how it runs". LangGraph is the framework used here: it provides a
directed graph where nodes are Python async functions and edges encode routing logic,
including conditional branching, interrupt-and-resume, and parallel fan-out. The
framework handles state persistence, streaming event emission, and checkpoint-based
resume transparently so that harness code remains clean Python logic with no framework
coupling.

This separation matters in practice. The `reflection_node` function is pure Python: it
reads from `state`, computes an outcome, and returns a dict. LangGraph handles the
mechanics of calling it, merging its return dict into the full state, and dispatching to
the next node. Neither layer needs to know about the other's internals.

### Framework Components Used

**1. StateGraph and AgentState**

`StateGraph(AgentState)` defines the graph topology. `AgentState` is a `TypedDict` that
LangGraph uses to type-check node inputs and outputs and to apply field-level reducers
when merging partial state updates from multiple nodes.

Key fields and their reducers (defined in `state.py`):

- `messages` uses `add_messages` (line 31): the standard LangGraph append-only message
  list. New messages from any node are appended rather than overwriting the list.
- `files` uses `file_reducer` (lines 21-27): merges two dicts with right-side keys
  winning on conflict, allowing sub-agents to add files without clobbering the parent's
  existing file store.
- `agent_outputs` uses `agent_outputs_reducer` (lines 12-18): same right-wins merge
  semantics, used to accumulate structured outputs across a multi-agent sequence.
- `remaining_steps` uses `RemainingSteps` (line 41): a LangGraph managed value that
  decrements with each node execution and aborts the graph when it reaches zero,
  enforcing the per-specialist step budget.

Other routing fields (`next`, `agent_queue`, `parallel_queue`, `needs_planning`,
`reflection_retry_count`) are plain values with no reducer, meaning the last write wins.

Reference: https://langchain-ai.github.io/langgraph/concepts/low_level/

**2. Nodes and conditional edges**

The graph contains 13 nodes (12 explicit plus END) wired in `_build()` (`graph.py` lines
785-871):

1. `trim_context` — drops oldest messages when history exceeds `agent_max_messages`
2. `memory_load` — fetches relevant episodic memories and cross-thread todos
3. `router` — two-stage intent classification, sets `next` and `agent_queue`
4. `planning` — optional LLM-based TODO decomposition (gated by `needs_planning`)
5. `analysis` — deep ReAct specialist for security analysis
6. `remediation` — action-focused specialist for fix PR creation
7. `audit` — action-focused specialist for approve/revoke operations
8. `triage` — deep ReAct specialist with CVE research sub-agent
9. `pentest` — action-focused specialist for web vulnerability scanning
10. `data_analysis` — deep ReAct specialist for charts and statistics
11. `reflection` — structural quality check, optional retry injection
12. `drain_queue` — pops next agent from queue or runs a parallel batch
13. `memory_save` — persists verdicts, approvals, and planning state

The three conditional edge groups:

- Router to specialist (`graph.py` lines 804-829): routes to `planning` if
  `needs_planning` is set, otherwise directly to the primary specialist.
- Reflection to retry-or-continue (`graph.py` lines 840-852): routes back to the
  specialist when `reflection_should_retry` returns a specialist name, or forward to
  `drain_queue` when it returns `"continue"`.
- Drain-queue to next-or-end (`graph.py` lines 854-867): routes to the next queued
  specialist or to `memory_save` when the queue is empty.

Full flow:

```
START -> trim_context -> memory_load -> router -> [planning?] -> specialist
      -> reflection -> drain_queue -> memory_save -> END
```

**3. AsyncPostgresSaver checkpointer**

The checkpointer persists the full `AgentState` to PostgreSQL after every node
execution. Each Slack `thread_id` is a separate checkpoint scope, meaning each thread
has its own independent conversation history. If the app restarts mid-conversation, the
next invocation for that thread resumes exactly where it left off.

This is also what makes HITL possible: when `interrupt()` raises `NodeInterrupt`, the
checkpointer has already written the state up to that point. The `Command(resume=True)`
invocation replays from the checkpoint, skipping nodes that already completed.

Implementation: `graph.py` lines 775-782, `init_checkpointer()`, which opens an
`AsyncConnectionPool` and initializes `AsyncPostgresSaver`. The checkpointer is passed
to `workflow.compile(checkpointer=checkpointer)` at `graph.py` line 871.

Reference: https://langchain-ai.github.io/langgraph/concepts/persistence/

**4. astream_events v2 and ainterleave_events**

`astream_events` yields fine-grained events from every node execution:
`on_chat_model_stream` events carry partial LLM tokens, and `on_tool_start` /
`on_tool_end` events carry tool invocation details. The Slack delivery layer uses
`ainterleave_events` to translate this stream into typed tuples — `("messages", text)`
for streaming tokens and `("tool_calls", dict)` for tool activity — which it forwards
to the Slack thread in near-real time so users see incremental output rather than
waiting for the full response.

Reference: https://python.langchain.com/docs/how_to/streaming/

**5. interrupt() and Command(resume=True)**

`interrupt()` (from `langgraph.types`, imported in `hitl.py` line 15) raises
`NodeInterrupt` inside a tool implementation. LangGraph catches this, writes the
current state to the checkpointer, and surfaces the interrupt payload to the caller via
`GraphInterrupt`. The Slack event handler extracts the `message` field from the payload
and sends it to the user. When the user replies with an affirmation (`is_confirmation`
check in `hitl.py` line 61), the handler calls `graph.ainvoke(Command(resume=True),
config=thread_config)` to replay from the saved checkpoint.

Implementation: `hitl.py` lines 34-58 (`request_confirmation`), `hitl.py` lines 61-70
(`is_confirmation`).

**6. subagents.yaml and validate_agent_manifest**

`subagents.yaml` is the declarative manifest of all specialist agents: their names,
descriptions, and tool lists. At startup, `init_graph` (`graph.py` line 881) calls
`validate_agent_manifest()` from `skill_loader.py` (lines 104-130), which cross-checks
every entry in the YAML against the `agents/` directory, warning on any agent that
lacks a `tools.py` or `SKILL.md`. Warnings are logged but do not prevent startup.

This gives the YAML normative weight as the single source of truth for the agent
manifest, so drift between the config and the filesystem is detected at boot time rather
than silently producing misconfigured agents.

Reference: `app/infrastructure/graph/skill_loader.py` lines 104-130.

### Pre-8-tasks vs Post-8-tasks

| Framework Component | Before | After (Task) |
|---|---|---|
| StateGraph wiring | 11 nodes | 12 nodes + planning (Task 8) |
| AgentState | triage_handoff only | agent_outputs + parallel_queue + needs_planning (Tasks 2, 5, 8) |
| Checkpointer | Functional | No change |
| Streaming | Functional | No change |
| subagents.yaml | Dead config | Validated at startup (Task 3) |
| parallel_queue | Missing | Added (Task 5) |

---

## Category 3: Agent Runtime

### What Is the Agent Runtime?

The runtime is everything that executes outside the agent's reasoning loop: provider
calls, database access, authentication, retry logic, and identity propagation. A well-
designed runtime is invisible to the agent — it handles failures, rate limits, and
credential injection so the harness code deals only with domain logic. The agent calls
a tool and gets back a result; it never sees a 429 retry, a pgvector cosine distance
calculation, or a PII scrub pass.

This invisibility is not accidental. It follows the dependency rule in this project's
clean architecture: domain and application layers have no framework imports, and
runtime concerns live entirely in the infrastructure layer. The harness patterns
described above all operate through thin abstractions — gateway ports, tool wrappers,
injected repositories — that the runtime implements behind the scenes.

### Runtime Components

**1. LLM provider management**

`LLMManager` (`app/infrastructure/llm/manager.py`) is a registry of 11 providers in
priority order (deepseek, openai, anthropic, gemini, groq, mistral, openrouter, grok,
litellm, ollama, lmstudio at lines 28-40). Providers are lazy-loaded via
`importlib.import_module` on first use. When no provider is explicitly configured, auto-
discovery iterates the registry in order until one loads successfully.

The retry logic in `generate()` (lines 189-219) uses exponential backoff (2s, 4s base)
for general errors. Rate-limit errors — detected by `_is_rate_limit()` (lines 55-63)
which checks for `"429"`, `"ResourceExhausted"`, `"rate_limit_exceeded"`,
`"Too Many Requests"`, and `"RateLimitError"` across all providers — receive extended
waits of 60 seconds on the first attempt and 120 seconds on the second, giving the
provider quota window time to reset. After three failed attempts, `generate()` fails
over to already-loaded providers, then to unloaded providers in registry order.

For LangGraph agents, `get_llm()` from `app/infrastructure/llm/factory.py` returns a
`BaseChatModel` instance for direct use by `create_react_agent`.

**2. Embedding service**

`OpenAICompatEmbeddingGateway` supports jina, openai, and gemini embedding models via
the OpenAI embeddings API request shape. The `available()` method gates all embedding
calls: if no embedding API key is configured, it returns False, and all callers
gracefully fall back to keyword-based search rather than raising. This makes embeddings
a progressive enhancement rather than a hard dependency.

**3. Vector stores for findings and CVEs**

Three vector store implementations serve different retrieval needs:

- `PgVectorFindingRetriever`: dense cosine similarity over finding embeddings. Uses an
  over-fetch multiplier of 3x and a minimum similarity score of 0.6 to balance recall
  and precision.
- `HybridFindingRetriever`: Reciprocal Rank Fusion of the dense retriever and an ILIKE
  keyword search, combining semantic and lexical signals.
- `PgVectorCveGateway`: semantic search over the CVE embedding table, used by the deep
  CVE research sub-agent to find locally stored CVE records before hitting the web.

**4. Episodic memory**

`SqlAlchemyMemoryRepository.search()` (`memory_repository.py` lines 29-46) tries cosine
similarity via `vector_search()` when an embedding provider is available, and falls back
to `_ilike_search()` (lines 48-66) when it is not. `vector_search()` (lines 87-128)
embeds the query on the fly, queries the `agent_memories` table using the pgvector `<=>`
cosine distance operator, and filters results below `min_score=0.6`.

A separate `get_by_key()` method (lines 68-85) enables precise cross-thread lookups by
`(key, user_id)`, returning the most recent matching row. This method is used by
`memory_load_node` to restore planning state (`todos`) from previous Slack threads.

**5. Cross-thread planning state**

`memory_save_node` (`graph.py` lines 577-644) serializes `state["todos"]` to an
`AgentMemory` row with key `"planning:todos:{user_id}"` and a fixed `thread_id` of
`"__cross_thread__"` (line 632). This special thread ID acts as a global namespace that
is not scoped to any particular Slack thread.

`memory_load_node` (`graph.py` lines 532-574) calls `repo.get_by_key()` on thread
start. When the current thread has no existing todos or files in its checkpoint state,
it restores the serialized todos from the cross-thread record (lines 553-567). This
makes a user's task list survive Slack thread restarts: starting a new thread continues
where the previous one left off rather than starting fresh.

**6. RunContext and ToolRuntime identity**

`RunContext` (`shared/run_context.py` lines 14-19) is a `TypedDict` carrying
`thread_id`, `user_id`, `channel_id`, and `thread_ts`. `make_config()` (lines 32-46)
packages these into `RunnableConfig.configurable`, which LangGraph passes through every
node and tool invocation.

Inside tools, `get_run_context(runtime.config)` (lines 21-29) extracts the typed
context for identity-scoped logging, memory writes, and audit trail entries. The pattern
was formalized after LangGraph 1.x introduced `ToolRuntime` as the standard way to
access per-invocation context inside `@tool` functions. The sub-agent delegation tool
uses this directly at `sub_agents.py` lines 102-103 to log which user triggered the
delegation.

**7. Guardrails (4-layer pipeline)**

The guardrail pipeline runs before any content reaches the database or LLM:

- L1 (HMAC webhook token): every inbound GitHub Actions webhook carries an HMAC-SHA256
  signature. The interface layer verifies it before processing the payload.
- L2 (Pydantic validation): all inbound API request bodies are Pydantic models at the
  FastAPI boundary. Malformed requests are rejected before reaching use cases.
- L3 (ScrubbingService): PII patterns (email addresses, IPv4 addresses) and secrets
  (via `detect-secrets`) are redacted from finding content before it is written to the
  database or included in LLM context.
- L4 (InjectionGuardrail): 8 regex patterns for prompt injection attempts, a maximum
  input length of 2000 characters, and control-character sanitization. Applied by the
  Slack event handler before every `graph.ainvoke` call.

### Pre-8-tasks vs Post-8-tasks

| Runtime Component | Before | After (Task) |
|---|---|---|
| LLM retry | Generic backoff | _is_rate_limit, 60s/120s for 429 errors (Task 6) |
| Episodic memory search | ILIKE only | pgvector cosine + ILIKE fallback (Task 1) |
| Cross-thread planning | Lost on new thread | Persisted by user_id (Task 4) |
| ToolRuntime identity | No user/thread in tools | get_run_context(runtime.config) (Task 7) |
| Guardrails | Functional | No change |
| LLM providers | Functional | No change |
| Embeddings | Functional | No change |
| Vector stores | Functional | No change |

---

## How the Three Categories Relate

A Slack message traces a path through all three categories in sequence. When the message
arrives, the Runtime layer handles it first: the guardrail pipeline (L4 injection check,
L3 PII scrub, L2 Pydantic validation) cleans the input before it touches any internal
system. The LLM manager ensures a provider is active, and `make_config` injects the
user and thread identity into the `RunnableConfig`. Only then does the Framework take
over: `graph.ainvoke` routes the message through `trim_context`, `memory_load`, and
`router`, selecting a specialist and building the queue. The Harness runs next: the
specialist's ReAct loop calls tools, the planning node may decompose the request first,
and the reflection node may inject a correction and trigger a retry. Once the harness
produces a final response, the Framework's `drain_queue` dispatches the next agent if
one is queued, then hands off to `memory_save`. The Runtime completes the cycle with a
database write: triage verdicts and approvals are persisted to `agent_memories` for
cross-session recall.

Each layer is replaceable independently. You could swap LangGraph for a raw asyncio
state machine without touching any harness pattern: `reflection_node`,
`planning_node`, and `router_node` are pure Python functions that read from a dict and
return a dict update. You could add a new LLM provider by adding one file under
`app/infrastructure/llm/providers/` and one registry entry in `manager.py`, with no
changes to routing or reasoning logic. You could replace pgvector with Pinecone for
vector search without changing the guardrail pipeline, the ReAct loop, or the graph
topology.

The clean architecture in this project enforces these boundaries by rule. `domain/` has
no framework imports. `application/` has no LLM or database imports — it receives
repositories and gateways via constructor injection. `infrastructure/` wires the layers
together. This means that any future migration — to a different graph framework, a
different memory store, or a different Slack delivery mechanism — touches only the
infrastructure layer and leaves the business logic intact.

---

## Gaps Remaining After the 8 Tasks

| Gap | Status |
|---|---|
| Long-term semantic memory (knowledge graph) | Not implemented |
| LangGraph Studio debug tooling | Not configured |
| agents/supervisor/ tools.py | Stub only (SKILL.md exists, no tools.py) |
| Parallel fan-out for triage/remediation | Excluded from parallel_queue (sequential dependency) |
