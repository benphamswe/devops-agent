# Testing Rules

## Hard requirement

Every feature or non-trivial change MUST ship with unit tests in the same commit.
Do not report a task as done until `python -m pytest tests/ --ignore=tests/evals` passes.

## What test to write

| What you added | Test type | Location |
|---|---|---|
| Domain logic, normalization, pure functions | Unit | `tests/` |
| Use case (injected fake ports, no I/O) | Unit async | `tests/test_<feature>.py` |
| Infrastructure adapter (real LLM/DB/HTTP) | Integration | `tests/integration/` — mark `@pytest.mark.real_llm` |
| Agent prompt quality, tool selection | Eval | `tests/evals/` |

## Mandatory coverage per feature

For every new use case or adapter, tests MUST cover at minimum:

1. **Golden path** — correct input produces expected output.
2. **Failure path** — gateway/LLM raises, returns empty, or is unavailable.
3. **Edge cases** — blank input, None fields, invalid LLM JSON response.
4. **Invariants** — e.g. triage never writes `status`/`approved_by`, advisory-only fields only.

## Rules

- **Fake the ports, not the internals.** Write `FakeRepo`, `FakeLLM`, `FakeGateway` classes.
  Never use `unittest.mock.patch` on internal methods — that couples tests to implementation.
- **No real I/O in unit tests.** No DB connections, no HTTP, no LLM API calls.
- **Async with `asyncio_mode = auto`.** Already set in `pytest.ini`. No `loop.run_until_complete`.
- **Integration/eval tests need explicit opt-in.** Gate with `@pytest.mark.real_llm` or env var
  checks. Never remove this gate — CI runs without keys.

## Run before marking done

```fish
# Syntax check all changed files first
python -m py_compile app/path/to/changed.py

# Unit tests — must all pass
python -m pytest tests/ --ignore=tests/evals -v

# Targeted run for the feature you just built
python -m pytest tests/test_<feature>.py -v
```
