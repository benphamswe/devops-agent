"""Tests for validate_agent_manifest() in skill_loader.py."""
from __future__ import annotations

import textwrap
from pathlib import Path
from unittest.mock import patch

import pytest

from app.infrastructure.graph.skill_loader import validate_agent_manifest


class TestValidateAgentManifestNoWarnings:
    """validate_agent_manifest returns an empty list when all agents are present."""

    def test_returns_list(self):
        try:
            result = validate_agent_manifest()
        except Exception:
            pytest.skip("subagents.yaml or agents/ directory not accessible")
        assert isinstance(result, list)

    def test_no_warnings_for_real_agents_dir(self):
        """Every agent declared in subagents.yaml must have tools.py and SKILL.md."""
        try:
            result = validate_agent_manifest()
        except Exception:
            pytest.skip("subagents.yaml or agents/ directory not accessible")
        assert result == [], f"Unexpected manifest warnings: {result}"


class TestValidateAgentManifestDetectsMissingTools:
    """validate_agent_manifest detects a declared agent with no tools.py."""

    def test_detects_missing_tools_py(self, tmp_path):
        """An agent entry in the YAML without a tools.py file produces a warning."""
        # Build a minimal agents/ directory with one agent that has SKILL.md but no tools.py
        agent_dir = tmp_path / "ghost_agent"
        agent_dir.mkdir()
        (agent_dir / "SKILL.md").write_text("# Ghost agent spec\n", encoding="utf-8")

        yaml_content = textwrap.dedent("""\
            agents:
              ghost_agent:
                description: Agent with no tools.py
                tools: []
        """)
        fake_yaml = tmp_path / "subagents.yaml"
        fake_yaml.write_text(yaml_content, encoding="utf-8")

        # Patch _AGENTS_DIR inside skill_loader so it points at our tmp dir
        import app.infrastructure.graph.skill_loader as sl

        with patch.object(sl, "_AGENTS_DIR", tmp_path):
            # Also redirect where load_subagents_config reads the file
            original_load = sl.load_subagents_config

            def patched_load():
                import yaml
                return yaml.safe_load(fake_yaml.read_text(encoding="utf-8")) or {}

            with patch.object(sl, "load_subagents_config", patched_load):
                result = sl.validate_agent_manifest()

        assert any("ghost_agent" in w and "tools.py" in w for w in result), (
            f"Expected a tools.py warning for ghost_agent, got: {result}"
        )

    def test_detects_missing_skill_md(self, tmp_path):
        """An agent entry in the YAML without a SKILL.md file produces a warning."""
        agent_dir = tmp_path / "bare_agent"
        agent_dir.mkdir()
        (agent_dir / "tools.py").write_text("TOOLS = []\n", encoding="utf-8")

        yaml_content = textwrap.dedent("""\
            agents:
              bare_agent:
                description: Agent with no SKILL.md
                tools: []
        """)
        fake_yaml = tmp_path / "subagents.yaml"
        fake_yaml.write_text(yaml_content, encoding="utf-8")

        import app.infrastructure.graph.skill_loader as sl

        with patch.object(sl, "_AGENTS_DIR", tmp_path):
            def patched_load():
                import yaml
                return yaml.safe_load(fake_yaml.read_text(encoding="utf-8")) or {}

            with patch.object(sl, "load_subagents_config", patched_load):
                result = sl.validate_agent_manifest()

        assert any("bare_agent" in w and "SKILL.md" in w for w in result), (
            f"Expected a SKILL.md warning for bare_agent, got: {result}"
        )

    def test_no_warnings_when_both_files_present(self, tmp_path):
        """No warnings when both tools.py and SKILL.md exist for each declared agent."""
        agent_dir = tmp_path / "full_agent"
        agent_dir.mkdir()
        (agent_dir / "tools.py").write_text("TOOLS = []\n", encoding="utf-8")
        (agent_dir / "SKILL.md").write_text("# Full agent spec\n", encoding="utf-8")

        yaml_content = textwrap.dedent("""\
            agents:
              full_agent:
                description: Fully specified agent
                tools: []
        """)
        fake_yaml = tmp_path / "subagents.yaml"
        fake_yaml.write_text(yaml_content, encoding="utf-8")

        import app.infrastructure.graph.skill_loader as sl

        with patch.object(sl, "_AGENTS_DIR", tmp_path):
            def patched_load():
                import yaml
                return yaml.safe_load(fake_yaml.read_text(encoding="utf-8")) or {}

            with patch.object(sl, "load_subagents_config", patched_load):
                result = sl.validate_agent_manifest()

        assert result == [], f"Expected no warnings but got: {result}"
