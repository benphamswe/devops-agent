# Task 3: Subagents YAML Wiring

## Problem
The list of agents declared in `subagents.yaml` and the set of agent directories under `app/infrastructure/agents/` could drift silently. An agent could be declared in the YAML but missing its `tools.py` or `SKILL.md`, or a directory could exist without a corresponding YAML entry, and the application would only fail at runtime when the graph tried to load those files. There was no startup check to surface these inconsistencies early.

## Solution
A `validate_agent_manifest()` function was added to `skill_loader.py`. It reads `subagents.yaml`, iterates every declared agent name, and checks for the presence of both `agents/<name>/tools.py` and `agents/<name>/SKILL.md`. Any missing file produces a warning string. The function returns the full list of warning strings (empty list means the manifest is clean). `init_graph()` calls `validate_agent_manifest()` at startup and logs each warning so operators see manifest drift before it causes a runtime error.

## Files Changed
- `app/infrastructure/graph/skill_loader.py` — added `validate_agent_manifest()` function; handles both the nested `{"agents": {...}}` and the flat `{name: spec}` YAML shapes
- `app/infrastructure/graph/graph.py` — `init_graph()` calls `validate_agent_manifest()` and logs each warning as well as a summary count
- `app/infrastructure/agents/subagents.yaml` — unchanged structure; used as the source of truth for declared agents

## How It Works

```
init_graph()
  -> validate_agent_manifest()
       -> load_subagents_config()          # parses subagents.yaml
       -> config = raw.get("agents", raw)  # normalize nested/flat YAML
       -> for name, spec in config.items():
            if not (agents_dir / name / "tools.py").exists():
                warnings.append(...)
            if not (agents_dir / name / "SKILL.md").exists():
                warnings.append(...)
       -> return warnings
  -> for w in warnings: logger.warning(w)
  -> if warnings: logger.warning("%d issue(s) found", len(warnings))
```

The function does not raise on manifest drift — it returns warnings so the graph can still start (useful when adding a new agent incrementally). Callers decide whether to treat warnings as fatal.

## Tests
`tests/test_agent_manifest.py`:
- `TestValidateAgentManifestNoWarnings.test_returns_list` — verifies the function returns a list type against the real filesystem; skips if files are not accessible
- `TestValidateAgentManifestNoWarnings.test_no_warnings_for_real_agents_dir` — verifies no warnings exist for the current committed agents directory
- `TestValidateAgentManifestDetectsMissingTools.test_detects_missing_tools_py` — injects a `tmp_path` agents directory with a `SKILL.md`-only agent and asserts a `tools.py` warning is produced
- `TestValidateAgentManifestDetectsMissingTools.test_detects_missing_skill_md` — injects a `tmp_path` agents directory with a `tools.py`-only agent and asserts a `SKILL.md` warning is produced
- `TestValidateAgentManifestDetectsMissingTools.test_no_warnings_when_both_files_present` — verifies a fully specified agent directory produces no warnings

## References
- Python `importlib.util.spec_from_file_location`: https://docs.python.org/3/library/importlib.html#importlib.util.spec_from_file_location
- PyYAML safe_load: https://pyyaml.org/wiki/PyYAMLDocumentation
- LangGraph agent definitions pattern: https://langchain-ai.github.io/langgraph/concepts/multi_agent/
