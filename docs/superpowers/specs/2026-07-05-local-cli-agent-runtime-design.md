# Local subscription CLI as an agent runtime (Claude Code / Codex)

Status: Approved
Date: 2026-07-05

## Problem

idea2paper (ARK) currently drives all 6 heavy pipeline agents (researcher,
reviewer, planner, writer, experimenter, coder) through exactly one runtime:
the OpenHands CLI, authenticated with a raw provider API key
(`anthropic_api_key` / `openai_api_key` / `gemini_api_key` / any
`<provider>_api_key` bridged to `<PROVIDER>_API_KEY`). There is no way to
instead use a locally-installed, subscription-authenticated CLI — Anthropic's
`claude` (Claude Code, Claude Pro/Max subscription) or OpenAI's `codex`
(ChatGPT subscription) — even though the user has already authenticated
those tools on their own machine and does not want to pay for a separate API
key.

## Existing architecture (relevant facts, with citations)

- `AgentCLI` (`ark/engines/cli.py:142-251`) is already an abstract base
  class. Its `execute()` (the real `subprocess.Popen`, line-streaming,
  timeout watchdog at `cli.py:158-251`) is concrete and shared; a subclass
  only needs to implement `build_command()` and optionally override
  `build_env()` / add `parse_output()`.
- `OpenHandsCLI` (`cli.py:253-402`) is the only concrete subclass today.
  Its own docstring says it "replaces the old per-provider
  ClaudeCLI/GeminiCLI/CodexCLI — one code path for every model"
  (`cli.py:257-259`) — per-provider CLI subclasses existed before and were
  deleted when the codebase consolidated onto OpenHands. Dead fossils of
  that era remain: `AgentMixin._get_ark_model()`
  (`ark/engines/__init__.py:80-99`, docstring references `claude --model`,
  zero callers) and `_cleanup_cli_state()`
  (`ark/engines/__init__.py:101-129`, still `pkill -f
  "claude.*--no-session-persistence"`).
- `get_cli_for_model(model, variant=None)` (`cli.py:405-408`) is the sole
  dispatch point and is currently unconditional: `return OpenHandsCLI(model,
  variant or model)`. This is the root cause of "only API works."
- The single call site is `AgentMixin.run_agent()`
  (`ark/engines/__init__.py:428`): `cli_runner = get_cli_for_model(self.model)`
  — called with no `variant`, so `OpenHandsCLI.model_variant` ends up equal
  to `self.model` (the full LiteLLM string) in practice.
- `Orchestrator.__init__` (`ark/orchestrator/core.py:130-132`) resolves
  `self.model` once from `--model` / `config["model"]` / a hardcoded
  default, and separately writes any explicit `model_variant` arg into
  `self.config["model_variant"]` (not an instance attribute).
- Credentials for the OpenHands path are pure env-var injection:
  `load_api_keys_into_env()` (`ark/llm_lite.py:47-73`) bridges
  `config["<provider>_api_key"]` into `os.environ["<PROVIDER>_API_KEY"]`,
  and `OpenHandsCLI.build_env()` (`cli.py:281-296`) reads that back into
  `LLM_API_KEY`/`LLM_MODEL` for the `openhands` subprocess. None of this
  applies to a subscription CLI, which authenticates via its own local
  session/token outside of `ANTHROPIC_API_KEY`-style env vars.
- The real hard gate is `check_dependencies()` (`ark/pipeline.py:618-672`,
  mixed into `Orchestrator` via `PipelineMixin`): `sys.exit(1)` if
  `openhands` is missing, if `model` has no `provider/` prefix, or if no key
  resolves for that provider. `ark doctor` (`ark/cli.py:4153-4306`) mirrors
  this as WARN-only, advisory checks (agent runtime at `cli.py:4248-4254`,
  API keys at `4256-4270`).
- The `ark new` wizard's Step 6 ("AI Model",
  `ark/cli.py:1341-1364`) only lets the user pick a LiteLLM model string; it
  always sets `model_variant = ""` ("Unified scheme: the full LiteLLM
  string lives in `model`; no separate variant" — `cli.py:1361`). The
  config dict assembled at `cli.py:1438-1456` has no runtime-selection
  field.
- `website/dashboard` (out of scope for this change, but worth knowing)
  contains a **half-built, disconnected** OAuth-subscription path for
  Claude/Gemini CLIs — `provision_claude_session()` /
  `api_keys_to_env()` mapping `claude_oauth_token` →
  `CLAUDE_CODE_OAUTH_TOKEN` (`website/dashboard/jobs.py:321-401`), and a
  working `verify_claude_cli()` (`website/dashboard/utils/verify.py:148-226`)
  — but `run_verification_suite()` explicitly skips both and the settings
  UI has no field for them. This confirms `CLAUDE_CODE_OAUTH_TOKEN` is
  already this codebase's chosen env var name for a portable Claude Code
  credential; this design reuses that name for consistency, but is
  otherwise independent of the dashboard and does not touch it.
- Test conventions: the e2e suite substitutes a fake `openhands` binary
  earlier on `PATH` (`tests/e2e/fake_openhands.py`) so the real
  `build_command`/`build_env`/`execute`/`parse_output` path runs against
  canned output. Unit tests for CLI-adjacent behavior use `monkeypatch` on
  env vars and on `ark.llm_lite`/module functions directly (see
  `tests/unit/test_model_selection.py`, `tests/unit/test_doctor.py`).

## Scope

In scope:
- Two new `AgentCLI` subclasses, `ClaudeCodeCLI` and `CodexCLI`, invoking
  the locally-installed `claude` / `codex` binaries in one-shot
  (non-interactive, non-resumed) mode — the same execution shape the 6
  pipeline agents already use today (fresh subprocess per call, no
  `--resume`).
- A new project-config field, `agent_runtime`, selecting between
  `openhands` (default, unchanged behavior), `claude_code`, `codex`.
- Auth resolution: prefer an optional long-lived token from config
  (injected as an env var), else fall back to whatever locally
  authenticated state the CLI already has on this machine (`claude
  login` / `codex login` run manually, out of band, before ARK is
  invoked).
- `ark doctor` and `check_dependencies()` gain runtime-aware checks.
- `ark new` wizard gains a runtime choice in Step 6.
- Config-only, project-scoped (matches the existing `model` field's
  granularity — global per project, not per-agent).

Out of scope (explicitly deferred, not silently dropped):
- The web dashboard / `website/dashboard` (a different, disconnected
  credential-storage system — see above). Not touched by this change.
- `ark/chat_agent.py`'s persistent `--resume` chat feature. The 6 pipeline
  agents never resume a session today, so neither `ClaudeCodeCLI` nor
  `CodexCLI` need to support it for v1.
- Fine-grained, event-level intervention parity (the pre-action guardrail
  system that inspects individual tool calls). `on_event` becomes a
  raw-line logger only for these two runtimes; the existing coarse
  protections (wall-clock timeout, blocking-command watchdog) still apply
  for free because they operate on the process tree, not on parsed event
  content.
- Per-token spend accounting / the cumulative spend-gate
  (`ark/engines/__init__.py:762-778`). Subscriptions are flat-fee; this
  gate becomes a no-op for these two runtimes. Token counts are logged as
  information only, when the CLI's output happens to report them.

## Design

### 1. New `AgentCLI` subclasses (`ark/engines/cli.py`)

```python
class ClaudeCodeCLI(AgentCLI):
    """Drive the locally-installed, subscription-authenticated `claude` CLI
    (Claude Code) in one-shot mode. No API key involved — auth comes from
    either an explicit long-lived token (build_env) or this machine's own
    `claude login` session."""

    def build_command(self, prompt, path_boundary, code_dir) -> list:
        task = f"[SYSTEM RULE] {path_boundary}\n\n{prompt}"
        cmd = ["claude", "-p", task, "--output-format", "stream-json",
               "--verbose", "--dangerously-skip-permissions"]
        if self.model_variant:
            cmd += ["--model", self.model_variant]
        return cmd

    def build_env(self, code_dir=None) -> dict:
        env = super().build_env()
        token = os.environ.get("ARK_CLAUDE_CODE_OAUTH_TOKEN")
        if token:
            env["CLAUDE_CODE_OAUTH_TOKEN"] = token
        return env

    def parse_output(self, stdout) -> dict:
        # Parse claude's stream-json events; extract the final assistant
        # message + usage numbers if present. Falls back to returning the
        # raw stdout as `result` if the stream doesn't parse as expected
        # (keeps the pipeline running even if the CLI's JSON shape drifts
        # across versions).
        ...

class CodexCLI(AgentCLI):
    """Drive the locally-installed, subscription-authenticated `codex` CLI
    in one-shot mode."""

    def build_command(self, prompt, path_boundary, code_dir) -> list:
        task = f"[SYSTEM RULE] {path_boundary}\n\n{prompt}"
        cmd = ["codex", "exec", task, "--json",
               "--dangerously-bypass-approvals-and-sandbox"]
        if self.model_variant:
            cmd += ["--model", self.model_variant]
        return cmd

    def build_env(self, code_dir=None) -> dict:
        env = super().build_env()
        token = os.environ.get("ARK_CODEX_OAUTH_TOKEN")
        if token:
            env["CODEX_OAUTH_TOKEN"] = token  # placeholder name — see Open Questions
        return env

    def parse_output(self, stdout) -> dict:
        ...  # same contract/fallback shape as ClaudeCodeCLI
```

Both reuse the inherited `execute()` unchanged — the timeout killer and
`_BlockingCommandWatchdog` are process-tree-based, not output-format-based,
so they apply with zero new code. `path_boundary` is folded into the prompt
text with the exact same "no native flag for this" trick `OpenHandsCLI`
already uses (`cli.py:270-271`), for consistency rather than inventing a
second mechanism.

`build_env()` reads the token from an `ARK_`-prefixed *process* env var
(itself populated from config by the orchestrator, see §3) rather than
reading `config` directly — `AgentCLI` subclasses have never taken a
`config` reference, and threading one in for two fields is more invasive
than bridging through `os.environ` the same way the OpenHands path already
bridges `*_api_key` fields.

### 2. Dispatch (`get_cli_for_model`, `cli.py:405-408`)

```python
def get_cli_for_model(model: str, variant: Optional[str] = None,
                       agent_runtime: str = "openhands") -> AgentCLI:
    if agent_runtime == "claude_code":
        return ClaudeCodeCLI(model, variant)
    if agent_runtime == "codex":
        return CodexCLI(model, variant)
    return OpenHandsCLI(model, variant or model)
```

The `openhands` branch is untouched byte-for-byte (`variant or model`,
exactly as today). Default parameter value `"openhands"` means any existing
caller that doesn't pass `agent_runtime` keeps exact current behavior —
this function has no other callers outside `ark/engines/` (confirmed by
grep), so this is a safe, fully backward-compatible signature change.

### 3. Wiring it up (`ark/orchestrator/core.py`, `ark/engines/__init__.py`)

- `core.py:130` area: add `self.agent_runtime = self.config.get("agent_runtime", "openhands")` right after `self.model` is resolved.
- Same neighborhood: if a `claude_oauth_token` / (codex equivalent) is
  present in config, export it to `os.environ["ARK_CLAUDE_CODE_OAUTH_TOKEN"]`
  (mirroring how `load_api_keys_into_env` already bridges config → env for
  the API-key path, but under an `ARK_`-prefixed name so it can't collide
  with a `CLAUDE_CODE_OAUTH_TOKEN` the user may have already exported
  globally for their own shell use — the orchestrator should only inject a
  *project-configured* token, never accidentally pick up an unrelated
  ambient one meant for something else).
- `run_agent()` call site (`ark/engines/__init__.py:428`):
  ```python
  if self.agent_runtime == "openhands":
      cli_runner = get_cli_for_model(self.model)          # unchanged
  else:
      cli_runner = get_cli_for_model(
          self.model, variant=self.config.get("model_variant") or None,
          agent_runtime=self.agent_runtime)
  ```
  Splitting the branch avoids touching the documented, deliberate existing
  behavior (the comment at `__init__.py:421-425` about *not* passing
  `config["model_variant"]` for OpenHands) — that hazard is specific to
  OpenHands' LiteLLM-string semantics and doesn't apply to the new runtimes,
  where `model_variant` is just a raw `--model` passthrough.
- Spend gate (`__init__.py:762-778`): skip when `self.agent_runtime !=
  "openhands"` (wrap the existing block in that condition) — subscriptions
  have no cumulative dollar cost to gate on.

### 4. Config schema (`config.example.yaml` + wizard)

New optional fields, documented in `config.example.yaml`:

```yaml
# Which backend actually runs the 6 pipeline agents.
#   openhands   — default; any LiteLLM provider via API key (see below)
#   claude_code — local `claude` CLI, Claude Pro/Max subscription
#   codex       — local `codex` CLI, ChatGPT subscription
agent_runtime: openhands

# Only used when agent_runtime is claude_code/codex: which underlying model
# to request from that CLI (passed through as --model). Leave blank to use
# the CLI's own default.
model_variant: ""

# Only used when agent_runtime: claude_code. Optional — a portable,
# non-interactive credential from `claude setup-token`. If unset, ARK relies
# on this machine already being logged in (`claude login`).
claude_oauth_token: ""
```

`model`/`<provider>_api_key` fields stay exactly as-is and simply go unused
when `agent_runtime` isn't `openhands` — no removal, no migration needed,
switching back is a one-line edit.

Wizard (`ark/cli.py`, Step 6 `_cmd_new_wizard`): before the existing model
list, ask which runtime to use. If `claude_code`/`codex`, skip straight to
an (optional) model-override prompt and an (optional, Claude-only) token
prompt, and do not touch the API-key steps at all. Assemble
`agent_runtime`/`claude_oauth_token` into the config dict alongside the
existing keys (`cli.py:1438-1456`).

### 5. Validation

- `ark doctor` (`cli.py:4248-4270` neighborhood): two new WARN-only checks,
  same style as the existing LaTeX check — `claude`/`codex` on PATH, and (if
  found) a functional smoke call reusing the isolated-HOME-plus-tiny-prompt
  technique already proven in `website/dashboard/utils/verify.py:148-226`.
- `check_dependencies()` (`ark/pipeline.py:618-672`): branch at the top —
  `claude_code`/`codex` runtimes check their own binary via
  `shutil.which()` and `sys.exit(1)` with a clear message if absent, and
  **skip** the `ANTHROPIC_API_KEY`/provider-key check entirely (not
  applicable). The trailing `self._check_latex_dependencies()` call stays
  unconditional — LaTeX is needed regardless of which agent runtime wrote
  the paper.

### 6. Output parsing and failure handling

`parse_output()` must never raise: on any JSON-shape surprise, fall back to
returning the full raw stdout text as `result` with `usage=None` — the same
philosophy `OpenHandsCLI.parse_output()` already applies (best-effort
extraction, never crash the pipeline over a parsing miss). This matters more
here than for `OpenHandsCLI` because `claude`/`codex` output formats are
external, less-documented-for-this-purpose, and more likely to drift across
CLI versions than OpenHands' own JSONL contract.

## Known limitations (recorded, not hidden)

- No fine-grained, per-tool-call intervention for agents running under
  `claude_code`/`codex` — only wall-clock timeout and the blocking-command
  watchdog apply.
- No persistent/resumed session support (the separate `chat_agent.py`
  feature is untouched and unavailable under these runtimes).
- CLI flags (`--dangerously-skip-permissions`, `--output-format
  stream-json`, `--dangerously-bypass-approvals-and-sandbox`, etc.) are
  based on current knowledge of these tools and must be reverified against
  the actually-installed binaries at implementation time (`claude --help`,
  `codex exec --help`) — see Open Questions.

## Open questions to resolve during implementation

1. Exact current flags for non-interactive/no-approval execution and
   streaming JSON output on the installed `claude` and `codex` binaries —
   verify with `--help` before finalizing `build_command()`.
2. Whether Codex CLI has any equivalent of `claude setup-token` (a portable,
   non-interactive long-lived credential). If not, `CodexCLI` supports only
   the "this machine is already logged in" path for v1 (no
   `codex_oauth_token` config field is added), and this doc's placeholder
   `CODEX_OAUTH_TOKEN` env var name is dropped.

## Testing (approach only — execution left to implementation/verification)

- Unit tests (`tests/unit/`): `build_command`/`build_env` for both new
  classes under token-present/absent and model_variant-present/absent
  combinations; `get_cli_for_model` dispatch including the
  no-`agent_runtime`-key backward-compatibility case; `parse_output`
  against a real captured sample (grabbed by actually running the installed
  CLI once) plus the malformed-input fallback path.
- Follows existing conventions: prefer real subprocess execution against a
  fake binary placed on `PATH` (as `tests/e2e/fake_openhands.py` does)
  over mocking `subprocess.Popen` directly, where practical.
- `check_dependencies()`/`ark doctor` changes get the same treatment as
  `tests/unit/test_doctor.py` — invoke the real command with env
  overrides, assert on printed WARN/PASS/FAIL lines.
- A real subscription can't be exercised in CI. Final verification is a
  manual smoke run against the user's own already-authenticated `claude`
  and `codex` installs.
