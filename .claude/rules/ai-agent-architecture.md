# AI Agent Project Architecture

Domain-first Clean Architecture for AI agent projects using Python, LangGraph, and
DeepAgents. Framework choice (LangGraph, DeepAgents, OpenAI SDK) is an implementation
detail — business logic is framework-agnostic.

## Folder Overview

```
ai-agent/
│
├── app/
│   ├── domain/
│   ├── application/
│   ├── infrastructure/
│   ├── interfaces/
│   └── shared/
│
├── agents/          # Multi-agent definitions (one folder per agent role)
├── skills/          # DeepAgents skill bundles (SKILL.md + prompt + tools)
├── configs/         # Environment configs (dev.yaml, prod.yaml)
├── tests/
│   ├── unit/        # domain/ and use_cases/ only, no framework deps
│   └── integration/
├── scripts/         # One-off ops scripts, DB seed, migrations
├── docs/
├── data/            # Raw inputs, datasets, fixtures
├── notebooks/       # Exploration only, never imported by app/
│
├── .env.example
├── pyproject.toml
├── langgraph.json
└── README.md
```

## 1. Domain Layer — `app/domain/`

No imports from LangChain, OpenAI, external HTTP clients, or database drivers.
SQLAlchemy ORM is allowed in `base.py` and `entities/` — entities ARE the domain model.

```
domain/
├── base.py              # DeclarativeBase — only file that imports SQLAlchemy
├── entities/            # One file per entity (ORM model = domain object)
│   └── <entity>.py      #   imports only domain/base.py
├── value_objects/       # Immutable types — Severity, Status enums, typed primitives
│   └── <concept>.py     #   pure Python, no ORM
├── services/            # Pure domain logic spanning multiple entities
│   ├── planner.py
│   ├── router.py
│   └── evaluator.py
└── exceptions/
    └── domain_errors.py
```

No abstract repository interfaces here. Python uses duck typing — concrete repository
classes live in `infrastructure/repositories/` and are injected directly. No ABC needed.

## 2. Application Layer — `app/application/`

Orchestrates use cases. Does not know about FastAPI, Slack, or LangGraph.

```
application/
├── use_cases/       # One file per business workflow
│   └── <feature>.py
├── workflows/       # Multi-step, stateful orchestrations (calls multiple use cases)
│   └── <workflow>.py
├── handlers/        # Event/command handlers (thin: validate -> dispatch to use case)
│   └── <event>.py
├── dto/             # Pydantic: input/output shapes crossing layer boundaries
│   └── <feature>.py
└── ports/           # Gateway interfaces: LLM, embedding, code-context, web-research
    └── ports.py     #   ABC for external services only (not for repositories)
```

Use cases accept concrete repository classes as constructor arguments (injected at the
`infrastructure/graph/tools.py` wiring point). Return DTOs, never ORM entities.
Gateway ports (LLM, embedding, web) remain as ABCs because providers are swappable.

## 3. Infrastructure Layer — `app/infrastructure/`

All framework and external service code lives here. Implements the interfaces defined
in domain/repositories/ and application/ports/.

```
infrastructure/
├── llm/                  # LLM provider implementations
│   ├── factory.py        #   creates provider instance from config
│   ├── manager.py        #   lifecycle, retry, fallback
│   └── providers/
│       ├── anthropic.py
│       ├── openai.py
│       ├── gemini.py
│       └── ...
├── embeddings/           # Embedding model implementations
│   └── embedding_service.py
├── vectorstores/         # Vector DB implementations (Chroma, Pinecone, pgvector)
│   └── chroma.py
├── databases/            # SQLAlchemy engine + session only
│   └── engine.py         #   imports Base from domain/base.py
├── repositories/         # Concrete repository classes (like Spring @Repository)
│   ├── finding_repository.py
│   ├── finding_retriever.py
│   └── memory_repository.py
├── memory/               # Agent memory implementations
│   ├── short_term.py     #   in-process or Redis
│   ├── long_term.py      #   DB-backed
│   ├── episodic.py
│   └── semantic.py       #   vector-backed
├── graph/                # LangGraph — state machine, nodes, routing
│   ├── state.py          #   AgentState TypedDict
│   ├── graph.py          #   StateGraph wiring
│   ├── supervisor.py     #   multi-agent router node (Managed Deep Agents)
│   ├── hitl.py           #   human-in-the-loop interrupt (Managed Deep Agents)
│   ├── reflection.py     #   self-critique node (Deep Agents)
│   └── tools.py          #   @tool wrappers — only entry point to use_cases
├── deepagents/           # DeepAgents-specific runtime (context, subagent, schedule)
│   ├── context.py
│   └── runner.py
├── tools/                # Executable tools (called by graph/tools.py)
│   └── <domain>/         #   e.g. pentest/, search/, github/, sql/
│       └── <module>.py
├── parsers/              # Ingest pipeline: normalize, enrich, scrub
│   ├── normalizer.py
│   ├── enricher.py
│   └── processor.py
├── integrations/         # Third-party service clients (GitHub, Jira, AWS, ...)
│   └── <service>.py
├── scheduler/            # Cron/polling jobs (e.g. GitHub poller)
│   └── poller.py
├── prompts/              # Prompt templates as .md files — never hardcoded in Python
│   ├── system/           #   Agent system prompts (one per agent role)
│   │   ├── triage.md
│   │   ├── researcher.md
│   │   └── supervisor.md
│   ├── user/             #   User-turn templates with {variables} for f-string rendering
│   │   ├── triage_request.md
│   │   └── summarize_finding.md
│   ├── tools/            #   Tool docstrings too long for Python source
│   │   ├── search_web.md
│   │   └── get_code_context.md
│   ├── planner/          #   Task decomposition / planning instructions
│   │   └── planner.md
│   └── evaluator/        #   Self-critique / reflection / scoring rubrics
│       └── review.md
└── logging/              # Structured logging setup
    └── setup.py
```

`graph/tools.py` is the sole bridge between LangGraph and business logic. Tools call
use cases — never raw DB queries, never LLM provider classes directly.

## 4. Interfaces Layer — `app/interfaces/`

Delivery only: parse input, call use case, format output. Zero business logic.

```
interfaces/
├── api/          # FastAPI routers
├── slack/        # Slack Socket Mode handlers (commands, events)
├── cli/          # Click/Typer CLI commands
├── websocket/    # WebSocket handlers
└── streamlit/    # Optional UI (exploration/demo)
```

Every handler in every interface follows: receive -> validate DTO -> call use case ->
return response DTO. No domain logic, no direct DB/LLM calls.

## 5. Shared — `app/shared/`

Cross-cutting code with no business logic and no framework coupling.

```
shared/
├── config.py        # pydantic-settings, reads .env — one Settings class
├── guardrails.py    # Input validation pipeline (PII scrub, injection check)
├── logger.py        # Logger factory
└── constants.py     # App-wide string constants
```

## 6. Agents — `agents/`

One folder per agent role. Each agent is a self-contained unit with its own prompt,
tools, and optional graph. Suitable for multi-agent systems.

```
agents/
├── orchestrator/    # Top-level coordinator
├── planner/         # Decomposes tasks into steps
├── researcher/      # Gathers information
├── coder/           # Generates/reviews code
├── reviewer/        # Quality checks
└── manager/         # Progress tracking
```

Each agent folder contains: `SKILL.md`, `tools.py`, `examples/`.

## 7. Skills — `skills/`

Reserved for future discrete sub-procedure skill bundles that agents invoke on demand
(e.g. a `deep_research` skill any agent can pick up mid-task). Currently empty.
Do NOT put specialist agent definitions here — those live in `agents/`.

## 8. Agent Definitions — `infrastructure/agents/`

One folder per specialist agent. Loaded at startup by `infrastructure/graph/skill_loader.py`.
Lives inside `infrastructure/` because it is framework-level wiring (LangGraph), not business logic.

```
infrastructure/
├── agents/
│   ├── subagents.yaml         # Declarative config: description + tool list per agent
│   └── <name>/
│       ├── SKILL.md           # Human-readable spec — YAML frontmatter (name, description, tools)
│       ├── tools.py           # TOOLS list — imports from infrastructure/graph/tools.py
│       └── examples/
│           └── 01_<topic>.md  # Few-shot conversation examples, appended to the system prompt
└── prompts/
    └── system/
        ├── agents.md          # Shared brand context prepended to every agent's system prompt
        ├── <name>.md          # LLM-facing system prompt per specialist (analysis, triage, …)
        └── supervisor.md      # System prompt for the LLM supervisor router
```

Both `agents/` and `prompts/system/` are siblings under `infrastructure/`. The path roots in
`skill_loader.py` are both `Path(__file__).parents[1] / ...` — one level up from `graph/`.

| What | Where | Loading |
|---|---|---|
| LLM system prompt (what the model reads) | `infrastructure/prompts/system/<name>.md` | Startup |
| Shared brand context | `infrastructure/prompts/system/agents.md` | Startup |
| Human-readable agent spec | `infrastructure/agents/<name>/SKILL.md` | Never (dev reference) |
| Tool set | `infrastructure/agents/<name>/tools.py` | Startup (graph wiring) |
| Few-shot examples | `infrastructure/agents/<name>/examples/` | Startup (appended to prompt) |

### How prompts are composed

`infrastructure/graph/skill_loader.py` provides:
- `build_agent_prompt(name)` — `agents.md` + `<name>.md` + `examples/*.md` (if present).
  Call this in `graph.py` to build each specialist's system prompt at startup.
- `load_system_prompt(name)` — just `infrastructure/prompts/system/<name>.md`, no shared prefix.
  Used by `supervisor.py` which does not use the shared brand context.
- `load_skill_tools(name)` — dynamically imports `agents/<name>/tools.py` and returns `TOOLS`.
  Call this in `graph.py` instead of hardcoding tool sets.
- `load_skill_meta(name)` — YAML frontmatter of `agents/<name>/SKILL.md` (introspection).
- `load_subagents_config()` — parsed `agents/subagents.yaml`.

Never hardcode agent system prompts as Python strings. Always load from `.md` files.

### subagents.yaml

The `tools` list documents which tools each agent uses. The actual runtime tool sets come
from `agents/<name>/tools.py`. Keep both in sync when adding or removing a tool — they live
in the same folder so the drift is easy to spot.

### Adding a new specialist agent

1. Add a block in `infrastructure/agents/subagents.yaml` (description + tools list).
2. Write `infrastructure/prompts/system/<name>.md` (LLM system prompt: role, workflow, constraints).
3. Write `infrastructure/agents/<name>/SKILL.md` (frontmatter + one-paragraph human spec).
4. Write `infrastructure/agents/<name>/tools.py` (import tools from `infrastructure/graph/tools.py`, define `TOOLS`).
5. Add `infrastructure/agents/<name>/examples/` with at least one example conversation.
6. Add node and edges in `infrastructure/graph/graph.py` — prompts and tools load automatically
   via `build_agent_prompt(name)` and `load_skill_tools(name)`.
7. Register the keyword pattern in the regex router (`_classify_intent`) in `graph.py`.
8. Add the agent name to `VALID_AGENTS` in `supervisor.py`.

## Dependency Rule

```
interfaces
    |
    v
application  ---------> infrastructure/repositories  (concrete repo, injected)
    |
    v
domain
    ^
    |
infrastructure  (engine imports domain/base; repositories import domain/entities)
```

- `domain/` imports: SQLAlchemy ORM only (base.py + entities); no frameworks
- `application/` imports: domain entities + dto + own ports; repositories injected
- `infrastructure/` imports: domain base/entities + application ports + frameworks
- `interfaces/` imports: application use cases + dto only
- `shared/` imports: pydantic-settings; no business logic

## Where to Put X

| Adding... | Put it in... |
|---|---|
| A business rule | `domain/services/` |
| A new entity / value object | `domain/entities/` or `domain/value_objects/` |
| A concrete repository class | `infrastructure/repositories/` |
| A business workflow | `application/use_cases/` |
| A multi-step stateful workflow | `application/workflows/` |
| An input/output shape | `application/dto/` |
| An external service interface | `application/ports/gateways.py` |
| LLM provider | `infrastructure/llm/providers/<name>.py` |
| Vector DB | `infrastructure/vectorstores/` |
| Memory implementation | `infrastructure/memory/` |
| LangGraph graph/nodes | `infrastructure/graph/` |
| DeepAgents runtime | `infrastructure/deepagents/` |
| A tool callable by the agent | `infrastructure/tools/<domain>/` |
| LangGraph tool wrapper | `infrastructure/graph/tools.py` -> use case |
| An agent system prompt | `infrastructure/prompts/system/<name>.md` — loaded via `build_agent_prompt(name)` |
| Shared agent context (language, emoji, constraints) | `infrastructure/prompts/system/agents.md` |
| A non-agent prompt template (planner, evaluator) | `infrastructure/prompts/<type>/` (as .md) |
| Agent human-readable spec + tool set + examples | `infrastructure/agents/<name>/` |
| A scheduler/poller | `infrastructure/scheduler/` |
| An HTTP controller | `interfaces/api/` |
| A Slack command/event | `interfaces/slack/` |
| A discrete sub-procedure skill (future) | `skills/<skill-name>/` |
| An agent role definition | `agents/<role>/` |
| Config / env | `app/shared/config.py` |
| Cross-cutting utility | `app/shared/` |

## Repository Pattern (Python, no ABC)

Python uses duck typing — no abstract base class needed for repositories.
Concrete repository classes live in `infrastructure/repositories/` and are injected
directly into use case constructors (like Spring's `@Repository` annotation).

- One class per entity: `SqlAlchemyFindingRepository`, `SqlAlchemyMemoryRepository`.
- Repositories own all queries. Every `select/insert/update` for an entity lives in its
  repository. Use cases never open a `Session` or write ORM queries inline.
- Gateway ports (LLMGateway, EmbeddingGateway, WebResearchGateway) keep ABC because
  providers are swappable without changing use cases.

## DTO and ORM Rules

- **ORM models are the domain entities.** `domain/entities/<entity>.py` imports only
  `domain/base.py`. No separate framework-free class needed.
- **Cross layer boundaries with DTOs, never ORM entities.** Never return an ORM object
  from a use case or expose it in an API/Slack response.
  - API: request DTO in -> use case -> result DTO out (`response_model`).
  - Use cases: accept input DTO, return result DTO. The repository maps entity <-> DTO.
- **Existing code is grandfathered.** Do not rewrite working code wholesale. Apply the
  pattern to new features and to code already being edited.

## Anti-Patterns to Avoid

- Prompts hardcoded as Python strings — use `infrastructure/prompts/*.md`
- ORM queries inside use cases — use repositories
- LLM calls inside use cases — use a gateway port interface
- Business logic inside route handlers or Slack handlers
- Framework imports (`langchain`, `openai`, `sqlalchemy`) inside `domain/`
- `os.environ` reads outside of `shared/config.py`
- Leaking ORM entities across layer boundaries (API response, Slack output, use-case return)
