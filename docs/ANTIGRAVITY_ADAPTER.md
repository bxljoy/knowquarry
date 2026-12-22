# Antigravity CLI adapter

KnowQuarry integrates the user's locally installed, unmodified official Antigravity CLI
(`agy`) for personal Google AI plan accounts. [ADR 0009](adr/0009-antigravity-cli-runtime.md)
and [research/antigravity-cli-feasibility.md](../research/antigravity-cli-feasibility.md)
record the architecture, policy reading, frozen contract, and modified Option B decision.

> [!IMPORTANT]
> **Live dispatch is disabled by default (`UNAVAILABLE` gate active).**
> `antigravity.UNAVAILABLE` blocks every dispatch entry point (`analyze`, `call`,
> `run_task`, single analysis, batch review/run, Ask review/send, Setup, Settings,
> `doctor`, `model_efforts`, and `knowquarry analyze --provider antigravity`) until
> Stage 0 real-CLI safety verification passes and the maintainer explicitly authorizes
> clearing the gate.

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
`call`, `run_task`) performs these non-inference checks using bounded subprocess groups
that honor cancellation immediately and terminate all descendants on timeout/cancel:

1. **Executable and bounded CLI version window:** `agy` must be on `PATH` and report a
   version in the reviewed compatibility window **`1.6.1 <= version < 1.7.0`**
   (`MINIMUM_VERSION = (1, 6, 1)`, `MAXIMUM_VERSION_EXCLUSIVE = (1, 7, 0)`). Older
   versions and unverified future minor/major releases (including silent background
   updates to `>= 1.7.0`) fail closed with `runtime_outdated`.
2. **Minimal allowlisted environment:** Only `HOME` (needed by `agy` for native auth;
   never opened by KnowQuarry), per-task `TMPDIR`, `PATH` (executable dir + `os.defpath`),
   `NO_COLOR=1`, `AGY_CLI_GRAPHICS=off`, `AGY_CLI_OSC94=off`, `USER`, `LOGNAME` (and on
   Linux, `XDG_RUNTIME_DIR` / `DBUS_SESSION_BUS_ADDRESS` when present for keyring) are
   forwarded. All `GEMINI_*`, `GOOGLE_*`, `AGY_ADC_AUTH`, other provider keys, and proxy
   variables are stripped.
3. **Plain-text sign-in check (`agy --no-server login --status` without `--settings`):**
   Running without `--settings` catches on-disk `modelProvider: "gemini"` API-key
   configuration while `--no-server` avoids starting a background server. Requires Google
   OAuth sign-in and rejects API/cloud/workspace/enterprise/business/team indicators; raw
   output and email addresses are never stored.
4. **Tightened consumer billing-route check (`agy --no-server --settings <tmp> usage --json`):**
   Requires `"Gemini Models"` containing both `gemini-weekly` and `gemini-5h` buckets and
   recursively rejects any API/cloud/ADC/Vertex/GCP indicator, any
   business/workspace/team/enterprise/organization/pay-as-you-go/overage indicator, any
   truthy overage/credit/team/workspace boolean flag, or any unrecognized plan/account/tier
   metadata field. Exact Google AI Pro vs. Ultra tier identification is not required and
   never claimed. Real Workspace Gemini Team payloads remain unverified without a Team
   account.
5. **Dynamic first-party model catalog (`agy --no-server --settings <tmp> models`):**
   Accepts only first-party single-model Gemini slugs
   (`^(gemini-[a-z0-9._-]+)-(low|medium|high|xhigh|max)$`, excluding `Orchestrator` and
   third-party partner models). Recommended default is the first available of
   `gemini-4-neon`, `gemini-4-carbon`, `gemini-helium`, `gemini-4-hydrogen` at `medium`
   (pinning `gemini-4-neon-medium`). Explicit base model and supported effort are
   required; provider-default aliases, effort-suffixed base names, and unlisted models
   are refused before dispatch.

## Documented `stream-json` protocol, isolation layers, and honesty boundaries

`parse_stream()` strictly implements Google's documented nested `stream-json` NDJSON
contract (`https://antigravity.google/docs/cli/headless/`), where every event nests its
payload under the key named by `"event"` (`init`, `step_update`, `result`):

- **Required first-position `init` evidence:** Exactly one `init` event must appear first,
  with `init.tools == []` (explicit empty list; missing/null/non-empty fails closed with
  `tool_use_detected`), `init.agent == "knowquarry-no-tools"`, and
  `init.model == expected_slug`.
- **Allowlisted events and step types:** Only `init`, `step_update`, and `result` events
  and non-tool `step_type` values (`user_input`, `agent_response`, `checkpoint`) are
  permitted. Any flat/unwrapped event, unknown event, unknown `step_type`, `tool` /
  `subagent` step, or `SUCCESS` result carrying a non-empty `error` fails closed.
- **Fatal batch stop on safety violations:** Any `tool_use_detected` or isolation
  violation (`TOOL_USE_FATAL = True` / `PROVIDER_ERROR`) pauses a batch immediately on
  the first offending item and sends zero subsequent transcripts.
- **`num_turns == 1` is NOT containment evidence:** Per Google's headless docs,
  `num_turns` counts user turns only (a multi-step tool loop inside one user turn also
  reports `num_turns == 1`). KnowQuarry checks `num_turns == 1` strictly as a
  session-shape invariant, never as proof of tool containment.
- **Post-execution tool detection is NOT preventive containment:** Rejecting a stream
  after a tool/subagent step appears cannot undo side effects during execution.

| Layer | Mechanism | Status |
|---|---|---|
| **Preventive layer 1 (candidate)** | Per-task private `0o600` custom main agent `<tmp/work>/.agents/agents/knowquarry-no-tools.md` (`excludeDefaultComponents: true`, `tools: []`, `mainAgent: true`, `subagent: false`) discovered via session-only `trustedWorkspaces: [<tmp/work>]`, paired with strict first-position `init` verification (`tools == []`, exact agent and model) | Implemented offline against documented contract; **real-CLI verification required (`IS-01`–`IS-04`)** |
| **Preventive layer 2 (policy defense-in-depth)** | Transient `0o600` `--settings` JSON (`modelProvider: ""`, `useG1Credits: false`, `agentMode: ""`, `toolPermission: "strict"`, `allowNonWorkspaceAccess: false`, `enableTerminalSandbox: true`, `disableSlashCommands: true`, `sharedServer: "off"`, `permissions.deny` on all 6 namespaces), `--sandbox`, `--disable-slash-commands`, `--no-server`, `--print-timeout`, isolated `0o700` `work/` directory, and process-group `SIGKILL` cleanup on both task and preflight calls (`IS-06`) | Implemented and verified offline with `FakeAgy` |
| **Post-execution output rejection (NOT preventive containment)** | Nested `stream-json` parsing rejects any tool/subagent step (`tool_use_detected`), missing/mismatched `init`, unknown event/step type, `SUCCESS` with `error`, non-`SUCCESS` status even on exit `0`, or `num_turns != 1`; batches pause immediately on the first safety violation | Defense-in-depth output rejection only; **never presented as preventive containment** |

## Verification boundary: offline vs. real-CLI vs. unverifiable provider behavior

| Category | Status |
|---|---|
| **Verified offline (documented fixtures + `FakeAgy`, zero live inference)** | Documented nested `stream-json` parser (`tests/fixtures/antigravity/documented_stream_events.json`), strict first-position `init` & allowlist enforcement, single/batch/Ask (`answers.send` 6-arg `run_task`), fatal batch stop on tool/isolation violation, bounded CLI version window `[1.6.1, 1.7.0)`, tightened billing-route rejection, preflight cancel/group-kill/`--no-server`, `UNAVAILABLE` gate across every surface (including `model_efforts`), Personal Tags coexistence, and unchanged `codex`/`claude-plan/1`/`claude-code` identities. **Fake-CLI results do NOT prove real `agy` behavior.** |
| **Guarantees requiring real-CLI Stage 0 verification (currently BLOCKED)** | Actual `agy 1.6.2` wire format & `init` payload, `IS-01` preventive tool containment (including uncovered built-in tools: `search_web`, `invoke_subagent`, `schedule`, `generate_image`, `run_workflow`), `IS-02`–`IS-04` global hooks/MCP/rules/skills/plugins suppression & `--settings` nested-object precedence, `--json-schema` nullable `span` compatibility on `gemini-4-neon-medium`, and Linux/Windows minimal-env keyring access. |
| **Provider behavior that cannot be reliably guaranteed today** | Absence of provider-internal SSE retries (no documented off switch; KnowQuarry never retries or switches engines itself), absence of background CLI self-updates (version checked before run, TOCTOU window exists), `useG1Credits: false` override over account-level credit overages (cannot be proved non-destructively without exhausting quota with credits available), Workspace Gemini Team `usage --json` differentiation without a Team account, server-side tools unreported in `stream-json`, and ephemeral execution (`IS-05`: `agy` persists conversations locally under `~/.gemini/antigravity-cli/brain/`; disclosed before sending). |

[Antigravity FAQ](https://antigravity.google/docs/faq/) · [Headless CLI](https://antigravity.google/docs/cli/headless/) · [CLI reference](https://antigravity.google/docs/cli/reference/) · [Install & auth](https://antigravity.google/docs/install/?tab=cli) · [Offline acceptance plan](../evals/antigravity/acceptance-plan.md) · [Staged live protocol](../evals/antigravity/live-protocol.md)
