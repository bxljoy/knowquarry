# Antigravity CLI adapter

KnowQuarry integrates the user's locally installed, unmodified official Antigravity CLI
(`agy`) for personal Google AI plan accounts. [ADR 0009](adr/0009-antigravity-cli-runtime.md)
and [research/antigravity-cli-feasibility.md](../research/antigravity-cli-feasibility.md)
record the architecture, policy reading, frozen contract, and modified Option B decision.

> [!IMPORTANT]
> **Live dispatch is disabled by default (`UNAVAILABLE` gate active).**
> `antigravity.UNAVAILABLE` blocks every dispatch entry point (`analyze`, `call`,
> `run_task`, single analysis, batch review/run, Ask review/send, Setup, Settings,
> `doctor`, and `knowquarry analyze --provider antigravity`) until real-CLI preventive
> isolation, global customization isolation, credit-overage precedence, Workspace Team
> differentiation, and `--json-schema` compatibility are verified and the maintainer
> explicitly authorizes clearing the gate.

| Engine | Module | Identity | State |
|---|---|---|---|
| `antigravity` | [`antigravity.py`](../src/knowquarry/antigravity.py) | `antigravity/1` | Offline adapter and UX integrated behind fail-closed `UNAVAILABLE` gate (ADR 0009) |

## Policy boundary

Official Antigravity FAQ expressly permits running the unmodified `agy` CLI in headless
mode (`agy -p` / `stream-json`), wrapping it in a third-party UI, or calling it as a
bounded task from another harness. It prohibits extracting or reusing OAuth credentials,
modifying or bypassing the runtime, operating a raw inference proxy or external agent
loop, or pooling/reselling entitlements. KnowQuarry never reads credentials or keyring
entries, never modifies global `~/.gemini/` settings, and never falls back to Gemini CLI,
`GEMINI_API_KEY`, or Google Cloud ADC.

## Before every run (preflight)

Once `UNAVAILABLE` is explicitly cleared in a future approved stage, every task (`analyze`,
`call`, `run_task`) performs these non-inference checks before sending anything:

1. **Executable and version:** `agy` must be on `PATH` and report version `1.6.1` or
   later (`MINIMUM_VERSION = (1, 6, 1)`), else fail closed with `executable_missing` or
   `runtime_outdated`.
2. **Minimal allowlisted environment:** Only `HOME` (needed by `agy` for native auth;
   never opened by KnowQuarry), per-task `TMPDIR`, `PATH` (executable dir + `os.defpath`),
   `NO_COLOR=1`, `AGY_CLI_GRAPHICS=off`, `AGY_CLI_OSC94=off`, `USER`, `LOGNAME` (and on
   Linux, `XDG_RUNTIME_DIR` / `DBUS_SESSION_BUS_ADDRESS` when present for keyring) are
   forwarded. All `GEMINI_*`, `GOOGLE_*`, `AGY_ADC_AUTH`, other provider keys, and proxy
   variables are stripped.
3. **Plain-text sign-in check (`agy login --status` without `--settings`):** Running
   without `--settings` catches on-disk `modelProvider: "gemini"` API-key configuration.
   Requires Google OAuth sign-in; raw output and email addresses are never stored.
4. **Consumer billing-route check (`agy --no-server --settings <tmp> usage --json`):**
   Requires `"Gemini Models"` containing both `gemini-weekly` and `gemini-5h` buckets.
   API-key mode, Google Cloud / Vertex / ADC, Gemini Enterprise, Workspace AI Credits /
   Gemini Teams / pay-as-you-go indicators, weekly-only Free/Plus buckets, signed-out
   states, and unparseable output all fail closed with `auth_mismatch` and zero model
   calls. Exact Google AI Pro vs. Ultra tier identification is not required and never
   claimed.
5. **Dynamic first-party model catalog (`agy --no-server --settings <tmp> models`):**
   Accepts only first-party single-model Gemini slugs
   (`^(gemini-[a-z0-9._-]+)-(low|medium|high|xhigh|max)$`, excluding `Orchestrator` and
   third-party partner models). Recommended default is the first available of
   `gemini-4-neon`, `gemini-4-carbon`, `gemini-helium`, `gemini-4-hydrogen` at `medium`
   (pinning `gemini-4-neon-medium`). Explicit base model and supported effort are
   required; provider-default aliases, effort-suffixed base names, and unlisted models
   are refused before dispatch.

## Isolation layers and honesty boundary

| Layer | Mechanism | Status |
|---|---|---|
| **Preventive layer 1 (candidate)** | Per-task private `0o600` custom main agent `<tmp/work>/.agents/agents/knowquarry-no-tools.md` (`excludeDefaultComponents: true`, `tools: []`, `mainAgent: true`, `subagent: false`) discovered via session-only `trustedWorkspaces: [<tmp/work>]`, paired with `init.tools == []` and `init.agent == "knowquarry-no-tools"` checks | Implemented offline; **real-CLI verification required (`IS-01`–`IS-04`)** |
| **Preventive layer 2 (policy defense-in-depth)** | Transient `0o600` `--settings` JSON (`modelProvider: ""`, `useG1Credits: false`, `agentMode: ""`, `toolPermission: "strict"`, `allowNonWorkspaceAccess: false`, `enableTerminalSandbox: true`, `disableSlashCommands: true`, `sharedServer: "off"`, `permissions.deny` on all 6 namespaces), `--sandbox`, `--disable-slash-commands`, `--no-server`, `--print-timeout`, isolated `0o700` `work/` directory, and process-group `SIGKILL` cleanup (`IS-06`) | Implemented and verified offline with `FakeAgy` |
| **Post-execution output rejection (NOT preventive containment)** | `stream-json` parsing rejects any run emitting `step_type in ("tool", "subagent")`, `tool_name`, `tool_info`, or `subagent_info` (`tool_use_detected`), `init.agent`/`init.model` mismatch, non-`SUCCESS` status even on exit `0`, or `num_turns != 1` | Defense-in-depth output rejection only; **never presented as preventive containment** |

## What has been verified offline vs. remaining real-CLI blockers

**Verified offline (fake CLI only, zero live inference):**
- Single learning-note analysis, sequential batches (`Policy.MISSING` and `Policy.CURRENT`),
  Ask (`answers.review` + `answers.send` via the shared six-argument `run_task`
  interface), Setup, Settings, Dashboard, `doctor`, per-run overrides, dynamic catalog
  discovery, cache reuse, citation validation, cancellation, timeout, process-group
  grandchild termination (`IS-06`), quota stop with zero retries/fallback, redaction, and
  preservation of existing `codex`, `claude-plan/1`, and retired `claude-code` identities
  and caches (`tests/test_antigravity.py`, `tests/test_antigravity_ui.py`,
  `tests/test_antigravity_acceptance.py`, `tests/test_identity.py`).

**Remaining real-CLI blockers before clearing `UNAVAILABLE` (ADR 0009):**
1. **Preventive tool containment (`IS-01`):** Verify on a separately approved synthetic
   real-CLI turn that `--agent knowquarry-no-tools` (`excludeDefaultComponents: true`,
   `tools: []`) yields `init.tools == []` and prevents both permissioned tools and
   uncovered built-in tools (`search_web`, `invoke_subagent`, `schedule`,
   `generate_image`, `run_workflow`).
2. **Global customization isolation (`IS-02`–`IS-04`):** Verify whether
   `excludeDefaultComponents: true` suppresses `~/.gemini/config/hooks.json`,
   `mcp_config.json`, plugins, global `AGENTS.md`/`GEMINI.md`, and global skills during
   headless runs, and verify `--settings` nested-object merge vs. replace semantics
   (evaluating scoped OS-level path masking if global customizations remain active).
3. **Billing-route and credit-overage precedence:** Verify whether transient
   `--settings '{"useG1Credits": false}'` overrides disk `settings.json` and account-level
   credit-overage toggles, and verify Workspace Gemini Team `agy usage --json`
   differentiation so non-personal routes fail closed.
4. **Schema and cross-platform keyring compatibility:** Verify `--json-schema` nullable
   `span` compatibility on `gemini-4-neon-medium`, and verify minimal-env keyring access
   on Linux and Windows.

## Documented limitations

- **Local conversation persistence (`IS-05`):** `agy` has no `--ephemeral` or
  `--no-session-persistence` flag and persists headless runs under
  `~/.gemini/antigravity-cli/brain/<conversation_id>/` and Agent View. KnowQuarry
  discloses this clearly before sending and never claims ephemeral execution.
- **AI credit overages:** If enabled in the user's Google account or Antigravity settings,
  Antigravity may use AI credits after plan limits. KnowQuarry passes
  `"useG1Credits": false` in transient `--settings`, discloses the possibility, and never
  promises zero cost or Ultra tier.
- **Provider-internal retries and CLI self-updates:** `agy` may perform internal SSE
  retries and background CLI self-updates without a documented disable flag. KnowQuarry
  records `runtime_version` on every run and never retries failed runs or switches
  providers/models automatically.
- **Honest telemetry (`unknown != 0`):** Subscription runs always record `cost_usd: null`,
  and missing or zero-turn error usage normalizes to `null` rather than `0`.

[Antigravity FAQ](https://antigravity.google/docs/faq/) · [Headless CLI](https://antigravity.google/docs/cli/headless/) · [CLI reference](https://antigravity.google/docs/cli/reference/) · [Install & auth](https://antigravity.google/docs/install/?tab=cli) · [Offline acceptance plan](../evals/antigravity/acceptance-plan.md) · [Staged live protocol](../evals/antigravity/live-protocol.md)
