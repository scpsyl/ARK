"""Tests that config.yaml's `agent_runtime` field reaches Orchestrator.agent_runtime
and gets bridged correctly, mirroring the mock_orchestrator fixture pattern in
tests/unit/test_orchestrator.py."""
from unittest.mock import patch

import pytest
import yaml


def _make_orchestrator(tmp_path, extra_config=None):
    from ark.orchestrator import Orchestrator

    project_dir = tmp_path / "projects" / "test"
    project_dir.mkdir(parents=True, exist_ok=True)
    cfg = {"code_dir": str(tmp_path)}
    cfg.update(extra_config or {})
    (project_dir / "config.yaml").write_text(yaml.dump(cfg))
    (project_dir / "agents").mkdir(exist_ok=True)
    (tmp_path / "auto_research" / "state").mkdir(parents=True, exist_ok=True)
    (tmp_path / "auto_research" / "logs").mkdir(parents=True, exist_ok=True)
    (tmp_path / "Latex" / "figures").mkdir(parents=True, exist_ok=True)

    with patch("ark.orchestrator.core.ARK_ROOT", tmp_path):
        with patch("ark.cli.ensure_project_symlinks", return_value=None):
            return Orchestrator(project="test", code_dir=str(tmp_path))


def test_agent_runtime_defaults_to_openhands(tmp_path):
    orch = _make_orchestrator(tmp_path)
    assert orch.agent_runtime == "openhands"


def test_agent_runtime_reads_config(tmp_path):
    orch = _make_orchestrator(tmp_path, {"agent_runtime": "claude_code"})
    assert orch.agent_runtime == "claude_code"


def test_claude_oauth_token_bridged_to_process_env(tmp_path, monkeypatch):
    monkeypatch.delenv("ARK_CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    _make_orchestrator(tmp_path, {
        "agent_runtime": "claude_code", "claude_oauth_token": "tok-abc",
    })
    import os
    assert os.environ["ARK_CLAUDE_CODE_OAUTH_TOKEN"] == "tok-abc"


def test_no_token_bridged_when_openhands(tmp_path, monkeypatch):
    monkeypatch.delenv("ARK_CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    _make_orchestrator(tmp_path, {"agent_runtime": "openhands"})
    import os
    assert "ARK_CLAUDE_CODE_OAUTH_TOKEN" not in os.environ
