"""Unit tests for the local-subscription-CLI agent runtimes (Claude Code /
Codex) added alongside OpenHandsCLI in ark/engines/cli.py."""
from pathlib import Path

from ark.engines.cli import ClaudeCodeCLI, CodexCLI, OpenHandsCLI, get_cli_for_model


def test_get_cli_for_model_defaults_to_openhands():
    cli = get_cli_for_model("anthropic/claude-sonnet-4-6")
    assert isinstance(cli, OpenHandsCLI)


def test_get_cli_for_model_openhands_variant_unchanged():
    # Exact pre-existing behavior: no variant passed -> variant defaults to model.
    cli = get_cli_for_model("anthropic/claude-sonnet-4-6")
    assert cli.model_variant == "anthropic/claude-sonnet-4-6"


def test_get_cli_for_model_dispatches_claude_code():
    cli = get_cli_for_model("ignored", agent_runtime="claude_code")
    assert isinstance(cli, ClaudeCodeCLI)


def test_get_cli_for_model_dispatches_codex():
    cli = get_cli_for_model("ignored", agent_runtime="codex")
    assert isinstance(cli, CodexCLI)


def test_claude_code_build_command_basic():
    cli = ClaudeCodeCLI("ignored", None)
    cmd = cli.build_command("do the thing", "stay in /tmp/proj", Path("/tmp/proj"))
    assert cmd[0] == "claude"
    assert "-p" in cmd
    assert "--output-format" in cmd and "json" in cmd
    assert "--dangerously-skip-permissions" in cmd
    assert "--model" not in cmd
    task_arg = cmd[cmd.index("-p") + 1]
    assert "stay in /tmp/proj" in task_arg
    assert "do the thing" in task_arg


def test_claude_code_build_command_with_model_variant():
    cli = ClaudeCodeCLI("ignored", "claude-opus-4-8")
    cmd = cli.build_command("task", "boundary", Path("/tmp/proj"))
    assert "--model" in cmd
    assert cmd[cmd.index("--model") + 1] == "claude-opus-4-8"


def test_claude_code_build_env_injects_token(monkeypatch):
    monkeypatch.setenv("ARK_CLAUDE_CODE_OAUTH_TOKEN", "tok-123")
    cli = ClaudeCodeCLI("ignored", None)
    env = cli.build_env()
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == "tok-123"


def test_claude_code_build_env_no_token_set(monkeypatch):
    monkeypatch.delenv("ARK_CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    cli = ClaudeCodeCLI("ignored", None)
    env = cli.build_env()
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in env


def test_claude_code_parse_output_success_json():
    cli = ClaudeCodeCLI("ignored", None)
    stdout = (
        '{"type": "result", "subtype": "success", "is_error": false, '
        '"result": "All done.", "session_id": "sess-1", '
        '"total_cost_usd": 0.0042, '
        '"usage": {"input_tokens": 120, "output_tokens": 40, '
        '"cache_read_input_tokens": 10, "cache_creation_input_tokens": 5}}'
    )
    parsed = cli.parse_output(stdout)
    assert parsed["result"] == "All done."
    assert parsed["conversation_id"] == "sess-1"
    assert parsed["error_code"] is None
    assert parsed["usage"]["input_tokens"] == 120
    assert parsed["usage"]["cost_usd"] == 0.0042


def test_claude_code_parse_output_error_json():
    cli = ClaudeCodeCLI("ignored", None)
    stdout = (
        '{"type": "result", "subtype": "error_max_turns", "is_error": true, '
        '"result": "Hit max turns", "session_id": "sess-2"}'
    )
    parsed = cli.parse_output(stdout)
    assert parsed["error_code"] == "error_max_turns"
    assert parsed["error_detail"] == "Hit max turns"


def test_claude_code_parse_output_falls_back_on_garbage():
    cli = ClaudeCodeCLI("ignored", None)
    parsed = cli.parse_output("not json at all\njust some banner text\n")
    assert parsed["result"] == "not json at all\njust some banner text"
    assert parsed["usage"] is None
    assert parsed["error_code"] is None


def test_codex_build_command_basic(tmp_path):
    cli = CodexCLI("ignored", None)
    cmd = cli.build_command("do the thing", "stay in /tmp/proj", tmp_path)
    assert cmd[0] == "codex"
    assert cmd[1] == "exec"
    assert "--json" in cmd
    assert "--dangerously-bypass-approvals-and-sandbox" in cmd
    assert "stay in /tmp/proj" in cmd[2]
    assert "do the thing" in cmd[2]
    assert "-o" in cmd
    assert cmd[cmd.index("-o") + 1] == str(tmp_path / ".ark_codex_last_message.txt")


def test_codex_build_command_with_model_variant(tmp_path):
    cli = CodexCLI("ignored", "gpt-5.1-codex")
    cmd = cli.build_command("task", "boundary", tmp_path)
    assert "--model" in cmd
    assert cmd[cmd.index("--model") + 1] == "gpt-5.1-codex"


def test_codex_build_env_passes_through_environment(monkeypatch):
    monkeypatch.setenv("SOME_UNRELATED_VAR", "x")
    cli = CodexCLI("ignored", None)
    env = cli.build_env()
    assert env.get("SOME_UNRELATED_VAR") == "x"


def test_codex_parse_output_reads_last_message_file(tmp_path):
    # Shape confirmed via a live `codex exec --json -o <file>` smoke test.
    cli = CodexCLI("ignored", None)
    cli.build_command("task", "boundary", tmp_path)  # sets _last_message_file
    cli._last_message_file.write_text("Functional\n")
    stdout = (
        '{"type":"thread.started","thread_id":"thread-9"}\n'
        '{"type":"item.completed","item":{"id":"item_2","type":"agent_message",'
        '"text":"Functional"}}\n'
        '{"type":"turn.completed","usage":{"input_tokens":10,"cached_input_tokens":3,'
        '"output_tokens":2}}\n'
    )
    parsed = cli.parse_output(stdout)
    assert parsed["result"] == "Functional"
    assert parsed["conversation_id"] == "thread-9"
    assert parsed["usage"]["input_tokens"] == 10
    assert parsed["usage"]["output_tokens"] == 2
    assert parsed["usage"]["cache_read_tokens"] == 3
    assert parsed["usage"]["cost_usd"] == 0.0


def test_codex_parse_output_falls_back_to_jsonl_when_file_missing(tmp_path):
    cli = CodexCLI("ignored", None)
    cli.build_command("task", "boundary", tmp_path)  # sets _last_message_file
    # Deliberately do not write the -o file, to exercise the fallback path.
    stdout = (
        '{"type":"thread.started","thread_id":"thread-9"}\n'
        '{"type":"item.completed","item":{"id":"item_2","type":"agent_message",'
        '"text":"Final answer here."}}\n'
    )
    parsed = cli.parse_output(stdout)
    assert parsed["result"] == "Final answer here."
    assert parsed["conversation_id"] == "thread-9"


def test_codex_parse_output_falls_back_on_garbage():
    cli = CodexCLI("ignored", None)
    parsed = cli.parse_output("plain text output\nno json here\n")
    assert parsed["result"] == "plain text output\nno json here"
