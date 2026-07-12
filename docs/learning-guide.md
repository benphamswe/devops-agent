# Learning Guide — DevSec Agent

## Overview

DevSec Agent is an AI-assisted DevSecOps platform built with Python, FastAPI, LangGraph,
and PostgreSQL. It ingests security findings from CI/CD pipelines (Trivy, Semgrep, Snyk,
DepCheck, SpotBugs), enriches and stores them, and exposes a Slack bot powered by a
LangGraph multi-agent system so developers can triage, approve, correlate, and fix
findings in natural language.

The project demonstrates a production-grade intersection of several advanced topics: a
supervisor-routed multi-agent graph with episodic memory and human-in-the-loop
interrupts, a four-layer guardrail pipeline, vector search over security findings, a
multi-provider LLM manager with automatic failover, and Clean Architecture applied to an
AI-agent codebase. Each section below explains a concept, shows where it appears in this
codebase, and links to the official documentation.

---

## 1. LangGraph Core

### Concepts

LangGraph models agent logic as a directed graph of nodes and edges compiled from a
`StateGraph`. Every node is an async function that receives the current state and returns
a partial update. Edges are either deterministic (`add_edge`) or conditional
(`add_conditional_edges`), where a routing function reads state and returns a string key
that selects the next node.

State is a `TypedDict` annotated with reducer functions. The most important built-in
reducer is `add_messages` from `langgraph.graph.message`: instead of replacing the
`messages` list, it appends new messages while deduplicating by `id`. Custom reducers
follow the same pattern — they are plain Python functions `(left, right) -> merged`.

Persistence is handled by `AsyncPostgresSaver`. When a graph is compiled with a
checkpointer, every node invocation is checkpointed in PostgreSQL. If the process
restarts, `ainvoke` with the same `thread_id` resumes from the last saved state. This
gives the Slack bot durable per-thread conversation memory across server restarts at no
extra application code cost.

`create_react_agent` from `langgraph.prebuilt` compiles a ReAct subgraph in one call. It
implements the Thought-Action-Observation loop: the LLM generates a tool call, the tool
runs, the result is appended as a `ToolMessage`, and the LLM decides whether to call
another tool or produce a final answer. The `state_schema` parameter tells
`create_react_agent` to use your custom `AgentState` instead of the default minimal
state, which is required when tools need to read or write fields beyond `messages`.

`astream_events` (v2 API) is the recommended way to stream incremental output from an
agent graph. It emits typed events (`on_chat_model_stream`, `on_tool_start`,
`on_tool_end`, etc.) so callers can forward partial tokens to Slack without waiting for
the full response.

### Project examples

`app/infrastructure/graph/state.py` defines `AgentState`. The `messages` field uses the
built-in `add_messages` reducer (line 31). Two custom reducers are defined in the same
file: `file_reducer` (line 21) merges two `dict[str, str]` file stores with right-side
keys winning, and `agent_outputs_reducer` (line 12) does the same for structured outputs
from specialist nodes. Both follow the `(left, right) -> merged` contract LangGraph
requires.

`app/infrastructure/graph/graph.py` `_build()` (line 798) is the graph assembly
function. It creates a `StateGraph(AgentState)`, registers all nodes with
`workflow.add_node`, connects them with `add_edge` and `add_conditional_edges`, and
compiles with the `AsyncPostgresSaver` checkpointer. The checkpointer is initialized in
`init_checkpointer()` (line 785) using `AsyncConnectionPool` for async PostgreSQL access.

### Official docs

<https://langchain-ai.github.io/langgraph/>

---

## 2. Multi-Agent Patterns

### Concepts

A multi-agent system splits the problem into specialist agents, each with a focused
system prompt and a restricted set of tools. A supervisor routes incoming requests to the
right specialist.

The ReAct loop (Reason + Act) is the core agent pattern: the LLM reasons about what
action to take, calls a tool, receives the result, and repeats until it has enough
information to answer. LangGraph's `create_react_agent` implements this loop with a
configurable `recursion_limit` that caps the maximum number of iterations.

Supervisor routing can be done with regex (zero API calls, deterministic) or with an LLM
(handles ambiguous multi-intent messages). Combining both in a two-stage approach is
more cost-efficient and resilient: regex handles the easy cases and the LLM handles
ambiguity.

Sub-agent delegation uses `create_task_tool`, which compiles a separate
`create_react_agent` at startup and exposes it as a tool. The parent agent calls the
`task` tool with a description and a `subagent_type` argument. The sub-agent receives a
clean isolated context (only the task description and any accumulated files), runs its
own ReAct loop, and returns its last AI message. This is the deep-agent pattern: a
parent agent decomposes work and delegates focused subtasks to specialist sub-agents.

Parallel fan-out runs multiple agents concurrently with `asyncio.gather`. Agents whose
outputs do not depend on each other can run in parallel and have their messages merged
afterwards. Agents that depend on an earlier agent's verdict (for example, remediation
needs triage output) must run sequentially.

The `agent_queue` and `parallel_queue` fields in state implement the dispatch mechanism.
The router fills these queues with agent names; `drain_queue_node` pops from them after
each specialist finishes.

### Project examples

Two-stage routing is in `graph.py` `router_node` (line 305). Stage 1 counts keyword
pattern matches (lines 321-328); if exactly one category matches, regex is used directly
(line 329). If two or more categories match, `SupervisorRouter.route()` is called (line
361). `_classify_intent` (line 125) handles affirmations by scanning backward through
message history.

`app/infrastructure/graph/sub_agents.py` `create_task_tool` (line 33) compiles a
sub-agent for each spec and wraps them in a `@tool`-decorated async function. The tool
reads `runtime.state` (line 107) to obtain accumulated files and the original human
message, invokes the sub-agent with isolated context (line 123), and returns a `Command`
that merges the sub-agent's files and response back into parent state (line 150).

`drain_queue_node` (line 443 in `graph.py`) shows both parallel and sequential dispatch.
When `parallel_queue` is non-empty it runs a batch with `asyncio.gather` (line 481) and
merges messages (lines 483-489). When only `agent_queue` is present it pops the head and
injects prior agent outputs as a synthetic `HumanMessage` (line 529).

### Official docs

<https://langchain-ai.github.io/langgraph/concepts/multi_agent/>

---

## 3. Human-in-the-Loop (HITL)

### Concepts

Human-in-the-loop is the pattern of pausing an agent graph mid-execution to ask a human
for confirmation before proceeding with a destructive or irreversible action. LangGraph
implements this with `interrupt()` from `langgraph.types`.

When `interrupt(payload)` is called inside a node or tool, LangGraph raises
`NodeInterrupt`. The graph stops at that exact point, serializes the full state (including
the interrupt payload) into the checkpointer, and raises `GraphInterrupt` to the caller.
The caller (here the Slack event handler) catches this exception, extracts the message
from the payload, and sends a Vietnamese confirmation prompt to the user.

When the user replies, the Slack handler calls `graph.ainvoke(Command(resume=True),
config=config)` with the same `thread_id`. LangGraph restores the saved state from the
checkpointer and resumes execution from the statement immediately after the `interrupt()`
call. This means the destructive operation (opening a GitHub pull request) runs only
after explicit user confirmation.

Not all write operations use `interrupt()`. `approve_finding` and `revoke_finding` use a
minimum-character-length requirement on the reason field (20 characters) as their
confirmation signal. This is simpler and more natural for audit-trail workflows: the
reason itself serves as both the confirmation and the stored record, so a graph interrupt
would add friction without adding safety.

### Project examples

`app/infrastructure/graph/hitl.py` `request_confirmation()` (line 34) calls
`interrupt()` with a structured payload that includes the tool name, a summary, and a
Vietnamese prompt string. `is_confirmation()` (line 61) normalizes the user's reply by
stripping NFC Unicode, zero-width characters that Slack embeds invisibly, and Slack
markdown formatting characters before matching against the bilingual confirmation regex.

`DESTRUCTIVE_TOOLS` (line 19) lists the three tools that require confirmation:
`create_fix_pr`, `approve_finding`, and `revoke_finding`. Only `create_fix_pr` uses
`interrupt()`; the other two use the reason-length approach.

### Official docs

<https://langchain-ai.github.io/langgraph/concepts/human_in_the_loop/>

---

## 4. Memory Architecture

### Concepts

AI agents need several distinct types of memory with different scopes, lifetimes, and
retrieval patterns. This project uses four tiers.

**Short-term memory — LangGraph checkpointer per thread**

`AsyncPostgresSaver` persists the full `messages` list for each `thread_id`. Every
`ainvoke` call loads the previous state and appends new messages through the
`add_messages` reducer. This gives the agent an unbroken conversation history within a
Slack thread. The limitation is unbounded growth: very long threads eventually exceed the
LLM's context window. `trim_context_node` in `graph.py` (line 267) runs before the
router on every turn. It calls `trim_messages` with `strategy="last"` to keep the most
recent `agent_max_messages` (default 40) messages and prepends a `SystemMessage` note
informing the agent that older context was dropped.

**Episodic memory — cross-session recall via `SqlAlchemyMemoryRepository`**

Decision facts from past conversations are stored in the `agent_memories` table keyed by
a string key and a `user_id`. `memory_load_node` (line 537 in `graph.py`) extracts
structured identifiers (CVE numbers, CWE IDs, semgrep rule IDs, finding references) from
the current user message with a regex, then queries the repository for matching facts.
The results are stored in `loaded_memories` so any downstream specialist can see
historical decisions without replaying old message history.

`memory_save_node` (line 584) extracts triage verdicts and approval events from the last
AI message using regex and persists them. For example, if the agent wrote "Finding #5
has verdict: false_positive" in its reply, a row is written with key
`finding:5:verdict`. When finding #5 appears again in a future thread, the stored
verdict is injected as context.

**Cross-thread planning state — todos and files index**

The deep-agent pattern tracks work in a `todos` list and a virtual `files` dict in
`AgentState`. These are transient within a single thread, but `memory_save_node` persists
them under the key `planning:todos:{user_id}` so they survive across threads.
`memory_load_node` restores them into state at the start of a new thread (line 561) if
the current thread has no todos yet.

**In-state memory — todos and virtual filesystem**

`AgentState` carries a `todos` field (`list[Todo]`) and a `files` field
(`dict[str, str]`). Both are used by the deep-agent tools (`write_todos`, `read_todos`,
`ls_files`, `read_file`, `write_file` in `context_tools.py`). The `file_reducer` ensures
that files written by a sub-agent are merged back into the parent state without
overwriting unrelated files.

### Official docs

LangGraph memory: <https://langchain-ai.github.io/langgraph/concepts/memory/>
pgvector: <https://github.com/pgvector/pgvector>

---

## 5. LLM Provider Management

### Concepts

A production system should not hard-code a single LLM provider. Providers have different
strengths, pricing tiers, rate limits, and availability. A multi-provider manager
abstracts the provider behind a common interface and adds resilience through automatic
failover.

The registry pattern maps provider names to module paths. Each module exposes a
`get_model(temperature)` function that returns a `BaseChatModel`. The manager lazy-loads
providers on demand with `importlib.import_module`. A missing API key raises `ValueError`
inside the provider module, which the manager catches and treats as "not configured"
rather than a fatal error.

Auto-discovery iterates the registry in priority order and calls `set_provider` on each
until one succeeds. This means the app starts even if only one of the eleven registered
providers has an API key set.

Exponential backoff retries the active provider up to `_RETRY_COUNT` (3) times. The wait
time doubles each attempt (`_RETRY_BACKOFF ** attempt`). Rate-limit errors (HTTP 429,
`ResourceExhausted`, `RateLimitError`) are detected by `_is_rate_limit` (line 53 in
`manager.py`) and get a much longer wait (60 seconds per attempt) to allow the provider's
quota window to reset.

After the retry budget is exhausted on the active provider, the manager fails over first
to already-loaded providers (to avoid re-initializing a provider), and then to unloaded
providers in registry order.

### Project examples

`app/infrastructure/llm/manager.py` contains the full implementation. `_REGISTRY` (line
26) lists eleven providers. `_is_rate_limit()` (line 53) checks both `str(exc)` and
`type(exc).__name__` to cover different providers' error representations. The three-stage
failover chain is in `generate()`: active provider with retries (line 186), loaded
providers (line 220), unloaded providers (line 241).

The module-level singleton `get_manager()` (line 281) reads `settings.llm_provider` to
pre-select the configured provider on first call. This is used by
`app/infrastructure/llm/factory.py` to expose `get_llm()` to graph wiring.

### Official docs for the tenacity retry pattern

<https://tenacity.readthedocs.io/>

---

## 6. Embeddings and Vector Search

### Concepts

Vector search lets the system find semantically similar findings even when they share no
exact keywords. Each finding is represented as a dense vector (embedding) produced by a
text embedding model. Similarity is measured by cosine distance: vectors pointing in
similar directions in the high-dimensional space correspond to semantically similar text.
Cosine similarity is preferred over Euclidean (L2) distance for text embeddings because
it is invariant to vector magnitude and focuses on the angle between vectors, which
captures semantic direction rather than scale.

`pgvector` is a PostgreSQL extension that adds a native `VECTOR(n)` column type and
supports cosine distance queries with the `<=>` operator directly in SQL. Storing
embeddings in PostgreSQL eliminates the need for a separate vector database, keeping the
infrastructure simple.

Hybrid search combines dense vector similarity with lexical ILIKE queries. This improves
recall on short structured fields like rule IDs (e.g. `semgrep.lang.security.audit`)
that embedding models may not distinguish well but which match exactly under lexical
comparison.

`LexicalFindingRetriever` is the default when no embedding provider is configured. It
scores candidates using a weighted sum of field matches: +3 for the same `rule_id`, +2
for the same CWE, +1 for the same OWASP category, +1 for the same top-level directory,
and a Jaccard similarity on message tokens multiplied by 2. This runs entirely in Python
with no network calls and is 100% unit-testable.

`PgVectorFindingRetriever` uses the stored embedding column with cosine distance. It
falls back to `LexicalFindingRetriever` on any error, so the system degrades gracefully
if the embedding provider is unavailable.

### Project examples

`app/infrastructure/embeddings/embedding_gateway.py` wraps
`langchain_openai.OpenAIEmbeddings` with a custom `base_url` to support Jina (default),
OpenAI, and Gemini behind the same OpenAI-compatible interface.

`app/infrastructure/repositories/finding_retriever.py` contains both retriever
implementations. `LexicalFindingRetriever.score_similarity()` is a pure function.
`PgVectorFindingRetriever` issues an async query using the `<=>` operator and considers
only findings that have a resolution signal: `status IN (approved, revoked)` or a
non-null `ai_triage_verdict`.

`app/infrastructure/repositories/memory_repository.py` uses the same pgvector pattern
for episodic memory search: it embeds the query string and queries the `agent_memories`
table with cosine distance to find relevant memories across sessions.

### Official docs

<https://python.langchain.com/docs/integrations/vectorstores/pgvector/>

---

## 7. Clean Architecture for AI Agents

### Concepts

Clean Architecture organizes code into concentric layers with a strict dependency rule:
outer layers depend on inner layers, never the reverse. For an AI agent project this
means business logic is written without any knowledge of LangGraph, LangChain, Slack, or
SQLAlchemy.

The four layers in this project are:

**Domain layer** (`app/domain/`) contains ORM entity models, value objects (enums for
severity, status), and domain exceptions. The only framework import allowed is
SQLAlchemy's `DeclarativeBase` in `base.py`. No LangChain, no httpx, no LLM code.

**Application layer** (`app/application/`) contains use cases and DTOs. A use case
accepts concrete repository classes as constructor arguments (injected from the outside)
and communicates with external services (LLM, embedding, GitHub API) through abstract
port interfaces defined in `application/ports/ports.py`. Use cases never open database
sessions or call LLM providers directly; they call repositories and gateways. Return
types are always DTOs, never ORM entities.

**Infrastructure layer** (`app/infrastructure/`) implements ports: concrete repository
classes in `infrastructure/repositories/`, LLM provider wrappers in
`infrastructure/llm/providers/`, LangGraph graph wiring in `infrastructure/graph/`, Slack
handlers wired to use cases in `interfaces/slack/`. The `infrastructure/graph/tools.py`
file is the sole bridge between LangGraph and business logic: every `@tool` function
calls a use case, never a raw database query or LLM client.

**Interfaces layer** (`app/interfaces/`) handles delivery: receive request, validate DTO,
call use case, return response DTO. No business logic, no direct DB access.

The repository pattern uses Python duck typing. There are no abstract repository base
classes. Concrete repository classes (e.g. `SqlAlchemyFindingRepository`) are injected
directly into use case constructors. Gateway ports (`LLMGateway`, `EmbeddingGateway`,
`WebResearchGateway`) retain ABCs because providers are swappable at runtime.

### Project structure reference

`.claude/rules/ai-agent-architecture.md` is the authoritative architecture document for
this project. It describes the folder tree, the dependency rule diagram, the
port/adapter pattern, and an explicit table of "where to put X".

### Official docs

<https://langchain-ai.github.io/langgraph/concepts/application_structure/>

---

## 8. Guardrails

### Concepts

An LLM-based system faces threats that a traditional web application does not: prompt
injection (malicious content in user input or in ingested data that tries to override the
system prompt), PII or secrets leaking into the LLM context, and unvalidated inputs
reaching the database. Layered guardrails apply defense in depth so a bypass at one layer
is caught at the next.

This project uses four layers:

**Layer 1 — Webhook token authentication** (`interfaces/api/webhook.py`): the
`/webhook/pipeline-complete` endpoint checks the `X-Webhook-Token` header against
`CI_WEBHOOK_TOKEN` from settings. The `/webhook/github` endpoint verifies HMAC-SHA256
using the GitHub secret. No processing happens before authentication passes.

**Layer 2 — Pydantic schema validation** (FastAPI edge): all request bodies are declared
as Pydantic models. FastAPI validates types, required fields, and field constraints before
the handler runs. Malformed or missing data is rejected with a 422 response before any
business logic.

**Layer 3 — PII and secret scrubbing** (`app/shared/guardrails.py`
`ScrubbingService`, line 25): applied in the ingest pipeline after parsing and before
storing to the database and before passing data to the LLM. Email addresses are replaced
with `[EMAIL_SCRUBBED]`, IPv4 addresses with `[IP_SCRUBBED]`, and lines containing
secrets detected by the `detect-secrets` library with `[SECRET_SCRUBBED]`. The
`detect-secrets` step is optional: if the library is not installed, the scrubber logs a
debug message and skips it, so the app runs in environments without the library.

**Layer 4 — Prompt injection detection** (`app/shared/guardrails.py`
`InjectionGuardrail`, line 103): applied to every Slack message before it enters the
LangGraph graph. Eight regex patterns match common injection phrases such as "ignore all
previous instructions", "forget your instructions", "jailbreak", and "DAN mode". A
2000-character limit truncates abnormally long inputs. `sanitize()` strips control
characters. If `check()` returns `is_safe=False`, the message is rejected before the
graph is invoked.

### Project examples

`app/shared/guardrails.py` contains both Layer 3 (`ScrubbingService`, line 25) and Layer
4 (`InjectionGuardrail`, line 103). `_INJECTION_PATTERNS` (line 91) lists all eight
compiled regex patterns. `_CONTROL_CHARS_RE` (line 22) strips control characters from
sanitized input.

### Official OWASP LLM reference

<https://owasp.org/www-project-top-10-for-large-language-model-applications/>

---

## 9. ToolRuntime and RunContext

### Concepts

When a LangGraph tool runs, it needs access to request-scoped data: who the user is,
which Slack channel and thread this is happening in, and what the tool call ID is (needed
to build a `ToolMessage` response). Passing this data as LLM-supplied arguments is
wrong: it would make the user identity injectable from user text, which is a security
flaw.

LangGraph 1.x solves this with `ToolRuntime`. When a tool is declared with a parameter
annotated as `runtime: ToolRuntime`, LangGraph injects the runtime object
automatically at call time without the LLM providing it. `ToolRuntime` exposes three
important attributes:

- `runtime.state`: the current graph state (a dict); used to read `todos`, `files`, or
  other state fields inside a tool.
- `runtime.tool_call_id`: the ID of the current tool call; required when constructing a
  `ToolMessage` to return.
- `runtime.config`: the `RunnableConfig` that was passed to `graph.ainvoke()`; this is
  where per-request context (user ID, thread ID, channel ID) is stored.

`RunContext` is a project-level typed wrapper around the `config["configurable"]` dict.
`make_config()` builds a `RunnableConfig` from four fields at the Slack handler call site.
`get_run_context(config)` extracts those fields anywhere downstream — in graph nodes, in
tools, in sub-agent delegation code — without ad-hoc dict lookups.

This pattern is important for security: `user_id` is set exactly once by the Slack event
handler (which knows the authenticated Slack user ID from the event payload). No LLM
output can change it. Every write operation (approve, revoke, create PR) reads the user
identity from `get_run_context(config)`, not from LLM arguments.

### Project examples

`app/shared/run_context.py` defines `RunContext` (line 14), `get_run_context()` (line
21), and `make_config()` (line 32). The `make_config()` call in the Slack event handler
passes the authenticated Slack `user_id`, `channel_id`, and `thread_ts`.

`app/infrastructure/graph/sub_agents.py` `task()` tool (line 82) declares
`runtime: ToolRuntime` as a parameter (line 86). It reads `runtime.state` (line 107) to
access accumulated files, reads `runtime.config` and calls `get_run_context()` (line
102) to log the authenticated user, and uses `runtime.tool_call_id` (line 154) to
construct the returned `ToolMessage`.

### Official docs

<https://langchain-ai.github.io/langgraph/concepts/tool_calling/>

---
 Here is the full picture:

  ---
  Agent Harnesses

  Functional:

- ReAct loops — 6 specialist subgraphs (triage, analysis, data_analysis, remediation, audit, pentest) compiled via create_react_agent
- Supervisor routing — regex fast-path + LLM fallback (SupervisorRouter), builds ordered agent_queue
- Sub-agent delegation — create_task_tool factory in sub_agents.py, cve-researcher wired into triage
- HITL — LangGraph interrupt() / Command(resume=True) fully round-tripped via Slack
- Reflection / self-critique — reflection_node checks length, keyword signals, and LLM rubric per specialist; 1 retry
- Memory nodes — memory_load_node and memory_save_node as explicit graph nodes
- Context trimming — trim_context_node bounds history before every routing pass

  Missing:

- No explicit planning node (plan → execute → verify loop as a graph cycle)
- drain_queue inter-agent handoff is not generalized — only the triage → remediation pair passes structured context (triage_handoff)
- Parallel agent fan-out does not exist; the queue is strictly sequential

  ---
  Agent Frameworks (LangGraph)

  Functional:

- Full StateGraph with 11 nodes, conditional edges (6-way from router, 7-way from reflection)
- AgentState TypedDict with add_messages reducer, file_reducer, RemainingSteps
- AsyncPostgresSaver checkpointer (psycopg3) scoped by thread_id
- astream_events(v2) + ainterleave_events yielding token deltas and tool-start events
- ToolRuntime from langgraph.prebuilt used in context tools and task tool
- RunContext / make_config for config injection

  Partial:

- subagents.yaml + skill_loader.py exist but load_subagents_config() is never called at runtime — the YAML is documentation only, not the actual wiring source
- agents/supervisor/ has only SKILL.md; real logic lives in supervisor.py only

  Missing:

- No parallel node fan-out (all dispatch is sequential)
- No LangGraph Studio / debug tooling

  ---
  Agent Runtime

  Functional:

- Guardrails: 4 layers (HMAC, Pydantic, PII/secret scrub, prompt injection regex) applied before every graph invocation
- LLM: LLMManager with 11 providers, auto-discovery, exponential-backoff retry, failover chain
- Embeddings: OpenAICompatEmbeddingGateway (jina, openai, gemini)
- Vector stores: PgVectorFindingRetriever + HybridFindingRetriever (RRF), PgVectorCveGateway for CVEs
- Episodic memory: SqlAlchemyMemoryRepository (PostgreSQL agent_memories table), called every turn
- Short-term memory: implicit via LangGraph checkpointer message accumulation + trim_context_node
- Virtual filesystem + TODO list in-state, persisted via checkpointer within a thread

  Partial / Gap:

- Episodic memory search is ILIKE substring only — the embedding infrastructure is not connected to the agent_memories table, so recall is limited to exact CVE/finding
  pattern matches
- Rate-limit retry (Gemini 429) is hard-coded inline, not generalized to LLMManager

  Missing entirely:

- No long-term memory with vector-indexed semantic recall
- No semantic memory backend (knowledge graph, agent-learning store)
- No cross-thread planning memory (todos are in-state only, lost when a new thread starts)
- ToolRuntime in context tools cannot read user_id/thread_id — identity context is not injected into those tool calls

  ---
  Summary verdict

  Your project covers all three categories with a solid implementation. The core harness, framework, and runtime are all present and wired end-to-end. The main gaps are:

  1. Episodic memory recall — search is keyword-only, not vector-similarity
  2. Sequential-only agent dispatch — no parallel fan-out for independent specialists
  3. subagents.yaml is dead config — the skill loader declaration is not the runtime source
  4. Cross-thread planning state — todos/files do not survive to a new thread

## 10. Recommended Learning Path

Work through these resources in order. Each builds on the previous.

1. **LangGraph quickstart tutorial** (estimated 2 hours)
   Build a minimal ReAct agent with `create_react_agent`, a checkpointer, and two tools.
   This establishes the core loop and state persistence pattern.
   <https://langchain-ai.github.io/langgraph/tutorials/introduction/>

2. **LangGraph multi-agent tutorial** (estimated 3 hours)
   Add a supervisor node that routes between two specialist agents. Understand how
   `StateGraph`, `add_conditional_edges`, and multi-step agent queues work.
   <https://langchain-ai.github.io/langgraph/tutorials/multi_agent/multi-agent-collaboration/>

3. **LangGraph HITL concepts** (estimated 1 hour)
   Read the official concepts page, then the interrupts how-to. Understand the
   `interrupt()` / `Command(resume=True)` lifecycle and how state is persisted between
   pause and resume.
   <https://langchain-ai.github.io/langgraph/concepts/human_in_the_loop/>

4. **LangGraph memory concepts** (estimated 2 hours)
   Read the memory concepts page, then the cross-thread memory how-to. Understand the
   difference between in-thread checkpointing and cross-thread stores.
   <https://langchain-ai.github.io/langgraph/concepts/memory/>

5. **Clean Architecture for Python** (estimated 4 hours)
   Read Robert Martin's original Clean Architecture book chapters 1-5 and 17-22, or
   the shorter article "A Pythonic Application of Hexagonal Architecture" (search for it
   on the web). Then read `.claude/rules/ai-agent-architecture.md` in this project and
   map each principle to a folder.
   <https://langchain-ai.github.io/langgraph/concepts/application_structure/>

6. **pgvector README and cosine distance** (estimated 1 hour)
   Read the pgvector README to understand the `<=>` operator, index types (HNSW vs
   IVFFlat), and when to use cosine vs L2 vs inner product distance. Understand why
   normalized text embeddings make cosine and inner product equivalent.
   <https://github.com/pgvector/pgvector>

7. **tenacity retry library** (estimated 30 minutes)
   Read the tenacity quickstart to understand `@retry`, `stop_after_attempt`,
   `wait_exponential`, and `retry_if_exception_type`. Then compare with the manual retry
   loop in `manager.py` `generate()` which adds rate-limit-aware wait times that tenacity
   would also support.
   <https://tenacity.readthedocs.io/>

8. **OWASP LLM Top 10** (estimated 2 hours)
   Read all ten entries. Pay special attention to LLM01 (prompt injection), LLM02
   (insecure output handling), and LLM06 (sensitive information disclosure). Map each
   risk to the corresponding layer in `app/shared/guardrails.py`.
   <https://owasp.org/www-project-top-10-for-large-language-model-applications/>

9. **Read `graph.py` and `state.py` in this project end to end** (estimated 2 hours)
   Start with `state.py` to understand `AgentState` and its reducers. Then read `graph.py`
   top to bottom: regex patterns, `_classify_intent`, specialist subgraph construction,
   node functions, and the `_build()` assembly. Pay attention to how `_call_subgraph` and
   `_call_deep_subgraph` differ and why each specialist uses one or the other.
   Files: `app/infrastructure/graph/state.py`,
   `app/infrastructure/graph/graph.py`

10. **Read `sub_agents.py`, `context_tools.py`, and `hitl.py`** (estimated 1.5 hours)
    `sub_agents.py` shows the full deep-agent delegation pattern: how `create_task_tool`
    compiles sub-agents, injects context from parent state, and merges results back.
    `context_tools.py` shows how `InjectedState` and `ToolRuntime` are used to read and
    write `todos` and `files` directly in state from inside a tool. `hitl.py` shows how
    `interrupt()` and `is_confirmation()` work together to implement the safe confirmation
    flow.
    Files: `app/infrastructure/graph/sub_agents.py`,
    `app/infrastructure/tools/agent/context_tools.py`,
    `app/infrastructure/graph/hitl.py`
