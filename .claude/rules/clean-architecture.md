# Clean Architecture (mandatory for new code)

All new code follows Clean Architecture. The one rule that matters:

> **Dependencies point inward.** Inner layers know nothing about outer layers; frameworks sit at the edge.

Pragmatic flavor for this repo: the **SQLAlchemy ORM models ARE the domain entities** (no
separate framework-free domain layer), **persistence is wrapped in repositories**, and
**boundaries use Pydantic DTOs**.

## Layers

| Layer | Responsibility | Lives in (target) | May import |
|---|---|---|---|
| 1. Entities | ORM models = domain types + invariants. ORM coupling accepted. | `src/models/entities.py` | ORM base (`core/db`) only |
| 2. Application (Use Cases) | Orchestrate entities via repository/gateway **ports**. | `src/usecases/` (new), partly `src/services/` today | entities + port interfaces + DTOs |
| 3. Interface Adapters | Controllers, presenters, **repository/gateway implementations**. | `src/api/`, `src/slack/`, `src/agent/`, `src/llm/`, `src/repositories/` (new), `src/services/github_client.py` | application + entities + DTOs |
| 4. Frameworks & Drivers | FastAPI, SQLAlchemy engine/session, LangGraph, Slack SDK, config. | `src/core/`, `src/main.py` | (edge — wires everything) |

## Rules for new work

- **Business rules go inward**, never in a route handler, Slack handler, or agent tool —
  those are delivery and stay thin (parse input, call a use case, format output).
- **Entities = ORM models**, used directly *inside* application/repository. They may import the ORM `Base`.
- **Cross boundaries with DTOs, not ORM entities.** Never leak an ORM entity to an API
  response, Slack/agent output, or a use-case input. Define Pydantic **DTOs** in `src/dto/`:
  - API: request DTO in → use case → result DTO out (FastAPI `response_model`).
  - Use cases: take an input/command DTO, return a result DTO (not an ORM object).
  - Repositories: take/return entities; the use case maps entity to/from DTO.
  A DTO mirroring an entity is intentional — it decouples the storage shape from the wire/UX shape.
- **Data access goes through a repository.** A use case depends on a repository *interface*
  (e.g. `FindingRepository`) and never opens a `Session` or writes ORM queries itself. The
  concrete repository (layer 3) holds the session + queries. Same for other external I/O
  (`GitHubGateway`, `LLMGateway`): interface in application, impl in adapters.
- **Repositories own the queries.** All `select/insert/update` for an entity live in its repository.

## Where do I put X?

| Adding... | Put it... |
|---|---|
| A business rule / workflow | a use case in `src/usecases/` |
| A domain concept | an ORM entity in `src/models/entities.py` |
| A request/response or use-case input/output shape | a Pydantic DTO in `src/dto/` |
| Data access / a query | a repository in `src/repositories/` |
| An HTTP endpoint | thin controller in `src/api/` → use case |
| A Slack command/event | thin handler in `src/slack/` → use case |
| An agent tool | `src/agent/lc_tools.py` wrapper → use case (not raw DB/HTTP) |
| An LLM provider | `src/llm/providers/<name>.py` + one line in `src/llm/factory.py` |
| An external integration (GitHub, etc.) | gateway port in application; impl in adapters |
| A DB schema change | `src/models/entities.py` + `alembic revision` |

## Existing code is grandfathered

Most current services (e.g. `src/services/processor.py`) open `AsyncSessionLocal` and run
ORM queries inline. **Do not rewrite working code wholesale.** Apply the repository +
use-case + DTO pattern to new features, and to code you are already editing when the change
is local and low-risk. If doing it "cleanly" would touch many files, stop and flag the
trade-off instead of a silent big refactor.
