"""
Load agent prompts and skill definitions from their respective directories.

Both directories live under app/infrastructure/ — siblings of graph/:

  app/infrastructure/prompts/system/   -- system prompts, loaded once at startup
    agents.md                          -- shared brand context prepended to every prompt
    <name>.md                          -- LLM-facing system prompt per specialist
  app/infrastructure/agents/<name>/    -- agent runtime definitions
    SKILL.md                           -- human-readable spec (YAML frontmatter + description)
    tools.py                           -- TOOLS list for this specialist
    examples/01_<topic>.md             -- few-shot examples appended to the prompt
  app/infrastructure/agents/subagents.yaml  -- declarative agent config

Usage:
  from app.infrastructure.graph.skill_loader import build_agent_prompt, load_skill_tools

  prompt = build_agent_prompt("triage")  # agents.md + triage.md + examples
  tools  = load_skill_tools("triage")    # TOOLS from agents/triage/tools.py
"""
from __future__ import annotations

import importlib.util
import logging
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)

# Both directories are siblings under app/infrastructure/ — one parent up from graph/
_PROMPTS_DIR = Path(__file__).parents[1] / "prompts" / "system"
_AGENTS_DIR  = Path(__file__).parents[1] / "agents"


def _strip_frontmatter(text: str) -> tuple[dict, str]:
    """Return (metadata_dict, body_string), stripping YAML frontmatter if present."""
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    try:
        meta = yaml.safe_load(parts[1]) or {}
    except yaml.YAMLError:
        logger.warning("skill_loader: invalid YAML frontmatter, treating as empty")
        meta = {}
    return meta, parts[2].strip()


# ---------------------------------------------------------------------------
# Prompt loaders  (infrastructure/prompts/system/ — startup, static)
# ---------------------------------------------------------------------------

def load_agents_md() -> str:
    """Return the shared brand context from infrastructure/prompts/system/agents.md."""
    return (_PROMPTS_DIR / "agents.md").read_text(encoding="utf-8").strip()


def load_system_prompt(name: str) -> str:
    """Return the LLM-facing system prompt from infrastructure/prompts/system/<name>.md."""
    return (_PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8").strip()


# ---------------------------------------------------------------------------
# Agent definition loaders  (agents/ — runtime)
# ---------------------------------------------------------------------------

def load_skill_meta(name: str) -> dict:
    """Return the YAML frontmatter dict of agents/<name>/SKILL.md."""
    text = (_AGENTS_DIR / name / "SKILL.md").read_text(encoding="utf-8")
    meta, _ = _strip_frontmatter(text)
    return meta


def load_skill_tools(name: str) -> list:
    """Import and return the TOOLS list from agents/<name>/tools.py."""
    tools_path = _AGENTS_DIR / name / "tools.py"
    spec = importlib.util.spec_from_file_location(f"agents.{name}.tools", tools_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return list(getattr(module, "TOOLS", []))


def load_examples(name: str) -> str:
    """Return concatenated bodies of agents/<name>/examples/*.md, sorted by filename."""
    examples_dir = _AGENTS_DIR / name / "examples"
    if not examples_dir.is_dir():
        return ""
    parts = []
    for f in sorted(examples_dir.glob("*.md")):
        text = f.read_text(encoding="utf-8")
        _, body = _strip_frontmatter(text)
        if body:
            parts.append(body.strip())
    return "\n\n".join(parts)


def load_subagents_config() -> dict:
    """Return the parsed agents/subagents.yaml dict."""
    return yaml.safe_load((_AGENTS_DIR / "subagents.yaml").read_text(encoding="utf-8")) or {}


def validate_agent_manifest() -> list[str]:
    """Cross-check subagents.yaml against the agents/ directory.

    Returns a list of warning strings (empty if all agents are valid).
    The YAML has a top-level 'agents:' key; this function handles both the
    nested form {"agents": {...}} and the flat form {name: spec, ...}.
    """
    warnings = []
    try:
        raw = load_subagents_config()
        # subagents.yaml uses a top-level 'agents:' key
        config = raw.get("agents", raw) if isinstance(raw, dict) else {}
        agents_dir = _AGENTS_DIR
        for name, spec in config.items():
            tools_path = agents_dir / name / "tools.py"
            if not tools_path.exists():
                warnings.append(
                    f"Agent '{name}' in subagents.yaml has no tools.py at {tools_path}"
                )
            skill_path = agents_dir / name / "SKILL.md"
            if not skill_path.exists():
                warnings.append(
                    f"Agent '{name}' in subagents.yaml has no SKILL.md at {skill_path}"
                )
    except Exception as e:
        warnings.append(f"validate_agent_manifest: could not read subagents.yaml: {e}")
    return warnings


# ---------------------------------------------------------------------------
# Prompt builder
# ---------------------------------------------------------------------------

def build_agent_prompt(name: str) -> str:
    """Build the full system prompt for a specialist agent.

    Composition order:
      1. agents.md       -- shared language, emoji, and security constraints
      2. <name>.md       -- role definition and workflow for this specialist
      3. examples/*.md   -- few-shot conversation examples (if present)

    Both prompt files are in infrastructure/prompts/system/ and are loaded at
    startup. agents/SKILL.md (human spec) is NOT included in the LLM prompt.
    """
    shared = load_agents_md()
    prompt = load_system_prompt(name)
    examples = load_examples(name)

    sections = [shared, prompt]
    if examples:
        sections.append(f"## Ví dụ\n\n{examples}")
    return "\n\n---\n\n".join(sections)
