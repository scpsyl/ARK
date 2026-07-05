# Local Subscription CLI Agent Runtime Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a project's `config.yaml` select `agent_runtime: claude_code` or `agent_runtime: codex` so the 6 pipeline agents run through the user's own locally-installed, subscription-authenticated `claude`/`codex` CLI instead of OpenHands+API-key (default `openhands` behavior is unchanged).

**Architecture:** Add `ClaudeCodeCLI`/`CodexCLI` as new `AgentCLI` subclasses beside the existing `OpenHandsCLI` (`ark/engines/cli.py`), turn `get_cli_for_model()` into a real dispatch keyed by a new `agent_runtime` field, and thread that field through `Orchestrator` init, `run_agent()`, `check_dependencies()`, `ark doctor`, and the `ark new` wizard.

**Tech Stack:** Python 3.10+, pytest, PyYAML. No new dependencies.

## Global Constraints

- Default `agent_runtime` is `"openhands"` — every existing `config.yaml` without this key must behave byte-for-byte as it does today.
- No API key is required or checked for `claude_code`/`codex` runtimes.
- `parse_output()` on the new classes must never raise — always fall back to raw stdout text as `result` on any parsing surprise.
- Follow the design doc exactly: `docs/superpowers/specs/2026-07-05-local-cli-agent-runtime-design.md`.
- Codex gets no token-injection mechanism in this plan (open question #2 in the design doc resolved conservatively: "already logged in on this machine" only).

---

### Task 1: `ClaudeCodeCLI` / `CodexCLI` classes + dispatch

**Files:**
- Modify: `ark/engines/cli.py:403-409` (insert new classes before `get_cli_for_model`, then rewrite it)
- Test: `tests/unit/test_agent_cli_runtimes.py` (new)

**Interfaces:**
- Produces: `ark.engines.cli.ClaudeCodeCLI`, `ark.engines.cli.CodexCLI` (both `AgentCLI` subclasses, constructed as `ClaudeCodeCLI(model_name: str, model_variant: str | None)`); `get_cli_for_model(model: str, variant: str | None = None, agent_runtime: str = "openhands") -> AgentCLI`.

- [ ] **Step 1: Write the failing tests**

Create `tests/unit/test_agent_cli_runtimes.py`:

```python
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


def test_codex_build_command_basic():
    cli = CodexCLI("ignored", None)
    cmd = cli.build_command("do the thing", "stay in /tmp/proj", Path("/tmp/proj"))
    assert cmd[0] == "codex"
    assert cmd[1] == "exec"
    assert "--json" in cmd
    assert "--dangerously-bypass-approvals-and-sandbox" in cmd
    assert "stay in /tmp/proj" in cmd[2]
    assert "do the thing" in cmd[2]


def test_codex_build_command_with_model_variant():
    cli = CodexCLI("ignored", "gpt-5.1-codex")
    cmd = cli.build_command("task", "boundary", Path("/tmp/proj"))
    assert "--model" in cmd
    assert cmd[cmd.index("--model") + 1] == "gpt-5.1-codex"


def test_codex_build_env_passes_through_environment(monkeypatch):
    monkeypatch.setenv("SOME_UNRELATED_VAR", "x")
    cli = CodexCLI("ignored", None)
    env = cli.build_env()
    assert env.get("SOME_UNRELATED_VAR") == "x"


def test_codex_parse_output_recognises_agent_message():
    cli = CodexCLI("ignored", None)
    stdout = (
        '{"type": "session_configured", "session_id": "sess-9"}\n'
        '{"msg": {"type": "agent_message", "message": "Final answer here."}}\n'
    )
    parsed = cli.parse_output(stdout)
    assert parsed["result"] == "Final answer here."
    assert parsed["conversation_id"] == "sess-9"


def test_codex_parse_output_falls_back_on_garbage():
    cli = CodexCLI("ignored", None)
    parsed = cli.parse_output("plain text output\nno json here\n")
    assert parsed["result"] == "plain text output\nno json here"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/unit/test_agent_cli_runtimes.py -v`
Expected: FAIL with `ImportError: cannot import name 'ClaudeCodeCLI'` (classes don't exist yet).

- [ ] **Step 3: Implement `ClaudeCodeCLI`, `CodexCLI`, and the dispatch**

In `ark/engines/cli.py`, replace lines 405-409 (the current `get_cli_for_model` function and everything after `OpenHandsCLI._read_usage` ends) with:

```python
class ClaudeCodeCLI(AgentCLI):
    """Drive the locally-installed, subscription-authenticated `claude` CLI
    (Claude Code) in one-shot mode. No API key involved: auth comes from
    either an explicit long-lived token (see build_env) or this machine's
    own `claude login` session — never from ANTHROPIC_API_KEY.

    ``model_variant``, if set, is passed straight through as `--model` (a
    raw Claude Code model name like "claude-opus-4-8"), NOT a LiteLLM
    provider/model string.
    """

    def build_command(self, prompt: str, path_boundary: str, code_dir: Path) -> list:
        # claude has no system-prompt flag for this use case either; fold
        # the path restriction into the task text, same trick OpenHandsCLI
        # uses (cli.py:270-271).
        task = f"[SYSTEM RULE] {path_boundary}\n\n{prompt}"
        cmd = [
            "claude", "-p", task, "--output-format", "json",
            "--dangerously-skip-permissions",
        ]
        if self.model_variant:
            cmd += ["--model", self.model_variant]
        return cmd

    def build_env(self, code_dir: Optional[Path] = None) -> dict:
        # ARK_CLAUDE_CODE_OAUTH_TOKEN is a process env var the orchestrator
        # sets (only) when config.yaml has claude_oauth_token — deliberately
        # NOT read from CLAUDE_CODE_OAUTH_TOKEN directly, so this can't
        # accidentally pick up an unrelated token the user exported globally
        # for their own shell use.
        env = super().build_env()
        token = os.environ.get("ARK_CLAUDE_CODE_OAUTH_TOKEN")
        if token:
            env["CLAUDE_CODE_OAUTH_TOKEN"] = token
        return env

    def parse_output(self, stdout: str) -> dict:
        """Parse `claude -p --output-format json` output.

        Non-streaming JSON mode prints exactly one JSON object (possibly
        preceded by banner/warning lines), shaped like:
            {"type": "result", "subtype": "success"|"error_*",
             "is_error": bool, "result": "<final text>", "session_id": "...",
             "total_cost_usd": float, "usage": {...}}
        Falls back to the raw stdout text as `result` if no line parses as
        that shape — CLI output formats can drift across versions and this
        must never crash the pipeline.
        """
        import json
        result_obj = None
        for line in reversed((stdout or "").splitlines()):
            line = line.strip()
            if not (line.startswith("{") and line.endswith("}")):
                continue
            try:
                obj = json.loads(line)
            except (json.JSONDecodeError, ValueError):
                continue
            if isinstance(obj, dict) and "result" in obj:
                result_obj = obj
                break

        if result_obj is None:
            return {
                "result": (stdout or "").strip(), "usage": None,
                "error_code": None, "error_detail": None, "conversation_id": None,
            }

        usage = None
        raw_usage = result_obj.get("usage") or {}
        if raw_usage or result_obj.get("total_cost_usd") is not None:
            usage = {
                "model": result_obj.get("model", "") or "",
                "input_tokens": int(raw_usage.get("input_tokens") or 0),
                "output_tokens": int(raw_usage.get("output_tokens") or 0),
                "cache_read_tokens": int(raw_usage.get("cache_read_input_tokens") or 0),
                "cache_creation_tokens": int(raw_usage.get("cache_creation_input_tokens") or 0),
                "cost_usd": float(result_obj.get("total_cost_usd") or 0.0),
                "duration_api_ms": int(result_obj.get("duration_api_ms") or 0),
            }
        is_error = bool(result_obj.get("is_error"))
        return {
            "result": result_obj.get("result", "") or "",
            "usage": usage,
            "error_code": result_obj.get("subtype") if is_error else None,
            "error_detail": result_obj.get("result") if is_error else None,
            "conversation_id": result_obj.get("session_id"),
        }


class CodexCLI(AgentCLI):
    """Drive the locally-installed, subscription-authenticated `codex` CLI
    in one-shot mode. No API key: relies on this machine's own `codex
    login` session (Codex CLI has no documented portable-token equivalent
    of `claude setup-token` at time of writing — see the design doc's Open
    Questions — so unlike ClaudeCodeCLI there is no token to inject).

    ``model_variant``, if set, is passed straight through as `--model`.
    """

    def build_command(self, prompt: str, path_boundary: str, code_dir: Path) -> list:
        task = f"[SYSTEM RULE] {path_boundary}\n\n{prompt}"
        cmd = [
            "codex", "exec", task, "--json",
            "--dangerously-bypass-approvals-and-sandbox",
        ]
        if self.model_variant:
            cmd += ["--model", self.model_variant]
        return cmd

    def parse_output(self, stdout: str) -> dict:
        """Parse `codex exec --json` output.

        Codex's event schema is less stable across versions than Claude's,
        so this scans every JSONL line for a plausible final-message event
        instead of depending on one fixed shape, and falls back to the raw
        stdout text if nothing recognizable is found — the pipeline must
        keep working even if this heuristic misses.
        """
        import json
        last_text = ""
        conv_id = None
        for line in (stdout or "").splitlines():
            line = line.strip()
            if not (line.startswith("{") and line.endswith("}")):
                continue
            try:
                evt = json.loads(line)
            except (json.JSONDecodeError, ValueError):
                continue
            if not isinstance(evt, dict):
                continue
            conv_id = evt.get("session_id") or evt.get("conversation_id") or conv_id
            msg = evt.get("msg") if isinstance(evt.get("msg"), dict) else evt
            msg_type = msg.get("type") or evt.get("type")
            if msg_type in ("agent_message", "task_complete", "result"):
                text = msg.get("message") or msg.get("text") or msg.get("result")
                if isinstance(text, str) and text.strip():
                    last_text = text
        if not last_text:
            last_text = (stdout or "").strip()
        return {
            "result": last_text, "usage": None,
            "error_code": None, "error_detail": None, "conversation_id": conv_id,
        }


def get_cli_for_model(model: str, variant: Optional[str] = None,
                       agent_runtime: str = "openhands") -> AgentCLI:
    """Return the agent runtime for this project.

    ``agent_runtime`` selects the backend: "openhands" (default; any
    LiteLLM provider via API key), "claude_code" (local `claude` CLI,
    subscription auth), or "codex" (local `codex` CLI, subscription auth).
    """
    if agent_runtime == "claude_code":
        return ClaudeCodeCLI(model, variant)
    if agent_runtime == "codex":
        return CodexCLI(model, variant)
    return OpenHandsCLI(model, variant or model)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/unit/test_agent_cli_runtimes.py -v`
Expected: PASS (all tests green).

- [ ] **Step 5: Run the full existing engines/cli test surface for regressions**

Run: `python -m pytest tests/unit/ -k "cli or engine or model" -v`
Expected: PASS — no existing test's behavior changed (the `openhands` branch of `get_cli_for_model` is untouched logic).

---

### Task 2: Wire `agent_runtime` through `Orchestrator` and `run_agent()`

**Files:**
- Modify: `ark/orchestrator/core.py:130-132`
- Modify: `ark/engines/__init__.py:62-69` (docstring), `:426-428`, `:762-778`
- Test: `tests/unit/test_agent_runtime_wiring.py` (new)

**Interfaces:**
- Consumes: `get_cli_for_model(model, variant=None, agent_runtime="openhands")` from Task 1.
- Produces: `Orchestrator.agent_runtime: str` (readable by later tasks via `getattr(self, "agent_runtime", "openhands")`).

- [ ] **Step 1: Write the failing test**

Create `tests/unit/test_agent_runtime_wiring.py`:

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/test_agent_runtime_wiring.py -v`
Expected: FAIL with `AttributeError: 'Orchestrator' object has no attribute 'agent_runtime'`.

- [ ] **Step 3: Implement the wiring**

In `ark/orchestrator/core.py`, after line 132 (`self.config["model_variant"] = model_variant`), insert:

```python
        # Which backend actually executes the 6 pipeline agents. Defaults to
        # "openhands" so any config.yaml written before this field existed
        # behaves exactly as before.
        self.agent_runtime = self.config.get("agent_runtime", "openhands")
        if self.agent_runtime == "claude_code":
            token = self.config.get("claude_oauth_token")
            if token:
                os.environ["ARK_CLAUDE_CODE_OAUTH_TOKEN"] = str(token)
```

In `ark/engines/__init__.py`, update the `AgentMixin` docstring (lines 62-69) — change:
```python
    """Mixin providing agent execution capabilities.

    Expects self to have: agents_dir, code_dir, model, log, log_step,
    log_summary_box, save_checkpoint, send_notification, memory,
    action_plan_file, latest_review_file, config, _rate_limit_notified,
    _agent_empty_count, _agent_stats.
    """
```
to:
```python
    """Mixin providing agent execution capabilities.

    Expects self to have: agents_dir, code_dir, model, log, log_step,
    log_summary_box, save_checkpoint, send_notification, memory,
    action_plan_file, latest_review_file, config, _rate_limit_notified,
    _agent_empty_count, _agent_stats. ``agent_runtime`` is optional (default
    "openhands" via getattr) for callers built before this field existed.
    """
```

Then replace (around line 426-428):
```python
                self.log(f"Model: {self.model}", "INFO")

                cli_runner = get_cli_for_model(self.model)
                timer.start()
```
with:
```python
                self.log(f"Model: {self.model}", "INFO")

                _agent_runtime = getattr(self, "agent_runtime", "openhands")
                if _agent_runtime == "openhands":
                    cli_runner = get_cli_for_model(self.model)
                else:
                    cli_runner = get_cli_for_model(
                        self.model,
                        variant=self.config.get("model_variant") or None,
                        agent_runtime=_agent_runtime,
                    )
                timer.start()
```

Finally, in the spend-gate block (around line 762-778), replace:
```python
        _mgr = getattr(self, "_intervention", None)
        if _mgr is not None:
            try:
                total = sum(float(s.get("cost_usd") or 0.0) for s in self._agent_stats)
                if not _mgr.check_action("spend", total_usd=total):
                    self._terminal_error = (
                        f"Spend gate: human/policy declined to continue past "
                        f"cumulative cost ${total:.2f}"
                    )
                    self.log(f"  {self._terminal_error} — stopping run", "ERROR")
            except Exception:
                pass
```
with:
```python
        # Subscription runtimes (claude_code/codex) have no per-call dollar
        # cost to gate on — flat monthly fee, not metered — so skip entirely.
        if getattr(self, "agent_runtime", "openhands") == "openhands":
            _mgr = getattr(self, "_intervention", None)
            if _mgr is not None:
                try:
                    total = sum(float(s.get("cost_usd") or 0.0) for s in self._agent_stats)
                    if not _mgr.check_action("spend", total_usd=total):
                        self._terminal_error = (
                            f"Spend gate: human/policy declined to continue past "
                            f"cumulative cost ${total:.2f}"
                        )
                        self.log(f"  {self._terminal_error} — stopping run", "ERROR")
                except Exception:
                    pass
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/unit/test_agent_runtime_wiring.py -v`
Expected: PASS.

- [ ] **Step 5: Run the pre-existing orchestrator test file for regressions**

Run: `python -m pytest tests/unit/test_orchestrator.py -v`
Expected: PASS — unchanged behavior for the `openhands` default path.

---

### Task 3: Runtime-aware `check_dependencies()`

**Files:**
- Modify: `ark/pipeline.py:618-672`
- Test: `tests/unit/test_check_dependencies.py` (new)

**Interfaces:**
- Consumes: `Orchestrator.agent_runtime` from Task 2 (via `getattr(self, "agent_runtime", "openhands")`).
- Produces: `PipelineMixin._check_openhands_dependencies()`, `_check_claude_code_dependencies()`, `_check_codex_dependencies()` (all take no args beyond `self`, `sys.exit(1)` on failure, otherwise return `None`).

- [ ] **Step 1: Write the failing test**

Create `tests/unit/test_check_dependencies.py`:

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/unit/test_check_dependencies.py -v`
Expected: FAIL — `test_claude_code_missing_binary_exits` and `test_codex_missing_binary_exits` fail because `check_dependencies()` currently only ever checks for `openhands`, so with `shutil.which` stubbed to return `None` for everything it will `sys.exit(1)` on the `openhands` check regardless of `agent_runtime` — but `test_claude_code_present_binary_does_not_exit_or_need_api_key` and `test_codex_present_binary_does_not_exit` FAIL because the current code still exits on the missing `openhands`/API-key checks even when the intended runtime's own binary is present.

- [ ] **Step 3: Implement the branching**

In `ark/pipeline.py`, replace the `check_dependencies` method (lines 618-672) with:

```python
    def check_dependencies(self):
        """Check the selected agent runtime is installed and usable.

        ``agent_runtime`` (config.yaml, default "openhands") selects which
        branch runs: OpenHands+API-key (original behavior), or a local
        subscription CLI (claude_code / codex) which needs no API key at
        all — only the binary on PATH.
        """
        agent_runtime = getattr(self, "agent_runtime", "openhands")

        if agent_runtime == "claude_code":
            self._check_claude_code_dependencies()
        elif agent_runtime == "codex":
            self._check_codex_dependencies()
        else:
            self._check_openhands_dependencies()

        # Paper mode always needs LaTeX tools, regardless of agent runtime.
        self._check_latex_dependencies()

    def _check_openhands_dependencies(self):
        """Check the OpenHands CLI is installed and the selected model + key are valid.

        All agents run through OpenHands, which routes to ANY LiteLLM provider, so
        the only required binary is ``openhands``. We fail fast on a model with no
        provider prefix or a missing API key — a clear message beats a cryptic
        mid-run error.
        """
        import os
        import shutil
        from ark.llm_lite import provider_key_env

        # 1. The OpenHands CLI must be installed.
        if not shutil.which("openhands"):
            self.log(
                "Error: 'openhands' command not found. Install with: "
                "uv tool install --python 3.12 openhands",
                "ERROR",
            )
            sys.exit(1)

        # 2. The model must be a LiteLLM string (<provider>/<model>) and that
        #    provider's key must exist. Any OpenHands/LiteLLM provider is allowed
        #    — anthropic/openai/gemini are just the common ones.
        model = self.model or ""
        provider = model.split("/", 1)[0] if "/" in model else ""
        if not provider:
            self.log(
                f"Error: model '{model}' is not a LiteLLM model string. Set `model` "
                f"in config.yaml as <provider>/<model>, e.g. "
                f"anthropic/claude-sonnet-4-6, gemini/gemini-2.5-flash, "
                f"deepseek/deepseek-chat.",
                "ERROR",
            )
            sys.exit(1)
        cfg_field = f"{provider}_api_key"
        env_var = provider_key_env(provider)
        if not (self.config.get(cfg_field) or os.environ.get(env_var)):
            self.log(
                f"Error: model is '{model}' but no key found — set {cfg_field} in "
                f"config.yaml (or {env_var} in the environment).",
                "ERROR",
            )
            sys.exit(1)

        # 3. Deep Research is Gemini-only; warn (don't fail) when no gemini key.
        if not (self.config.get("gemini_api_key") or os.environ.get("GEMINI_API_KEY")):
            self.log(
                "Note: no gemini_api_key set — Gemini Deep Research will be "
                "skipped (optional feature).",
                "WARN",
            )

    def _check_claude_code_dependencies(self):
        """Check the local `claude` CLI is installed (subscription auth, no API key)."""
        import shutil
        if not shutil.which("claude"):
            self.log(
                "Error: 'claude' command not found. Install Claude Code and run "
                "`claude login` (or set claude_oauth_token in config.yaml, "
                "generated via `claude setup-token`).",
                "ERROR",
            )
            sys.exit(1)

    def _check_codex_dependencies(self):
        """Check the local `codex` CLI is installed (subscription auth, no API key)."""
        import shutil
        if not shutil.which("codex"):
            self.log(
                "Error: 'codex' command not found. Install the Codex CLI and run "
                "`codex login` with your ChatGPT account.",
                "ERROR",
            )
            sys.exit(1)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/unit/test_check_dependencies.py -v`
Expected: PASS.

- [ ] **Step 5: Regression-check the pipeline test suite**

Run: `python -m pytest tests/unit/ -k "pipeline or dependencies" -v`
Expected: PASS.

---

### Task 4: `ark doctor` optional runtime checks

**Files:**
- Modify: `ark/cli.py:4248-4255` (insert two new checks right after the existing "Agent runtime" check)
- Modify: `tests/unit/test_doctor.py:42-50` (extend `expected_labels`)

**Interfaces:**
- No new interfaces — purely additive print statements inside `cmd_doctor`.

- [ ] **Step 1: Write the failing test**

In `tests/unit/test_doctor.py`, update `test_doctor_runs_and_emits_known_sections`'s `expected_labels` list (lines 42-50) from:

```python
    expected_labels = [
        "python",
        "ark package importable",
        "conda found",
        "agent runtime",
        "API key",
        "LaTeX",
        "webapp service",
    ]
```

to:

```python
    expected_labels = [
        "python",
        "ark package importable",
        "conda found",
        "agent runtime",
        "claude CLI (optional)",
        "codex CLI (optional)",
        "API key",
        "LaTeX",
        "webapp service",
    ]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/test_doctor.py::test_doctor_runs_and_emits_known_sections -v`
Expected: FAIL — `missing doctor section: 'claude CLI (optional)'`.

- [ ] **Step 3: Implement the new checks**

In `ark/cli.py`, immediately after the existing block (ending at line 4254 `"install with \`uv tool install --python 3.12 openhands\` — needed to run agents")`):

```python
    # 4. Agent runtime (OpenHands — every agent runs through it)
    openhands_cli = shutil.which("openhands")
    if openhands_cli:
        line("PASS", "agent runtime", f"openhands={openhands_cli}")
    else:
        line("WARN", "agent runtime",
             "install with `uv tool install --python 3.12 openhands` — needed to run agents")
```

insert:

```python
    # 4b. Optional local subscription CLI runtimes (agent_runtime:
    #     claude_code / codex in a project's config.yaml). Not required
    #     unless a project opts into one — checked unconditionally here as
    #     an FYI, same spirit as the LaTeX check below.
    claude_cli = shutil.which("claude")
    if claude_cli:
        line("PASS", "claude CLI (optional)",
             f"{claude_cli} — run `claude login` if not already authenticated")
    else:
        line("WARN", "claude CLI (optional)",
             "not found — only needed if a project sets agent_runtime: claude_code")

    codex_cli = shutil.which("codex")
    if codex_cli:
        line("PASS", "codex CLI (optional)",
             f"{codex_cli} — run `codex login` if not already authenticated")
    else:
        line("WARN", "codex CLI (optional)",
             "not found — only needed if a project sets agent_runtime: codex")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/unit/test_doctor.py -v`
Expected: PASS (all `test_doctor_*` tests, including the pre-existing ones).

---

### Task 5: `ark new` wizard runtime choice + `config.example.yaml` docs

**Files:**
- Modify: `ark/cli.py:1341-1364` (Step 6 body), `ark/cli.py:1438-1456` (config dict assembly)
- Modify: `config.example.yaml` (insert new documented fields after line 43)
- Test: `tests/unit/test_config_example.py` (new — documentation-only smoke test; the interactive wizard itself has no existing automated coverage to extend, see Note below)

**Interfaces:**
- Produces: project `config.yaml` files may now contain `agent_runtime`, `claude_oauth_token` keys, consumed by Tasks 2 and 3.

Note: `_cmd_new_wizard` has no existing unit tests (confirmed: no test file mocks its `input()`-based prompts). This task does not introduce new interactive-prompt test infrastructure, matching the codebase's existing choice not to test this function — the code change is verified by careful reading plus the config-example smoke test below. Manual verification (run `ark new`, pick each of the 3 runtime options, confirm the right `config.yaml` comes out) is the last step.

- [ ] **Step 1: Write the failing test**

Create `tests/unit/test_config_example.py`:

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/unit/test_config_example.py -v`
Expected: FAIL — `KeyError: 'agent_runtime'`.

- [ ] **Step 3: Update `config.example.yaml`**

Insert after line 43 (`# xai_api_key, mistral_api_key. It is bridged to <PROVIDER>_API_KEY automatically.`), before the `# ── Step log verbosity` section:

```yaml

# ── Agent runtime ────────────────────────────────────────────────────────────
# Which backend actually runs the 6 pipeline agents.
#   openhands   — default; any LiteLLM provider via the API key(s) above
#   claude_code — local `claude` CLI, authenticated via your own Claude
#                 Pro/Max subscription (no API key needed)
#   codex       — local `codex` CLI, authenticated via your own ChatGPT
#                 subscription (no API key needed)
agent_runtime: openhands

# Only used when agent_runtime is claude_code/codex: which underlying model
# to request from that CLI (passed through as --model). Leave blank to use
# the CLI's own default. NOT a LiteLLM provider/model string like `model`
# above — a raw model name such as claude-opus-4-8 or gpt-5.1-codex.
# model_variant: ""

# Only used when agent_runtime: claude_code. Optional — a portable,
# non-interactive credential from `claude setup-token`. If unset, ARK relies
# on this machine already being logged in (`claude login`).
claude_oauth_token: ""
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/unit/test_config_example.py -v`
Expected: PASS.

- [ ] **Step 5: Update the wizard's Step 6**

In `ark/cli.py`, replace lines 1341-1364:

```python
    # ── Step 6: AI Model ──────────────────────────────────────
    _wizard_step_header(6, "AI Model")
    print("  Which model drives the pipeline? (runs via OpenHands; any LiteLLM model)")
    models = [
        ("Claude Sonnet 4.6", "anthropic/claude-sonnet-4-6"),
        ("Claude Opus 4.8", "anthropic/claude-opus-4-8"),
        ("GPT-5.5", "openai/gpt-5.5"),
        ("Gemini 3.1 Pro", "gemini/gemini-3.1-pro-preview"),
        ("Other (enter a LiteLLM model string)", "__other__"),
    ]
    for i, (display, _) in enumerate(models, 1):
        rec = " (recommended)" if i == 1 else ""
        print(f"  {_c(f'{i}.', Colors.BOLD)} {display}{rec}")
    model_idx = prompt_choice("Select model", models, default=1)
    model = models[model_idx][1]
    if model == "__other__":
        model = prompt_input(
            "  LiteLLM model string (e.g. deepseek/deepseek-chat, xai/grok-3)",
            "anthropic/claude-sonnet-4-6",
        ).strip() or "anthropic/claude-sonnet-4-6"
    # Unified scheme: the full LiteLLM string lives in `model`; no separate variant.
    model_variant = ""
    print(f"  {_c('✓', Colors.GREEN)} Selected: {model}")
    _wizard_step_footer()
```

with:

```python
    # ── Step 6: AI Model ──────────────────────────────────────
    _wizard_step_header(6, "AI Model")
    print("  How should the pipeline agents run?")
    runtime_options = [
        ("OpenHands + API key (any LiteLLM provider)", "openhands"),
        ("Claude Code CLI — local Claude Pro/Max subscription", "claude_code"),
        ("Codex CLI — local ChatGPT subscription", "codex"),
    ]
    for i, (display, _) in enumerate(runtime_options, 1):
        rec = " (recommended)" if i == 1 else ""
        print(f"  {_c(f'{i}.', Colors.BOLD)} {display}{rec}")
    runtime_idx = prompt_choice("Select agent runtime", runtime_options, default=1)
    agent_runtime = runtime_options[runtime_idx][1]

    model = ""
    model_variant = ""
    claude_oauth_token = ""
    if agent_runtime == "openhands":
        print("  Which model drives the pipeline? (runs via OpenHands; any LiteLLM model)")
        models = [
            ("Claude Sonnet 4.6", "anthropic/claude-sonnet-4-6"),
            ("Claude Opus 4.8", "anthropic/claude-opus-4-8"),
            ("GPT-5.5", "openai/gpt-5.5"),
            ("Gemini 3.1 Pro", "gemini/gemini-3.1-pro-preview"),
            ("Other (enter a LiteLLM model string)", "__other__"),
        ]
        for i, (display, _) in enumerate(models, 1):
            rec = " (recommended)" if i == 1 else ""
            print(f"  {_c(f'{i}.', Colors.BOLD)} {display}{rec}")
        model_idx = prompt_choice("Select model", models, default=1)
        model = models[model_idx][1]
        if model == "__other__":
            model = prompt_input(
                "  LiteLLM model string (e.g. deepseek/deepseek-chat, xai/grok-3)",
                "anthropic/claude-sonnet-4-6",
            ).strip() or "anthropic/claude-sonnet-4-6"
        # Unified scheme: the full LiteLLM string lives in `model`; no separate variant.
        model_variant = ""
        print(f"  {_c('✓', Colors.GREEN)} Selected: {model}")
    else:
        cli_name = "claude" if agent_runtime == "claude_code" else "codex"
        print(f"  Using the local `{cli_name}` CLI — make sure you've already run "
              f"`{cli_name} login` on this machine.")
        model_variant = prompt_input(
            f"  Model override for {cli_name} (Enter to use its own default)", ""
        ).strip()
        if agent_runtime == "claude_code":
            claude_oauth_token = prompt_input(
                "  Optional long-lived token from `claude setup-token` "
                "(Enter to skip and use this machine's `claude login` session)", ""
            ).strip()
        print(f"  {_c('✓', Colors.GREEN)} Agent runtime: {cli_name}")
    _wizard_step_footer()
```

- [ ] **Step 6: Update the config-dict assembly**

Replace (lines 1438-1456):

```python
    # ── Build config ──────────────────────────────────────────
    config = {
        "code_dir": code_dir,
        "venue": venue_name,
        "venue_format": venue_format,
        "venue_pages": venue_pages,
        "title": title,
        "model": model,
        "model_variant": model_variant,
        "orchestrator_compute_backend": orchestrator_compute_backend,
        "experiment_compute_backend": experiment_compute_backend,
        "paper_accept_threshold": 8,
        "latex_dir": "paper",
        "figures_dir": "paper/figures",
        "scripts_dir": "code",
        "create_figures_script": "code/create_paper_figures.py",
        "figure_generation": figure_generation,
        "nano_banana_model": nano_banana_model,
        "language": language,
    }
    if authors:
        config["authors"] = authors
    if research_idea:
        config["research_idea"] = research_idea
    if goal_anchor:
        config["goal_anchor"] = goal_anchor
```

with:

```python
    # ── Build config ──────────────────────────────────────────
    config = {
        "code_dir": code_dir,
        "venue": venue_name,
        "venue_format": venue_format,
        "venue_pages": venue_pages,
        "title": title,
        "model": model,
        "model_variant": model_variant,
        "agent_runtime": agent_runtime,
        "orchestrator_compute_backend": orchestrator_compute_backend,
        "experiment_compute_backend": experiment_compute_backend,
        "paper_accept_threshold": 8,
        "latex_dir": "paper",
        "figures_dir": "paper/figures",
        "scripts_dir": "code",
        "create_figures_script": "code/create_paper_figures.py",
        "figure_generation": figure_generation,
        "nano_banana_model": nano_banana_model,
        "language": language,
    }
    if claude_oauth_token:
        config["claude_oauth_token"] = claude_oauth_token
    if authors:
        config["authors"] = authors
    if research_idea:
        config["research_idea"] = research_idea
    if goal_anchor:
        config["goal_anchor"] = goal_anchor
```

- [ ] **Step 7: Byte-compile sanity check (no unit test harness for the wizard)**

Run: `python -c "import ark.cli"`
Expected: exits 0 with no output (syntax/import sanity only — confirms no typos broke the module).

---

### Task 6: Full regression pass

**Files:** none (verification only)

- [ ] **Step 1: Run the complete unit test suite**

Run: `python -m pytest tests/unit/ -v`
Expected: PASS. Any pre-existing failures unrelated to this change (e.g. requiring network/cloud credentials) should be identical in count/name to a run on `main` before this change — investigate anything new.

- [ ] **Step 2: Run the new tests together one more time**

Run: `python -m pytest tests/unit/test_agent_cli_runtimes.py tests/unit/test_agent_runtime_wiring.py tests/unit/test_check_dependencies.py tests/unit/test_doctor.py tests/unit/test_config_example.py -v`
Expected: PASS, all green.

- [ ] **Step 3: Manual smoke test (requires the user's own machine/subscriptions — cannot run in this sandbox)**

Document for the user rather than execute:
1. `claude login` (or ensure already logged in), then create a toy project with `ark new`, choosing "Claude Code CLI" at Step 6.
2. `ark run <project>` and confirm the researcher agent phase completes and produces output without any `ANTHROPIC_API_KEY` set.
3. Repeat with `codex login` and the "Codex CLI" option.

---

## Self-Review Notes

- **Spec coverage:** design doc §1 (subclasses) → Task 1; §2 (dispatch) → Task 1; §3/§4 (config schema, wizard) → Task 5; §3 (auth resolution) → Task 1 + Task 2; §5 (parse_output/fallback) → Task 1; §6 (doctor/check_dependencies) → Tasks 3-4; §8 (cost tracking no-op) → Task 2. Chat-agent `--resume` and dashboard are explicitly out of scope per the design doc and untouched by every task above.
- **Placeholder scan:** no TBD/TODO left in any step; the Codex `parse_output` heuristic is real, working, defensive code (not a stub) with its uncertainty documented in comments and in the design doc's Open Questions.
- **Type consistency:** `parse_output()` on both new classes returns the exact same dict shape (`result`, `usage`, `error_code`, `error_detail`, `conversation_id`) that `run_agent()` already destructures from `OpenHandsCLI.parse_output()` (`ark/engines/__init__.py:469-473`) — no changes needed at the consumption site beyond what Task 2 already does for `cli_runner` selection.
