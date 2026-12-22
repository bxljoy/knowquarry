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
`call`, `run_task`) performs these non-inference checks using bounded subprocess sessions
that honor cancellation promptly, kill the process group and live descendants (including
children that started their own session while the parent is still alive) on cancel or
timeout, and clean up same-group survivors on normal exit. **OS-level limitation:** on
POSIX without OS cgroup/job containment, a descendant that starts its own session
(`setsid`) and is already reparented to PID 1 after its parent exits cannot be reliably
attributed or killed from user space; cancellation still surfaces cleanly as `cancelled`
(never masked by `PermissionError` on macOS).

1. **Executable and exact verified CLI version allowlist:** `agy` must be on `PATH` and
   report an exact version listed in `VERIFIED_VERSIONS` (currently `("1.6.2",)`, pending
   real-CLI Stage 0 verification before `UNAVAILABLE` can be cleared). Unreviewed patch
   releases (`1.6.1`, `1.6.3`, `1.6.99`), prerelease/build suffixes (`1.6.2-nightly`), and
   later minor/major versions (`1.7.0+`) fail closed with `runtime_outdated`. KnowQuarry
   also hashes the resolved `agy` executable before preflight, re-verifies the binary
   fingerprint immediately before dispatch (failing closed with `runtime_outdated` with
   zero calls sent if it changed), and re-verifies both the binary fingerprint and
   `agy --version` immediately after execution (rejecting the result with `provider_error`
   and pausing any active batch if the binary or version changed during the run). A
   narrow external TOCTOU window remains if an executable is swapped and reverted mid-run
   or if an internal helper binary changes outside `agy`'s own file.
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
4. **Fail-closed consumer billing-route check (`agy --no-server --settings <tmp> usage --json`):**
   Parses strictly (rejecting duplicate JSON keys) and recursively inspects the **entire**
   JSON envelope (not only `command.data`). Rejects any API/cloud/ADC/Vertex/GCP
   indicator, any business/workspace/team/enterprise/organization/managed/pay-as-you-go/
   overage/AI-credit indicator or active switch (including `is_managed=true`,
   `aiCreditsEnabled=true`, `overages="on"`), and any unrecognized or contradictory
   plan/account/tier/billing metadata field (including `planName="Premium"`). Requires
   **both** `"Gemini Models"` containing `gemini-weekly` + `gemini-5h` buckets **and**
   positive personal-plan identification: because Google documents the same 5-hour and
   weekly Gemini quota buckets for Workspace Gemini Team accounts, quota buckets alone
   fail closed (`unknown` / `auth_mismatch`). Exact Google AI Pro vs. Ultra tier
   identification is not required and never claimed. **CLI limitation:** the exact field
   names emitted by real `agy usage --json` have not yet been observed in Stage 0; if the
   official CLI does not emit a reliable personal-vs-Team discriminator, KnowQuarry cannot
   establish personal billing from CLI output alone and fails closed.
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

- **Required first-position `init` evidence and policy consistency:** Exactly one `init`
  event must appear first, with `init.tools == []` (explicit empty list; missing/null/
  non-empty fails closed with `tool_use_detected`), `init.agent == "knowquarry-no-tools"`,
  `init.model == expected_slug`, and `init.permission_mode` in `{"request-review", "strict"}`
  (rejecting `"always-proceed"` or missing/unknown modes). Any listed MCP servers, hooks,
  plugins, skills, rules, slash commands, or subagents in `init` fail closed.
- **Allowlisted events, step types, keys, and strict JSON framing:** Only `init`,
  `step_update`, and `result` events, non-tool `step_type` values (`user_input`,
  `agent_response`, `checkpoint`), and allowlisted payload/envelope keys are permitted.
  Duplicate JSON keys (such as repeated `"tools"`), flat/unwrapped events, `tool_calls`
  or tool data beside the payload, unknown events or `step_type` values, mismatched
  `conversation_id` across events, events following `result`, or `SUCCESS` results
  carrying a non-empty `error` or unexpected `permission_mode` all fail closed. Untrusted
  JSON payloads sent inside `<untrusted_input_json>` escape `<` as `\u003c`.
- **Fatal batch stop on safety and isolation-evidence failures:** For Antigravity,
  `FATAL_BATCH_ERRORS = {tool_use_detected, invalid_response, output_limit}` (alongside
  `provider_error`, `timeout`, `process_failed`, and all other non-result failures) pauses
  a batch immediately on the first offending item with zero subsequent transcripts
  dispatched — covering explicit tool detection, missing/malformed/contradictory `init`,
  empty or truncated streams, garbage lines, duplicate results, duplicate JSON keys,
  post-run version/binary changes, and `output_limit`. Only citation/schema validation
  failures (`rejected`) after complete, valid isolation evidence preserve two-in-a-row
  batch semantics; existing Codex and Claude Code batch behavior is unchanged.
- **`num_turns == 1` is NOT containment evidence:** Per Google's headless docs,
  `num_turns` counts user turns only (a multi-step tool loop inside one user turn also
  reports `num_turns == 1`). KnowQuarry checks `num_turns == 1` strictly as a
  session-shape invariant, never as proof of tool containment.
- **Post-execution tool detection is NOT preventive containment:** Rejecting a stream
  after a tool/subagent step appears cannot undo side effects during execution.

| Layer | Mechanism | Status |
|---|---|---|
| **Preventive layer 1 (candidate)** | Per-task private `0o600` custom main agent `<tmp/work>/.agents/agents/knowquarry-no-tools.md` (`excludeDefaultComponents: true`, `tools: []`, `mainAgent: true`, `subagent: false`) discovered via session-only `trustedWorkspaces: [<tmp/work>]`, paired with strict first-position `init` verification (`tools == []`, exact agent and model, restricted `permission_mode`, no listed MCP/hooks/plugins) | Implemented offline against documented contract; **real-CLI verification required (`IS-01`–`IS-04`)** |
| **Preventive layer 2 (policy defense-in-depth)** | Transient `0o600` `--settings` JSON (`modelProvider: ""`, `useG1Credits: false`, `agentMode: ""`, `toolPermission: "strict"`, `allowNonWorkspaceAccess: false`, `enableTerminalSandbox: true`, `disableSlashCommands: true`, `sharedServer: "off"`, `permissions.deny` on all 6 namespaces), `--sandbox`, `--disable-slash-commands`, `--no-server`, `--print-timeout`, isolated `0o700` `work/` directory, `<` escaping in untrusted input, exact `VERIFIED_VERSIONS` + pre/post-run executable and version checks, and process-group + live-descendant `SIGKILL` cleanup (`IS-06`, subject to POSIX reparented-session limits) | Implemented and verified offline with `FakeAgy` |
| **Post-execution output rejection (NOT preventive containment)** | Strict nested `stream-json` parsing rejects any tool/subagent step or `tool_calls` (`tool_use_detected`), duplicate JSON keys, missing/mismatched/contradictory `init` or `permission_mode`, listed MCP/hooks/plugins, extra keys beside payloads, mismatched `conversation_id`, events after `result`, unknown event/step types, `SUCCESS` with `error`, non-`SUCCESS` status even on exit `0`, or `num_turns != 1`; batches pause immediately on any safety/isolation-evidence failure (including `invalid_response` and `output_limit`) | Defense-in-depth output rejection only; **never presented as preventive containment** |

## Verification boundary: offline vs. real-CLI vs. unverifiable provider behavior

| Category | Status |
|---|---|
| **Verified offline (documented fixtures + `FakeAgy`, zero live inference)** | Strict nested `stream-json` parser (`tests/fixtures/antigravity/documented_stream_events.json`), strict first-position `init` & contradictory-evidence rejection (`permission_mode`, MCP/hooks/plugins, `tool_calls`, duplicate JSON keys, mismatched `conversation_id`, post-result events), `<` payload escaping, single/batch/Ask (`answers.send` 6-arg `run_task`), fatal batch stop on every safety/isolation-evidence failure (`tool_use_detected`, `invalid_response`, `output_limit`, `provider_error`), exact `VERIFIED_VERSIONS` allowlist + pre/post-run executable/version change detection, full-envelope billing-route validation requiring positive personal-plan identification, preflight cancel/live-descendant cleanup/`--no-server` without macOS `PermissionError` masking, `UNAVAILABLE` gate across every surface (including `model_efforts`), Personal Tags coexistence, and unchanged `codex`/`claude-plan/1`/`claude-code` identities. **Fake-CLI results do NOT prove real `agy` behavior.** |
| **Guarantees requiring real-CLI Stage 0 verification (currently BLOCKED)** | Actual `agy 1.6.2` wire format, exact `init` / `usage --json` field names, `IS-01` preventive tool containment (including uncovered built-in tools: `search_web`, `invoke_subagent`, `schedule`, `generate_image`, `run_workflow`), `IS-02`–`IS-04` global hooks/MCP/rules/skills/plugins suppression & `--settings` nested-object precedence, `--json-schema` nullable `span` compatibility on `gemini-4-neon-medium`, and Linux/Windows minimal-env keyring access. |
| **Provider and OS behavior that cannot be reliably guaranteed today** | Absence of provider-internal SSE retries (no documented off switch; KnowQuarry never retries or switches engines itself), absence of background CLI self-updates (detected via pre/post binary hash and `--version`, narrow TOCTOU window remains), `useG1Credits: false` override over account-level credit overages (cannot be proved non-destructively without exhausting quota with credits available), real Workspace Gemini Team `usage --json` shape without a Team account (and personal-vs-Team distinction if the official CLI omits a discriminator — KnowQuarry fails closed), server-side tools unreported in `stream-json`, already-reparented `setsid()` subprocess orphans on POSIX without OS cgroup/job containment, and ephemeral execution (`IS-05`: `agy` persists conversations locally under `~/.gemini/antigravity-cli/brain/`; disclosed before sending). |

[Antigravity FAQ](https://antigravity.google/docs/faq/) · [Headless CLI](https://antigravity.google/docs/cli/headless/) · [CLI reference](https://antigravity.google/docs/cli/reference/) · [Install & auth](https://antigravity.google/docs/install/?tab=cli) · [Offline acceptance plan](../evals/antigravity/acceptance-plan.md) · [Staged live protocol](../evals/antigravity/live-protocol.md)
