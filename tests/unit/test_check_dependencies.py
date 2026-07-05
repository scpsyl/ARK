"""Tests that check_dependencies() branches on agent_runtime and skips the
API-key requirement entirely for local subscription-CLI runtimes."""
import shutil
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


def test_claude_code_missing_binary_exits(tmp_path, monkeypatch):
    orch = _make_orchestrator(tmp_path, {"agent_runtime": "claude_code"})
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(SystemExit):
        orch.check_dependencies()


def test_claude_code_present_binary_does_not_exit_or_need_api_key(tmp_path, monkeypatch):
    orch = _make_orchestrator(tmp_path, {"agent_runtime": "claude_code"})
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(shutil, "which",
                         lambda name: "/usr/bin/claude" if name == "claude" else None)
    # LaTeX presence is a separate, unconditional concern (runs for every
    # runtime) — stub it out so this test isolates just the runtime check.
    monkeypatch.setattr(orch, "_check_latex_dependencies", lambda: None)
    orch.check_dependencies()  # must not raise, even with zero API keys set


def test_codex_missing_binary_exits(tmp_path, monkeypatch):
    orch = _make_orchestrator(tmp_path, {"agent_runtime": "codex"})
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(SystemExit):
        orch.check_dependencies()


def test_codex_present_binary_does_not_exit(tmp_path, monkeypatch):
    orch = _make_orchestrator(tmp_path, {"agent_runtime": "codex"})
    monkeypatch.setattr(shutil, "which",
                         lambda name: "/usr/bin/codex" if name == "codex" else None)
    monkeypatch.setattr(orch, "_check_latex_dependencies", lambda: None)
    orch.check_dependencies()


def test_openhands_still_requires_key(tmp_path, monkeypatch):
    orch = _make_orchestrator(tmp_path, {
        "agent_runtime": "openhands", "model": "anthropic/claude-sonnet-4-6",
    })
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(shutil, "which",
                         lambda name: "/usr/bin/openhands" if name == "openhands" else None)
    with pytest.raises(SystemExit):
        orch.check_dependencies()
