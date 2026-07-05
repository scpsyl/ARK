"""config.example.yaml must stay valid YAML and keep documenting the fields
the local-subscription-CLI agent runtimes read."""
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_config_example_is_valid_yaml_with_agent_runtime_documented():
    text = (REPO_ROOT / "config.example.yaml").read_text()
    data = yaml.safe_load(text)
    assert data["agent_runtime"] == "openhands"
    assert "claude_oauth_token" in data
    assert "agent_runtime" in text
    assert "claude_code" in text
    assert "codex" in text
