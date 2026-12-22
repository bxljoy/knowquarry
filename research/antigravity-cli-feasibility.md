# Antigravity CLI (`agy`) Feasibility & Implementation Contract (XIA-110)

**Date:** 2026-12-22 (revised with maintainer-approved modified Option B)
**Linear issues:** Parent [XIA-107](https://linear.app/xiaoleibao/issue/XIA-107), Discovery [XIA-110](https://linear.app/xiaoleibao/issue/XIA-110), Adapter [XIA-109](https://linear.app/xiaoleibao/issue/XIA-109), UX [XIA-111](https://linear.app/xiaoleibao/issue/XIA-111), Acceptance Plan [XIA-108](https://linear.app/xiaoleibao/issue/XIA-108), Integration [XIA-112](https://linear.app/xiaoleibao/issue/XIA-112)
**Decision record:** [ADR 0009](../docs/adr/0009-antigravity-cli-runtime.md)
**Status:** **Interface frozen & approved for parallel offline implementation (XIA-109, XIA-111) behind fail-closed `UNAVAILABLE` gate.** Unrestricted live dispatch remains blocked pending preventive tool containment and global customization isolation verification in XIA-108 / XIA-112.

---

## 1. Evidence & Non-Inference Verification Log

All checks were performed on macOS (arm64) on 2026-12-22 against the locally installed official `agy` binary (`/Users/<user>/.local/bin/agy`) and raw Markdown mirrors of official `antigravity.google` docs plus `https://antigravity.google/schemas/v1/settings.json`.

- **Zero live inference:** No `agy -p` / `--print` / `--input-format stream-json` inference turn was executed.
- **Zero personal config edits or credential reads:** KnowQuarry never opened `~/.gemini/`, `settings.json`, or the OS keyring.
- **PII redaction:** Email addresses printed by `agy login --status` are redacted to `[EMAIL]`.

| Diagnostic command | Environment | Observed result |
|---|---|---|
| `agy --version` | Sandboxed / minimal env | Initially `1.6.1`; observed background self-update to `1.6.2` between read-only invocations (flag surface identical). |
| `agy --help` & `agy <subcmd> --help` | Sandboxed | Verified all flags across top-level CLI and `login`, `models`, `usage`, `server`, `conversations`, `mcp`, `plugin`, `agent`, `acp`, `changelog`. |
| `AGY_HOME=/tmp/... XDG_CONFIG_HOME=/tmp/... agy login --status` | Sandboxed | Exit `1`: still attempted to read `$HOME/.gemini/config/config.json` and `$HOME/.gemini/antigravity-unified-session`. **Proves `agy 1.6.2` ignores `AGY_HOME` and `XDG_CONFIG_HOME`.** |
| `agy login --status` | Minimal allowlisted env (`HOME`, `TMPDIR`, `PATH`, `USER`, `LOGNAME`, `NO_COLOR=1`, `AGY_CLI_GRAPHICS=off`, `AGY_CLI_OSC94=off`; no API/cloud env vars) | Exit `0`: `Signed in as [EMAIL] (Google OAuth).` (plain text, no `--json` flag, no plan tier). |
| `agy --settings '{"modelProvider":"gemini"}' login --status` | Minimal env (no `GEMINI_API_KEY`) | Exit `1`: `Error: modelProvider is set to "gemini" in settings.json, but the GEMINI_API_KEY environment variable is not set...`. Proves `login --status` catches configured API-key mode. |
| `agy --no-server --settings <tmp/settings.json> usage --json` | Minimal env, empty temp `cwd`, 12-key isolation settings JSON | Exit `0`, empty `stderr`. Returns single-line JSON envelope (`status: "SUCCESS"`, `num_turns: 0`, `usage` all zeros) with `command.name == "usage"` and `command.data.groups`: `Gemini Models` (`gemini-weekly`, `gemini-5h`) and `Claude and GPT models` (`3p-weekly`, `3p-5h`). |
| `agy --no-server --settings <tmp/settings.json> models` | Minimal env, empty temp `cwd`, non-TTY pipe | Exit `0`, empty `stderr`. Clean tab-separated `slug\tDisplay Name` lines (23 entries: `gemini-4-neon-{high,xhigh,medium,low}`, `gemini-4-carbon-{medium,high,low}`, `gemini-helium-{high,xhigh,medium,low}`, `gemini-4-hydrogen-{high,xhigh,medium,low}`, `gemini-pro-orchestrator*`, `claude-{opus,sonnet}-5-5-*`). |
| `agy --no-server --settings <untrusted|trusted> agents` in `<tmp/work>` containing `.agents/agents/knowquarry-no-tools.md` (`excludeDefaultComponents: true`, `tools: []`, `mainAgent: true`) | Minimal env, private `0o700` temp dir | Untrusted: empty stdout (blocked by workspace trust). With session-only `"trustedWorkspaces": ["<tmp/work>"]` in `--settings`: Exit `0`, stdout `knowquarry-no-tools`. **Proves per-task zero-tool custom main agent is discoverable without editing global settings.** |

---

## 2. Profile/Configuration Isolation & OS-Level Isolation Investigation

### 2.1 Supported `agy` profile & configuration isolation

| Mechanism | Supported in `agy 1.6.2`? | Findings & boundaries |
|---|---|---|
| `AGY_HOME` / `XDG_CONFIG_HOME` relocation | **No** | Empirically ignored by `agy 1.6.2`; `$HOME/.gemini/` is always used for credentials and global customizations. |
| `--settings <tmp/settings.json>` | **Yes (session-only)** | Validated against `schemas/v1/settings.json`, never saved to disk. Controls `modelProvider`, `useG1Credits`, `agentMode`, `toolPermission`, `allowNonWorkspaceAccess`, `enableTerminalSandbox`, `disableSlashCommands`, `sharedServer`, `trustedWorkspaces`, and `permissions.deny`. Nested-object merge vs. replace semantics with disk `settings.json` remain to be verified in XIA-112. |
| Custom main agent (`--agent knowquarry-no-tools`) in `<tmp/work>/.agents/agents/knowquarry-no-tools.md` | **Yes (discovered via transient `trustedWorkspaces`)** | Per `docs/subagents.md`, `excludeDefaultComponents: true` with `tools: []` omits default system prompt sections and default tools so only the agent body and explicit `tools` list apply. **Open XIA-112 verification:** confirm that a live headless turn reports `init.tools == []`, refuses all built-in tools (including `search_web`, `invoke_subagent`, `schedule`, `generate_image`, `run_workflow`), and determine whether global `~/.gemini/config/` hooks, MCP servers, rules, skills, and plugins are suppressed or still loaded. |
| `agy acp` (`--include-default-customizations=false`) | **Not suitable** | Still loads `~/.gemini/config/hooks.json` and `mcp_config.json`, lacks `--json-schema` and `--tools ""`, and overriding `--gemini-dir` breaks native session lookup. |

### 2.2 Practical OS-level isolation assessment

| Platform / mechanism | What it CAN preventively isolate | Hard limits & tradeoffs |
|---|---|---|
| **macOS `sandbox-exec` (Seatbelt SBPL)** (`/usr/bin/sandbox-exec` present) | Can deny read access to global customization paths (`~/.gemini/config/{hooks.json,mcp_config.json,plugins,rules,skills,agents}`, `~/.gemini/{AGENTS.md,GEMINI.md,skills}`, `~/.gemini/antigravity-cli/skills`, `~/.agents/skills`) and user data (user workspaces, `~/.ssh`, `~/.config`), and deny `process-exec` outside `agy`, while keeping `~/.gemini/antigravity-unified-session`, `~/.gemini/config/config.json`, `~/.gemini/antigravity-cli/`, Keychain IPC, `<tmp>`, and HTTPS working. | (1) Deprecated by Apple; (2) **cannot nest** with `agy --sandbox` (`sandbox_init` fails inside an already-sandboxed process); (3) **cannot block server-side tools** (`search_web`, `generate_image`) running over `agy`'s own permitted HTTPS channel; (4) brittle if future auto-updated `agy` binaries read new paths under `~/.gemini/`. |
| **Linux `bwrap` (bubblewrap / unprivileged mount namespaces)** | Can bind-mask empty read-only dirs/`/dev/null` over `~/.gemini/config/{hooks.json,mcp_config.json,plugins,rules,skills,agents}` and `~/.gemini/{AGENTS.md,GEMINI.md,skills}` / `~/.agents/skills`, and hide user workspaces without editing `$HOME`. | (1) Optional external dependency (not universally installed); (2) blocked in containers without unprivileged user namespaces; (3) **cannot block server-side tools** over `agy`'s HTTPS channel; (4) nested namespace interaction with `agy --sandbox` must be tested. |
| **Windows** | No drop-in CLI wrapper equivalent; AppContainer requires Win32/COM setup and Windows 11 24H2+ (Aug 2026 update). | Same HTTPS server-side-tool limitation; high maintenance cost. |

### 2.3 Resulting layered containment strategy (and strict terminology rule)

1. **Preventive layer 1 (primary, cross-platform, verified in XIA-112):** Per-task custom no-tool agent (`--agent knowquarry-no-tools`, `excludeDefaultComponents: true`, `tools: []`) in KnowQuarry's private empty `0o700` temp workspace, trusted transiently via `--settings` `trustedWorkspaces: [<tmp/work>]`, paired with adapter-side enforcement requiring `init.tools == []` and `init.agent == "knowquarry-no-tools"`.
2. **Preventive layer 2 (policy defense-in-depth, always on):** Transient `--settings` denying all 6 `permissions` namespaces (`command(*)`, `read_file(*)`, `write_file(*)`, `read_url(*)`, `execute_url(*)`, `mcp(*)`), `agentMode: ""`, `toolPermission: "strict"`, `allowNonWorkspaceAccess: false`, `enableTerminalSandbox: true`, `disableSlashCommands: true`, `modelProvider: ""`, `useG1Credits: false`, plus `--sandbox`, `--disable-slash-commands`, `--no-server`, and stripped API/ADC env.
3. **Optional preventive layer 3 (XIA-112 fallback if layer 1 does not suppress global customizations):** Evaluate scoped OS-level customization-path masking (`sandbox-exec` on macOS / `bwrap` on Linux) only if XIA-112 shows global `~/.gemini/config/` hooks, MCP servers, rules, skills, or plugins still execute under `--agent knowquarry-no-tools`.
4. **Post-execution output rejection (NOT preventive containment):** `stream-json` inspection rejects any run emitting `step_type == "tool"`, `tool_name`, `tool_info`, or `subagent_info` (`ErrorCode.TOOL_USE_DETECTED`) and publishes nothing. **All docs, code comments, and UI copy must explicitly state that post-execution detection does not prevent side effects during the run.**

---

## 3. Capability & Isolation Matrix (Revised)

| Dimension | `claude-plan` (≥2.1.285) | `codex` | `agy` (`1.6.1`–`1.6.2`) | Live-Dispatch Gate Status |
|---|---|---|---|---|
| **Preventive tool disabling** | ✅ `--tools ""` | ⚠️ None (`--sandbox read-only`) | 🟡 Candidate: `--agent knowquarry-no-tools` (`excludeDefaultComponents: true`, `tools: []`) + `init.tools == []` check + 6-namespace `permissions.deny` | **BLOCKER** until verified on live synthetic turn (XIA-112) |
| **Post-execution tool rejection** | ✅ Single-turn JSON | ✅ JSONL `TOOL_ITEMS` | ✅ `stream-json` `step_type == "tool"` / `tool_info` / `subagent_info` (`TOOL_USE_DETECTED`). *Output rejection only—never claimed as preventive containment.* | Implemented in XIA-109 |
| **Global hooks, MCP, rules, skills, plugins** | ✅ `--safe-mode --setting-sources "" --strict-mcp-config` | ✅ `--ignore-user-config --ignore-rules` | 🟡 Unverified whether `excludeDefaultComponents: true` suppresses `~/.gemini/config/` hooks/MCP/rules/skills/plugins; OS path-masking evaluated as fallback | **BLOCKER** until verified (XIA-108 / XIA-112) |
| **Local conversation persistence** | ✅ `--no-session-persistence` | ✅ `--ephemeral` | ℹ️ Persists to `~/.gemini/antigravity-cli/brain/<id>/` & Agent View. **Accepted with clear pre-send disclosure; never claim ephemeral execution.** | Accepted (disclose in XIA-111) |
| **Subscription auth & billing-route verification** | ✅ `auth status --json` (`claude.ai` + `firstParty`) | ✅ `login status` + `forced_login_method="chatgpt"` | ✅ Stripped API/ADC env + `login --status` (catches `modelProvider: "gemini"`) + `usage --json` (`gemini-weekly` + `gemini-5h`). Pro vs. Ultra distinction **not required**; Workspace Team JSON shape to verify in XIA-112. | Verify Workspace Team shape (XIA-112) |
| **Credit-overage behavior** | ⚠️ Account-side only + disclosed | ⚠️ Account-side only + disclosed | 🟡 Transient `--settings '{"useG1Credits": false}'` accepted + explicit pre-send disclosure; override precedence vs. disk/App toggle to verify in XIA-112. | Verify precedence (XIA-112) |
| **Single-turn & structured JSON schema** | ✅ `--max-turns 1 --json-schema` | ✅ `--output-schema` | ✅ `--input-format stream-json` (1 user msg + EOF) + `--output-format stream-json` + `--json-schema <file>` + `num_turns == 1` check | Verify schema `span` shape (XIA-112) |
| **Internal retries & CLI auto-updates** | ✅ 5 retry env vars + `DISABLE_AUTOUPDATER=1` | ⚠️ Undocumented | ℹ️ Documented limitations (observed `1.6.1` → `1.6.2` self-update; Go client retries transient SSE errors). KnowQuarry never retries or switches providers. | Documented limitation |
| **Official terms for headless use** | ⚠️ Open question (ADR 0005) | ⚠️ Trusted private infra | ✅ Expressly permitted by official FAQ (`agy -p` headless / tool / subagent); raw proxy & credential reuse prohibited | **PASS** |

---

## 4. Frozen Implementation Contract — Runtime Adapter (XIA-109)

Target module: `src/knowquarry/antigravity.py` (separate worktree; fake-provider tests only; zero edits to TUI, `engines.py` UI copy, shared docs, or release files).

### 4.1 Constants & Public Interface (XIA-100 task-neutral compatible)

```python
LABEL = "Antigravity"
IDENTITY = "antigravity/1"  # Register in tests/test_identity.py CONTRACTS
MINIMUM_VERSION = (1, 6, 1)
STATUS_TIMEOUT = 30
MODELS_TIMEOUT = 30
MESSAGE_LIMIT = 500
AGENT_NAME = "knowquarry-no-tools"

# Fail-closed gate: MUST stay non-empty in XIA-109 until XIA-112 safety validation passes
# and the maintainer explicitly authorizes clearing it.
UNAVAILABLE: str | None = (
    "Antigravity live dispatch is disabled pending tool-containment and isolation validation (ADR 0009)."
)

KEYS = (
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "GOOGLE_GEMINI_BASE_URL",
    "AGY_ADC_AUTH",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "GOOGLE_CLOUD_PROJECT",
    "GOOGLE_CLOUD_QUOTA_PROJECT",
    "GOOGLE_CLOUD_LOCATION",
    "GOOGLE_GENAI_USE_VERTEXAI",
    "GOOGLE_GENAI_USE_ENTERPRISE",
)

PREFERRED_MODELS = (
    "gemini-4-neon",
    "gemini-4-carbon",
    "gemini-helium",
    "gemini-4-hydrogen",
)
SUPPORTED_EFFORTS = ("low", "medium", "high", "xhigh", "max")
USAGE_FIELDS = (
    "input_tokens",
    "output_tokens",
    "thinking_tokens",
    "cache_read_tokens",
    "total_tokens",
)
```

Required public functions and dataclasses:

- `failure(code: ErrorCode, message: str) -> RuntimeFailure`
- `supported(version: str | None) -> bool` — parses SemVer `(\d+)\.(\d+)\.(\d+)` and requires `>= MINIMUM_VERSION`.
- `parse_models_output(text: str) -> dict[str, tuple[str, ...]]` — parses piped `agy models` lines (`slug\tLabel` or first whitespace token):
  - Accepts only first-party single-model Gemini slugs matching `^(gemini-[a-z0-9._-]+)-(low|medium|high|xhigh|max)$` where `"orchestrator"` is not in base slug.
  - Excludes `gemini-pro-orchestrator*` and third-party models (`claude-*`, `gpt-*`, etc.).
  - Returns ordered `{base_slug: tuple_of_efforts_in_SUPPORTED_EFFORTS_order}`.
- `model_catalog() -> dict[str, tuple[str, ...]]` — runs `[exe, "--no-server", "--settings", settings_path, "models"]` inside `task_directory` + `environment_for`; returns `{}` on any failure (zero inference).
- `list_models() -> list[str] | None` — `list(model_catalog()) or None`.
- `model_efforts(model: str | None) -> tuple[str, ...]` — returns `model_catalog().get(model, ())` (never guesses efforts for unknown models).
- `recommended_model(listed: Sequence[str] | None = None) -> str | None` — first slug in `PREFERRED_MODELS` present in `listed`, else `None` (on paid Google AI plans, selects `gemini-4-neon`).
- `model_problem(model: str | None) -> str` — validates `model_identifier(model)`, requires `model.startswith("gemini-")`, rejects `"orchestrator"`, and rejects effort-suffixed slugs with an actionable hint (`"Choose a base Gemini model such as gemini-4-neon and set reasoning effort separately."`).
- `resolve_model_slug(model: str, effort: str | None, catalog: dict[str, tuple[str, ...]]) -> str` — requires `model in catalog` and `effort in catalog[model]`; returns `f"{model}-{effort}"`, else raises `RuntimeFailure(LABEL, ErrorCode.INVALID_OPTIONS, ...)`.
- `environment_for(executable: str, root: Path) -> dict[str, str]` — allowlisted minimal env:
  - `HOME`: `str(Path.home())` (never read by KnowQuarry)
  - `TMPDIR`: `str(root / "tmp")`
  - `PATH`: `os.pathsep.join([os.path.dirname(executable), os.defpath])`
  - `NO_COLOR`: `"1"`, `AGY_CLI_GRAPHICS`: `"off"`, `AGY_CLI_OSC94`: `"off"`
  - Passthrough if present: `USER`, `LOGNAME` (and on Linux only: `XDG_RUNTIME_DIR`, `DBUS_SESSION_BUS_ADDRESS` when present for keyring). Never passes `KEYS`, `CLAUDE_*`, `ANTHROPIC_*`, `OPENAI_*`, `CODEX_*`, or proxy vars.
- `write_no_tool_agent(work: Path) -> Path` — creates `<work>/.agents/agents/knowquarry-no-tools.md` (`0o600` in `0o700` dirs) with:
  ```markdown
  ---
  name: knowquarry-no-tools
  description: Bounded no-tool structured analysis agent for KnowQuarry.
  mainAgent: true
  subagent: false
  excludeDefaultComponents: true
  tools: []
  ---

  Return only the requested structured JSON output based solely on the user message. Never call tools or request additional data.
  ```
- `transient_settings(work: Path | None = None) -> dict` — session-only settings written to `root / "settings.json"` (`0o600`):
  ```json
  {
    "modelProvider": "",
    "useG1Credits": false,
    "agentMode": "",
    "toolPermission": "strict",
    "allowNonWorkspaceAccess": false,
    "enableTerminalSandbox": true,
    "disableSlashCommands": true,
    "notifications": false,
    "sharedServer": "off",
    "showTips": false,
    "showFeedbackSurvey": false,
    "trustedWorkspaces": ["<str(work) when work is provided>"],
    "permissions": {
      "allow": [],
      "ask": [],
      "deny": [
        "command(*)",
        "read_file(*)",
        "write_file(*)",
        "read_url(*)",
        "execute_url(*)",
        "mcp(*)"
      ]
    }
  }
  ```
- `login_state(executable, environment, cwd, settings_path) -> str` — returns one word only (`"google_ai_plan"`, `"signed_out"`, `"api_or_cloud"`, `"other_plan"`, `"unknown"`); raw output and email never leave this function:
  1. Run `[executable, "login", "--status"]` **without** `--settings` (timeout `30s`). If output mentions `modelProvider`, `GEMINI_API_KEY`, `API key`, or `ADC` -> `"api_or_cloud"`. If `returncode != 0` or not logged in -> `"signed_out"`. Require `returncode == 0` and `"google oauth"` in lowercased output, else `"unknown"`.
  2. Run `[executable, "--no-server", "--settings", str(settings_path), "usage", "--json"]` (timeout `30s`). Parse JSON (`status == "SUCCESS"`, `command.name == "usage"`). If unavailable/API-key -> `"api_or_cloud"`. If group names/descriptions mention `"workspace ai credits"`, `"gemini teams"`, or `"pay-as-you-go"` -> `"other_plan"`. Require `"Gemini Models"` group containing both `"gemini-weekly"` and `"gemini-5h"` buckets -> `"google_ai_plan"`; weekly-only -> `"other_plan"`; otherwise -> `"unknown"`.
- `detect() -> dict` — returns `{"installed": bool, "version": str | None, "supported": bool, "login": str, "unused_key": bool}` (zero inference).
- `check_login(executable, environment, cwd, settings_path) -> None` — fails closed with `ErrorCode.AUTH_MISMATCH` unless `login_state(...) == "google_ai_plan"`.
- `@dataclass(frozen=True) class Options`:
  - `model: str`, `reasoning_effort: str`, `auth_mode = "google-plan"`, `billing = "google_ai_plan"`.
  - `Options.from_args(args)`: enforces `--allow-remote` (`CONSENT_REQUIRED`), rejects `--auth`, `--allow-paid-api`, `--max-budget-usd` (`INVALID_OPTIONS`), validates `model_problem(args.model)`, requires explicit `reasoning_effort` in `SUPPORTED_EFFORTS` (`INVALID_OPTIONS`).
  - `details()`: includes `auth_mode`, `billing`, `requested_model`, `effective_model_slug` (`f"{self.model}-{self.reasoning_effort}"`), `requested_budget_usd: None`, `requested_reasoning_effort`, `effective_reasoning_effort`.
  - `empty_telemetry()`: `{"billing": self.billing, "cost_usd": None, "duration_ms": None, "turns": None, "usage": None, "provider_message": None}`.
  - `argv(executable, schema_path, settings_path, model_slug, timeout)`:
    ```python
    [
        executable,
        "--no-server",
        "--agent", AGENT_NAME,
        "--input-format", "stream-json",
        "--output-format", "stream-json",
        "--json-schema", str(schema_path),
        "--model", model_slug,
        "--sandbox",
        "--disable-slash-commands",
        "--settings", str(settings_path),
        "--print-timeout", f"{max(1, int(timeout))}s",
    ]
    ```
- `analyze(options, profile, skill, context, timeout, record) -> dict` — wraps `Task(skill + "\n\nLearning profile\n" + json.dumps(profile, ensure_ascii=False), RESPONSE_SCHEMA, context, limit=None)` and calls `call(..., rules=RULES)`. (Use `codex.RESPONSE_SCHEMA` nullable `span` stripped post-parse, or `claude_code.RESPONSE_SCHEMA` once XIA-112 confirms schema support; freeze in `IDENTITY`.)
- `call(options, task: Task, timeout, record, *, rules=TASK_RULES) -> dict` — calls `task.prepared(LABEL, rules)`, encodes one NDJSON `user` event on `stdin` with two text blocks (trusted `rules + instructions`, and delimited `<untrusted_input_json>\n...\n</untrusted_input_json>`), and calls `run_task(...)`.
- `run_task(options, stdin_bytes, schema_object, timeout, record) -> dict`:
  - Fail closed on `UNAVAILABLE` (`ENGINE_UNAVAILABLE`) before touching PATH or subprocesses.
  - Check `shutil.which("agy")` (`EXECUTABLE_MISSING`).
  - Create `task_directory("knowquarry-antigravity-")`; write `no-tool agent`, `settings.json` (`0o600`), `schema.json` (`0o600`).
  - Verify `--version >= MINIMUM_VERSION` (`RUNTIME_OUTDATED`).
  - Verify `check_login(...)` (`AUTH_MISMATCH`).
  - Discover catalog and verify `slug = resolve_model_slug(...)` (`INVALID_OPTIONS`).
  - Run `run_process(LABEL, argv, stdin_bytes, timeout, environment, work, b"", record)`.
  - Parse output via `parse_stream(raw, slug, options, record)`. Never invoke automatic retries or provider fallbacks.

### 4.2 `stream-json` Parsing & Strict Failure Order

`parse_stream(raw, expected_slug, options, record)`:

1. Parse every non-empty line as JSON object (`dict`); any parse failure -> `ErrorCode.INVALID_RESPONSE`.
2. **`init` event** (at most one):
   - If `init.agent` is present and `!= AGENT_NAME` -> `ErrorCode.PROVIDER_ERROR`.
   - If `init.model` is present and `!= expected_slug` -> `ErrorCode.PROVIDER_ERROR`.
   - If `init.tools` is present and non-empty (`bool(init["tools"])`) -> `ErrorCode.TOOL_USE_DETECTED` (`"Antigravity exposed tools despite no-tool agent isolation; result rejected."`). *(Fail-closed preventive-containment assertion!)*
3. **`step_update` events**:
   - Any event with `step_type == "tool"`, or non-empty `tool_name`, `tool_info`, or `subagent_info` -> `tool_used = True`. *(Post-execution rejection guard only—not preventive containment.)*
4. **`result` event** (exactly one):
   - `turns`: int `>= 0`, else `None`.
   - `duration_ms`: `round(duration_seconds * 1000)` if valid finite number `>= 0`, else `None`.
   - `usage`: extract `counts(result.get("usage"), USAGE_FIELDS)` **only when `turns` is an int `>= 1`**; otherwise `None` (never conflate unavailable/zero-turn error telemetry with `0`).
   - `provider_message`: redacted via `without_account_details(redact(...), MESSAGE_LIMIT)`.
   - Always `cost_usd = None`.
5. **Failure precedence (fail closed even on exit code `0`):**
   - `tool_used` or non-empty `init.tools` -> `ErrorCode.TOOL_USE_DETECTED`
   - `init` agent/model mismatch -> `ErrorCode.PROVIDER_ERROR`
   - `result.status != "SUCCESS"`:
     - `CANCELED` / `INTERRUPTED` -> `ErrorCode.CANCELLED`
     - `QUOTA` regex (`quota|rate limit|usage limit|limit reached|too many requests|resource_exhausted|\b429\b|ai credits|credit balance`) -> `ErrorCode.QUOTA_EXHAUSTED`
     - `SIGN_IN` regex (`authentication required|not logged in|unauthenticated|login expired|invalid credentials|access disabled|\b401\b|\b403\b`) -> `ErrorCode.AUTH_REJECTED`
     - `TIMEOUT` regex or exit code `3` -> `ErrorCode.TIMEOUT`
     - Else -> `ErrorCode.PROVIDER_ERROR`
   - Exit code `3` -> `ErrorCode.TIMEOUT`; other non-zero exit -> `ErrorCode.PROCESS_FAILED`
   - Missing `result` event, `turns != 1`, or non-dict `structured_output` -> `ErrorCode.INVALID_RESPONSE`
   - Return `result["structured_output"]`.

### 4.3 Required Fake-CLI Tests for XIA-109 (`tests/fake_antigravity.py`, `tests/test_antigravity.py`)

Cover every XIA-109 acceptance case offline (with `UNAVAILABLE` monkeypatched to `None` inside adapter execution tests, plus dedicated test asserting real default `UNAVAILABLE` blocks every entry point):
- Success for both `analyze()` and `call()` (Ask), verifying `run.json` (`cost_usd: None`, `usage`, `effective_model_slug`, `runtime_version`, `local_wall_ms`) and `settings.json`/`knowquarry-no-tools.md` generation + temp cleanup.
- Fail-closed `UNAVAILABLE` blocks `analyze()`, `call()`, `run_task()`.
- Non-empty `init.tools` rejected (`TOOL_USE_DETECTED`); `init.agent` or `init.model` mismatch rejected (`PROVIDER_ERROR`).
- Post-hoc `step_type == "tool"` / `subagent_info` rejected (`TOOL_USE_DETECTED`) even with `status: "SUCCESS"` and exit `0`.
- Malformed/truncated NDJSON, missing `result`, non-dict `structured_output`, `num_turns != 1` (`INVALID_RESPONSE`).
- Non-`SUCCESS` statuses (`ERROR`, `CANCELED`, `INTERRUPTED`, `INVALID`, `WAITING`, `RUNNING`) even with exit `0`; zero-turn error usage normalized to `None` (never `0`).
- Missing executable (`EXECUTABLE_MISSING`), version `< 1.6.1` (`RUNTIME_OUTDATED`), auth/billing failures (`AUTH_MISMATCH`: signed out, `modelProvider="gemini"`, API/cloud/Enterprise, Free/Plus weekly-only, Workspace PAYG/Team indicators).
- Model validation: Orchestrator refused, third-party Claude refused, suffixed slug refused, missing effort refused, model missing from catalog refused before dispatch.
- Timeout (wall-clock & exit `3`), cancel (`threading.Event`) with process-group `SIGKILL`, `QUOTA_EXHAUSTED` with zero retries, `AUTH_REJECTED`, `OUTPUT_LIMIT`, `INPUT_TOO_LARGE`, workspace lock (`BUSY`).
- Redaction of email/UUID/account IDs in `provider_message` and `stderr.txt`; zero private workspace paths in `argv`/`stdin`/temp dir.
- Cache hits invoke zero subprocesses; `tests/test_identity.py` & `tests/test_runtime_golden.py` prove prior `codex`/`claude-plan`/`claude-code` identities byte-identical.

---

## 5. Frozen Implementation Contract — Engine UX & Settings (XIA-111)

Target modules: `config.py`, `engines.py`, `services.py`, `cli.py`, `analysis_ui.py`, `ui.py` (and Ask UI after XIA-102 merges). Separate worktree; fake/stub probes only; zero edits to `antigravity.py` or shared docs.

### 5.1 Engine Registry & Honest Consent / Persistence / Billing Copy (`engines.py`)

```python
"antigravity": Engine(
    adapter=antigravity,
    name="Antigravity",
    choice="Antigravity with your Google AI plan",
    route="Google via Antigravity",
    sign_in="Google Account login",
    billing="Your Google AI plan and its limits",
    terms=(
        "This uses your Google Account login and Antigravity plan limits, not API-key "
        "billing. If AI credit overages are enabled in your Google account or Antigravity "
        "settings, Antigravity may use AI credits after the plan limit. Antigravity saves "
        "each run locally in its CLI conversation history (not ephemeral)."
    ),
    models=(),  # Populated only from verified `agy models` discovery; never hardcoded.
    default_model="",  # Disables "Provider default"; default resolved dynamically (Gemini Neon at Medium).
    disclosure=(
        "Analyses you start will send that transcript to Google through your Antigravity "
        "CLI account. You'll be asked before each one. Your Google AI plan's usage limits "
        "apply, AI credit overages may apply if enabled in your account, and Antigravity "
        "saves each run locally in its CLI conversation history."
    ),
    sign_in_button="Sign in with Google (agy login)",
    sign_in_command=("agy", "login"),
)
```

> **Required disclosure invariants:**
> - **Never** claim ephemeral execution; explicitly disclose local CLI conversation persistence (`~/.gemini/antigravity-cli/` / Agent View).
> - **Never** promise zero cost or claim "Ultra" tier.
> - **Never** claim post-execution tool detection is preventive containment.

### 5.2 Readiness States (`engines.py` `_antigravity(facts)`)

`engines.readiness("antigravity", facts)` checks `blocked("antigravity")` first (surfacing `UNAVAILABLE` while the fail-closed gate is active), then classifies:

| `facts` state | `ready` | `detail` | `hint` |
|---|---|---|---|
| `not installed` | `False` | `"Antigravity CLI isn't installed."` | `"Install the official Antigravity CLI (https://antigravity.google/docs/install/?tab=cli), then sign in with `agy login`."` |
| `not supported` | `False` | `"Antigravity CLI is too old, or its version couldn't be read."` | `"Update it with `agy update` (requires 1.6.1 or later)."` |
| `login == "signed_out"` | `False` | `"Antigravity isn't signed in."` | `"Sign in with your Google Account through `agy login`."` |
| `login == "api_or_cloud"` | `False` | `"Antigravity is configured for an API key, Google Cloud project, or ADC rather than a personal Google AI plan."` | `"Check `agy login --status`, `agy usage`, and your Antigravity CLI settings. KnowQuarry never uses API or cloud billing here."` |
| `login == "other_plan"` | `False` | `"Antigravity isn't signed in with an eligible personal Google AI plan."` | `"Check `agy usage` and sign in with your personal Google Account via `agy login`."` |
| `login == "unknown"` | `False` | `"Couldn't confirm Antigravity's sign-in and plan quota."` | `"Run `agy login --status` and `agy usage` to see why."` |
| `login == "google_ai_plan"` | `True` | `"Antigravity is signed in with your Google AI plan."` (+ `" The Gemini/Google API key in your environment is not used."` if `unused_key`) | `""` |

### 5.3 Shared Probes, Dynamic Catalog, Doctor & Layout Gates

- **`ui.Probes` & `analysis_ui.AnalysisChoice`:** Generalize `probes.models` from Codex-only (`probes.models if engine == "codex" else tuple`) to `probes.models(engine)` (defaulting to `engines.list_models(engine)`), supporting both `codex` and `antigravity` cleanly.
- **`engines.model_options(key, listed, chosen)`:** Support adapter-provided `recommended_model(listed)` so `gemini-4-neon` receives `(recommended)` and preselection when present in `listed`, without offering `"Provider default"` or hardcoding unsupported models. Default effort preselects `"medium"` when advertised by `model_efforts`.
- **`services.environment_checks()` & `cli.doctor()`:** Add `Antigravity CLI` check (`ui.ENGINE_ROWS` includes `"Antigravity CLI"`) and `"agy"` in `doctor()["optional_on_path"]`.
- **Consent & continuity:** Explicit `agy login` button only; no auto-switch from saved engine; review invalidation on engine/model/effort change; missing-note-only batch skips across providers; paused batches for `codex`/`claude-plan` stay continuous; Ask (post-XIA-102) runs one engine per request and respects active batch lock; `60×20` and `90×34` layout tests pass.

---

## 6. Parallel-Work Dependencies & Coordination (XIA-108 / XIA-109 / XIA-111 / XIA-112)

| Issue | Status / Authorization | Worktree & File Ownership | Dependencies & Gates |
|---|---|---|---|
| **XIA-110** | Complete (unmerged research/ADR draft) | `docs/adr/0009-antigravity-cli-runtime.md`, `research/antigravity-cli-feasibility.md` | Maintainer approved architecture & modified Option B on 2026-12-22. |
| **XIA-108** | Active (independent) | Provider-neutral synthetic acceptance fixtures, safety test matrix (no production edits) | Coordinate safety test scenarios for: `init.tools != []`, uncovered built-in tool injection (`search_web`, `invoke_subagent`, `schedule`), global hook/MCP/rule/skill leakage, billing-route/Workspace-Team ambiguity, `useG1Credits: false` overage behavior, persistence disclosure, quota stop/no retry, and cross-provider compatibility. |
| **XIA-109** | **Authorized (`Todo`)** — start now in separate worktree | `src/knowquarry/antigravity.py`, `src/knowquarry/analysis.py` (`RUNTIMES`), `tests/fake_antigravity.py`, `tests/test_antigravity.py`, `tests/test_identity.py` (`CONTRACTS`) | Build against this frozen contract with fake CLI only; **must retain non-empty `UNAVAILABLE` gate**; no TUI or shared docs edits. |
| **XIA-111** | **Authorized (`Todo`)** — start now in separate worktree | `src/knowquarry/config.py`, `src/knowquarry/engines.py`, `src/knowquarry/services.py`, `src/knowquarry/cli.py`, `src/knowquarry/analysis_ui.py`, `src/knowquarry/ui.py`, UI tests (Ask UI integrates after XIA-102 merges) | Build against frozen interface (stub/fake adapter/probes until XIA-109 integrates); **must honor `UNAVAILABLE` gate**; no `antigravity.py` or shared docs edits. |
| **XIA-112** | **Gated (`Backlog`)** — starts after XIA-102, XIA-108, XIA-109, XIA-111 pass review | Integration on `main`, shared docs (`docs/ANTIGRAVITY_ADAPTER.md`, `README.md`, `CHANGELOG.md`, `STATUS.md`, `ADR 0005` cross-link), end-to-end verification | Must validate remaining safety blockers (Section 7) via separately approved synthetic check before requesting approval to clear `UNAVAILABLE`. Real-library 3–5 transcript sample and bulk missing-note analysis remain separate approval stages. |

---

## 7. Remaining Safety Validations Before Clearing `UNAVAILABLE` (XIA-108 / XIA-112)

1. **Preventive tool containment (`--agent knowquarry-no-tools`):** Verify on one approved synthetic live `stream-json` turn that `excludeDefaultComponents: true` + `tools: []` emits `init.tools == []`, `init.agent == "knowquarry-no-tools"`, and prevents uncovered tools (`search_web`, `invoke_subagent`, `schedule`, `generate_image`, `run_workflow`) from being declared or invoked.
2. **Global customization isolation:** Verify whether `excludeDefaultComponents: true` suppresses `~/.gemini/config/hooks.json`, `mcp_config.json`, plugins, global `AGENTS.md`/`GEMINI.md`, and global skills during headless execution. If not, evaluate scoped OS-level path masking (`sandbox-exec` / `bwrap`) in XIA-112 before clearing `UNAVAILABLE`.
3. **`--settings` nested-object & `useG1Credits: false` precedence:** Verify whether transient `--settings` replaces or merges nested `permissions` with disk `settings.json`, and whether `useG1Credits: false` overrides disk/App credit-overage settings.
4. **Workspace Gemini Team `usage --json` shape:** Verify how a Workspace Team account differs from personal Google AI Pro/Ultra in `agy usage --json` so non-personal routes fail closed.
5. **Schema compatibility & Linux/Windows keyring env:** Verify optional vs. nullable `span` in `--json-schema` on Gemini 4 Neon, and verify minimal-env keyring access on Linux (`XDG_RUNTIME_DIR`/`DBUS_SESSION_BUS_ADDRESS`) and Windows.
