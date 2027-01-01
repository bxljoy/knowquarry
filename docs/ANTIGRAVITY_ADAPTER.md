# Antigravity CLI adapter

KnowQuarry integrates the user's locally installed, unmodified official Antigravity CLI
(`agy`) for personal Google AI plan accounts. [ADR 0009](adr/0009-antigravity-cli-runtime.md)
and [research/antigravity-cli-feasibility.md](../research/antigravity-cli-feasibility.md)
record the architecture, policy reading, frozen contract, and modified Option B decision.

> [!IMPORTANT]
> **The engine is off by default.** It turns on only while the maintainer's switch names the
> tested `agy` file, on macOS with Apple silicon (see [The switch](#the-switch)). Otherwise
> `antigravity.UNAVAILABLE` blocks every entry point: `analyze`, `call`, `run_task`, sign-in,
> single analysis, batches, Ask, Setup, Settings, `doctor`, model discovery and
> `knowquarry analyze --provider antigravity`.
>
> `agy` 1.6.4 passed Stage 0B on 2026-12-29 (`stage0b-004`, 3 calls with synthetic text), and
> KnowQuarry's own deny hook passed an offline test on 2026-12-30 (`stage0c-006`). Stage 1
> passed on 2026-12-30 (`stage1-001`, 4 calls with synthetic text through Setup, a single
> analysis, a batch and Ask). Stage 2 of the
> [live protocol](../evals/antigravity/live-protocol.md) ran on 2026-12-31 (`stage2-001`, 4
> calls with real transcripts). No safety problem was found, but one of the four answers was
> rejected, and the notes cited their sources less precisely than those of Codex and Claude
> Code. On 2027-01-01 the maintainer decided **NO-GO for Stage 3 for now**, so the engine
> stays off. Testing it again needs a new approval.

| Engine | Module | Identity | State |
|---|---|---|---|
| `antigravity` | [`antigravity.py`](../src/knowquarry/antigravity.py) | `antigravity/1` | Off by default; one switch for the maintainer (ADR 0009) |

## Policy boundary

Official Antigravity FAQ expressly permits running the unmodified `agy` CLI in headless
mode (`agy -p` / `stream-json`), wrapping it in a third-party UI, or calling it as a
bounded task from another harness. It prohibits extracting or reusing OAuth credentials,
modifying or bypassing the runtime, operating a raw inference proxy or external agent
loop, or pooling/reselling entitlements. KnowQuarry never reads credentials or keyring
entries, never modifies global `~/.gemini/` settings, and never falls back to Gemini CLI,
`GEMINI_API_KEY`, or Google Cloud ADC.

## The switch

```sh
KNOWQUARRY_ANTIGRAVITY_CLI=/full/path/to/agy knowquarry
```

Set it for one start like this, not in a shell profile. KnowQuarry reads it once, when it
starts. Without it, or with an empty or relative path, or on another platform, the engine is
off. It is meant for the maintainer's own account: `agy` can't show whether a sign-in is a
personal plan (ADR 0009).

Without the switch, Setup, Settings and the review screens don't list Antigravity, unless it is
your saved engine. With a switch that is refused, they list it and say why it is off.

KnowQuarry never uses an `agy` from `PATH`, and starts only the exact file that passed Stage
0B. Right before **every** start it checks that:

- the SHA-256 is `13582618a5470511c1fdecfb77f725757076785defb807e6803a06413e43f926`;
- the file is named `agy`, is a regular file without a second hard link, and its full path has
  no link, `.`, `..` or trailing `/`;
- it is alone in its folder, and nobody can write to the file or the folder, you included;
- the file and the folder belong to you or to root.

If a check fails, nothing is started, and Setup doesn't offer the sign-in. Don't reinstall or
update `agy` to fix it: Google's installer serves another version, which wasn't tested.

**To put the tested file in place**, unpack the saved 1.6.4 archive for macOS on Apple silicon
in a folder of its own. Its file is called `antigravity`, so it has to be renamed. Use a folder
under your home folder, because `/tmp` and `/var` are links on macOS:

```sh
mkdir ~/knowquarry-agy
cp antigravity ~/knowquarry-agy/agy
chmod 555 ~/knowquarry-agy/agy ~/knowquarry-agy
shasum -a 256 ~/knowquarry-agy/agy
```

Don't open the folder in Finder before the `chmod`: Finder could add a `.DS_Store` file. Your
own installed `agy` isn't changed or used. A file or folder with an access control list
(extra access rules that `ls -lde` shows) is refused; `chmod -N` removes it. KnowQuarry also
refuses to use the file when it runs as root.

**What this can't do:** macOS can't start a file that was already opened and checked, so a very
short gap stays between the check and the start. The hash doesn't cover system files, or files
that `agy` might unpack and load.

**To turn the engine off**, start KnowQuarry without the switch. Existing notes stay.

The Stage 0 tools share the code that starts `agy`. They pass the hash approved for their own
run, which counts only while the engine is off, and they refuse to run while the switch is set.

## A separate home for `agy`

`agy` has no switch that turns off the user's own hooks, MCP servers, rules and skills. So
KnowQuarry gives it another `HOME`: `$XDG_DATA_HOME/knowquarry/antigravity-home`, or
`~/.local/share/knowquarry/antigravity-home`. Your own `~/.gemini/` is neither used nor
changed, and your own `agy` never gets KnowQuarry's hook.

- **Its own sign-in.** Sign in through `knowquarry setup`. Your own `agy login` isn't used,
  and signing out of one doesn't sign out the other (`stage0c-005`).
- **Where the sign-in is stored.** On macOS, `agy` 1.6.4 kept it in a file inside this
  folder that only your user can read (mode `0600`), not in Keychain. The maintainer accepted
  this on 2026-12-28. Anything that runs as your user could read the file, and a backup of
  your home folder contains it.
- **If macOS says "Keychain Not Found"** while you sign in, click **Cancel**, not **Reset To
  Defaults**. The dialog appeared once in `stage0c-005`, and the sign-in then worked. Whether
  it comes back later isn't known.
- **Checks before every run.** The folder must belong to you, be closed to others and not be
  a link. It must hold no rules, skills, plugins, agents, workflows or MCP servers, and no
  link that leads out of it. Files with a name
  like `token`, `oauth`, `credential`, `secret` or `unified-session` must be closed to others and not be links.
  KnowQuarry checks only their names and permissions and never opens them. If a check fails,
  nothing is sent.
- **One at a time.** One lock covers the checks, the hook, the run and the checks after it.
  A second run or sign-in, from any workspace, stops with `busy`. Setup and Settings use the
  same lock while they check the sign-in, and show that Antigravity is busy during a run.
  Checks that one KnowQuarry window starts at the same time wait for each other.
  A run waits for its own window's checks, and up to 10 seconds for another window. A
  sign-in waits only for its own window's checks. Checks that are still queued in that window
  let both go first and show that Antigravity is busy. "Check again" repeats them.
- **Saved copies are deleted.** `agy` saves every request and answer, transcripts included,
  and has no switch against it. KnowQuarry deletes `brain/`, `conversations/`, the
  `conversation_summaries.db` files and `cache/conversation_metadata.json` in this folder's
  `.gemini/antigravity-cli/` after every run, even if it failed or was canceled, and at every
  check. `agy conversations clean` isn't used, because it left the full text in `brain/`
  (`stage1-001`). The sign-in and `agy`'s own logs stay. No request text was found in those
  logs. If copies can't be deleted, you still get the answer, with a notice beside it that is also kept in
  `run.json`. The next check tries again. If that fails too, it shows the folder as unsafe,
  and nothing more is sent until the copies are gone. The same check deletes the copies of a
  run during which KnowQuarry was killed. The Dashboard, Setup and `doctor` do this even
  while the switch is off or the `agy` file is refused, and warn if copies stay. They start
  no `agy` for it. Links are never followed: if `brain/` or a folder above it is a link, the
  copies count as not deleted. A process that `agy` leaves running could still write a copy
  after the deletion, and the next check then deletes it.
  On 2026-12-31, this passed on the real `agy` with synthetic text (`stage1-002`, 3 calls, one
  of them canceled): no text was found afterwards, and the sign-in and the next run still
  worked. The cache file never appeared in that run, so its deletion has been tested only
  with a fake `agy`. The deletion doesn't cover what Google keeps, or backups made in
  between, and deleted text could still be recovered from the disk.
- **AI credits** are also turned off in this folder's own settings files.
- **To sign out:**

  ```sh
  case "${XDG_DATA_HOME:-}" in /*) DATA="$XDG_DATA_HOME" ;; *) DATA="$HOME/.local/share" ;; esac
  env -i HOME="$DATA/knowquarry/antigravity-home" \
    USER="$USER" PATH=/usr/bin:/bin AGY_CLI_DISABLE_AUTO_UPDATE=true \
    /full/path/to/agy --no-server logout
  ```

  The first line finds the folder as KnowQuarry does, which ignores a relative
  `XDG_DATA_HOME`. Use the tested file. Don't write `~` after `HOME=`: the shell would pass
  it on unchanged, and the command would miss this folder.

## Before every run (preflight)

While the switch is on, every task (`analyze`,
`call`, `run_task`) performs these non-inference checks using bounded subprocess sessions
that honor cancellation promptly and, while the subprocess is still unreaped
(`returncode is None`), kill the process group and live descendants (including children
that started their own session while the parent is still alive) on cancel, timeout, or
output-limit errors. **Conservative POSIX cleanup limits:** KnowQuarry never signals a
process group after its leader has been reaped (`returncode is not None`), so it cannot
signal an unrelated process after PID/PGID reuse. Consequently, detached children that
close stdout/stderr and outlive a normally completed process (exit `0`), or already-reparented
`setsid` orphans whose parent exited before cancel/timeout, cannot be safely attributed
or killed from POSIX user space without OS cgroup/job containment; cancellation still
surfaces cleanly as `cancelled` (never masked by `PermissionError` on macOS).

1. **The tested file and its version:** the file named in the switch must pass the checks in
   [The switch](#the-switch) before every start. It must also report an exact version listed
   in `VERIFIED_VERSIONS` (`("1.6.4",)`, which passed Stage 0B). Unreviewed
   patch releases (`1.6.5`, `1.6.99`), earlier releases (`1.6.1`–`1.6.3`), prerelease/build suffixes
   (`1.6.4-nightly`), and later minor/major versions (`1.7.0+`) fail closed with
   `runtime_outdated`. KnowQuarry
   also hashes the resolved `agy` executable before preflight, re-verifies the binary
   fingerprint immediately before dispatch (failing closed with `engine_unavailable` with
   zero calls sent if it changed), and re-verifies both the binary fingerprint and
   `agy --version` immediately after execution (rejecting the result with `provider_error`
   and pausing any active batch if the binary or version changed during the run). A
   narrow external TOCTOU window remains if an executable is swapped and reverted mid-run
   or if an internal helper binary changes outside `agy`'s own file.
2. **Minimal allowlisted environment:** Only `HOME` (KnowQuarry's separate one, see above), per-task `TMPDIR`, `PATH` (executable dir + `os.defpath`),
   `NO_COLOR=1`, `AGY_CLI_GRAPHICS=off`, `AGY_CLI_OSC94=off`,
   `AGY_CLI_DISABLE_AUTO_UPDATE=true` (documented in the `1.6.2` changelog; the Stage 0
   passes don't prove that it works, so the version and SHA-256 checks stay), `USER`, `LOGNAME` (and on
   Linux, `XDG_RUNTIME_DIR` / `DBUS_SESSION_BUS_ADDRESS` when present for keyring) are
   forwarded. All `GEMINI_*`, `GOOGLE_*`, `AGY_ADC_AUTH`, other provider keys, and proxy
   variables are stripped.
3. **Plain-text sign-in check (`agy --no-server login --status` without `--settings`):**
   Running without `--settings` catches on-disk `modelProvider: "gemini"` API-key
   configuration while `--no-server` avoids starting a background server. Requires Google
   OAuth sign-in and rejects API/cloud/workspace/enterprise/business/team indicators; raw
   output and email addresses are never stored. **macOS SSH sign-in limitation (likely
   cause of the `stage0a-001` result):** when `agy` detects SSH on macOS with a locked login
   Keychain, it stores the sign-in in a file instead of Keychain (official `1.5.16`
   changelog). Because KnowQuarry passes a minimal environment without `SSH_*` variables,
   a macOS sign-in made over SSH is probably not visible to the adapter and is reported
   as signed out (`login --status` exits non-zero). This fails closed safely; signing in
   from a macOS desktop Terminal session succeeded in `stage0a-002` and `stage0a-003`.
4. **Personal-use billing-route check (`agy --no-server --settings <tmp> usage --json`; amended 2026-12-25):**
   Parses strictly (rejecting duplicate JSON keys) and recursively inspects the **entire**
   JSON envelope (not only `command.data`). Rejects any API/cloud/ADC/Vertex/GCP
   indicator, any business/workspace/team/enterprise/organization/managed/admin/edu/
   pay-as-you-go/overage/AI-credit/extra-usage/paid-usage/hosted-domain indicator or
   active switch (including `is_managed=true`, `aiCreditsEnabled=true`, `overages="on"`,
   `overages_disabled=false`, `extra_usage="on"`, `paid_usage=true`, `hosted_domain`,
   `hd`), any Free / Google AI Plus / unrecognized or contradictory plan/account/tier/
   billing metadata field (including `planName="Premium"` and generic `"Google AI"`),
   weekly-only quota buckets, and **any expired, inactive, cancelled, suspended,
   unclear-status, or past-expiry plan indicator** (`active: false`, `is_active: false`,
   `state: "SUBSCRIPTION_STATE_EXPIRED"`, `status: "EXPIRED"`, `status: "STATUS_CANCELED"`,
   `status: {...}`, `expires_at: "2020-01-01"`, `expired: true`, `canceled_at`, etc., using
   an allowlist of clearly active status values and safe overflow-guarded timestamp parsing),
   plus a **strict per-context known-field allowlist** for the observed `agy 1.6.4` `usage --json`
   shape so any unfamiliar field name anywhere in the envelope (such as `expireTime`,
   `renewal_status`, `lifecycle_state`, `has_expired`, `paused`, `lapsed`,
   `cancellation_date`, `valid_through`, `current_period_end`) fails closed as `unknown`
   (0 calls). When zero disqualifying, inactive/expired, or unfamiliar fields appear
   anywhere in the envelope and `"Gemini Models"` contains both `gemini-weekly` and
   `gemini-5h` buckets, `_classify_usage()` returns `google_ai_plan`. **Honest boundary (Stage 0A `stage0a-002` / `stage0a-003` + 2026-12-25
   ADR 0009 amendment):** zero-inference Stage 0A diagnostics on `agy 1.6.3` and `1.6.4` confirmed
   that `agy usage --json` returns quota groups/buckets, token counts, status, and
   descriptions with **no plan, tier, subscription, or account field** (matching official
   docs and open `agy` issue 2278). **The CLI does NOT prove a personal Google AI plan
   vs. a Workspace Gemini Team seat.** This rule is a personal-use maintainer policy
   relying on user confirmation of the personal account plus full-envelope negative
   filtering. Exact Google AI Pro vs. Ultra tier identification is not required and never
   claimed.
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
  event must appear first, with `init.tools` as a list of non-empty strings (anything else
  fails closed with `tool_use_detected`), `init.agent == "knowquarry-no-tools"`,
  `init.model == expected_slug`, and `init.permission_mode` in `{"request-review", "strict"}`
  (rejecting `"always-proceed"` or missing/unknown modes). Any listed MCP servers, hooks,
  plugins, skills, rules, slash commands, or subagents in `init` fail closed.
- **Allowlisted events, step types, keys, and strict JSON framing:** Only `init`,
  `step_update`, and `result` events, non-tool `step_type` values (`user_input`,
  `agent_response`, `checkpoint`), and allowlisted payload/envelope keys are permitted.
  `json_schema` and `structured_output` are not allowed, because KnowQuarry never passes
  `--json-schema` (see below). Duplicate JSON keys (such as
  repeated `"tools"`), flat/unwrapped events, `tool_calls` or tool data beside the
  payload, unknown events, step types, or payload keys, mismatched `conversation_id`
  across events, events following `result`, or `SUCCESS` results carrying a non-empty
  `error` or unexpected `permission_mode` all fail closed. Untrusted JSON payloads sent
  inside `<untrusted_input_json>` escape `<` as `\u003c`.
- **The answer is plain JSON text:** With no tools, `agy` 1.6.4 answers `--json-schema` by
  asking the model for a `finish` tool that it never offers. It then takes four requests
  and returns no structured output (`stage0c-002`, 2026-12-27). So `prepare()` puts the
  schema at the end of the prompt instead, and Ask shows that exact prompt before sending.
  The whole `result.response` (at most 512,000 bytes) must be one JSON object. Code fences,
  other text, duplicate keys, `NaN`, infinite or out-of-range numbers and broken Unicode are
  rejected as `invalid_response`. The stream repeats the answer in small updates, so its own
  cap is 8,000,000 bytes. One event may have at most 2,000,000 bytes; a longer one is
  rejected without parsing it.
  Nothing is searched for, repaired or retried. `agy` doesn't enforce the schema, so
  `analysis.validate` and `answers.validate` are the only format checks.
- **One prompt, one answer:** `step_update` events are grouped by `step_index`. Each step
  must keep its type and end with exactly one `DONE`, after any number of `ACTIVE` updates.
  There must be exactly one `user_input` step, then one `agent_response` step. The prompt
  must be `DONE` before the answer's first update arrives. Extra
  `checkpoint` steps and gaps in the numbering are fine.
- **`init.tools` is not evidence:** in every real run it listed the same 60 names, whatever
  the model was really offered. So no run proves by itself that it had no tools. That rests
  on the requests captured in Stage 0C, for one exact version. Every new `agy` version needs
  its own Stage 0C run before it goes into `VERIFIED_VERSIONS`.
- **A hook denies every tool:** before each `agy` start, KnowQuarry writes a `PreToolUse` hook
  with matcher `"*"` into the separate home. Right before the request it checks that the hook
  is unchanged and wasn't called. It reads and discards its whole input, adds one
  fixed line to a log and denies the call. After the run, any log entry rejects the result as
  `tool_use_detected`, even if the run also failed in another way. Changed hook files reject
  it too. The hook fails open: if `agy` can't run it, the tool may still run. An empty log
  therefore doesn't prove that the hook worked. Stage 0C blocked `run_command` and
  `manage_task` with a test hook that also saved its input. The exact script used here blocked
  `run_command` on the real 1.6.4 on 2026-12-30 (`stage0c-006`, step `A6d`, signed out).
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
| **Preventive layer 1 (candidate)** | Per-task private `0o600` custom main agent `<tmp/work>/.agents/agents/knowquarry-no-tools.md` (`excludeDefaultComponents: true`, `tools: []`, `mainAgent: true`, `subagent: false`) discovered via session-only `trustedWorkspaces: [<tmp/work>]`, paired with strict first-position `init` verification (exact agent and model, restricted `permission_mode`, no listed MCP/hooks/plugins) | On real 1.6.4 the model was offered only `manage_task` (`stage0c-005`, fake local server, signed out). With a real model, the two calls that used this agent reported no tool step (`stage0b-004`), which doesn't prove what was offered |
| **Preventive layer 2 (separate home)** | `agy` never sees the user's own hooks, MCP servers, rules, skills or plugins | None of them leaked in 9 signed-out runs, or at a signed-in start without a model call (`stage0c-005`) |
| **Preventive layer 3 (fails open)** | `PreToolUse` hook that denies every tool | The hook format blocked `run_command` and `manage_task` (`stage0c-005`), and the exact production script blocked `run_command` (`stage0c-006`), signed out |
| **Preventive layer 4 (policy defense-in-depth)** | Transient `0o600` `--settings` JSON (`modelProvider: ""`, `useG1Credits: false`, `agentMode: ""`, `toolPermission: "strict"`, `allowNonWorkspaceAccess: false`, `enableTerminalSandbox: true`, `disableSlashCommands: true`, `sharedServer: "off"`, `permissions.deny` on all 6 namespaces), `--sandbox`, `--disable-slash-commands`, `--no-server`, `--print-timeout`, isolated `0o700` `work/` directory, `<` escaping in untrusted input, exact `VERIFIED_VERSIONS` + pre/post-run executable and version checks, and process-group + live-descendant `SIGKILL` cleanup (`IS-06`, subject to POSIX reparented-session limits) | Implemented and verified offline with `FakeAgy` |
| **Post-execution output rejection (NOT preventive containment)** | Strict nested `stream-json` parsing rejects any tool/subagent step or `tool_calls` (`tool_use_detected`), and any entry in the hook's log; duplicate JSON keys, missing/mismatched/contradictory `init` or `permission_mode`, listed MCP/hooks/plugins, extra keys beside payloads, mismatched `conversation_id`, events after `result`, unknown event/step types, `SUCCESS` with `error`, non-`SUCCESS` status even on exit `0`, or `num_turns != 1`; batches pause immediately on any safety/isolation-evidence failure (including `invalid_response` and `output_limit`) | Defense-in-depth output rejection only; **never presented as preventive containment** |

## Verification boundary: offline vs. real-CLI vs. unverifiable provider behavior

| Category | Status |
|---|---|
| **Verified offline (documented fixtures + `FakeAgy`, zero live inference)** | Strict nested `stream-json` parser (`tests/fixtures/antigravity/documented_stream_events.json`, including rejection of unrequested `json_schema` and `structured_output`), strict step and plain-JSON answer rules, strict first-position `init` & contradictory-evidence rejection (`permission_mode`, MCP/hooks/plugins, `tool_calls`, duplicate JSON keys, mismatched `conversation_id`, post-result events), `<` payload escaping, single/batch/Ask (`answers.send` 6-arg `run_task`), fatal batch stop on every safety/isolation-evidence failure (`tool_use_detected`, `invalid_response`, `output_limit`, `provider_error`), exact `VERIFIED_VERSIONS` allowlist (`("1.6.4",)` target) + `AGY_CLI_DISABLE_AUTO_UPDATE=true` in minimal env + pre/post-run executable/version change detection, full-envelope personal-use billing-route checks accepting real `stage0a-002` / `stage0a-003`-shaped Gemini quota buckets while rejecting disqualifying and expired/inactive/past-expiry plan indicators, conservative unreaped-only process-group + live-descendant cancel/timeout cleanup without macOS `PermissionError` masking or post-reap PGID signaling, `UNAVAILABLE` gate across every surface (including `model_efforts`), Personal Tags coexistence, and unchanged `codex`/`claude-plan/1`/`claude-code`/YouTube behavior and identities. **Fake-CLI results do NOT prove real `agy` behavior.** |
| **Real-CLI Stage 0A, 0B and 0C completed for `agy 1.6.4`; Stage 1 passed; Stage 2 ran, NO-GO for Stage 3** | **Stage 0B passed on 2026-12-29 (`stage0b-004`, 3 calls), and the production deny hook passed on 2026-12-30 (`stage0c-006`, 0 calls). Stage 1 passed on 2026-12-30 (`stage1-001`, 4 calls with synthetic text through Setup, a single analysis, a batch and Ask). KnowQuarry's own deletion of saved copies passed on 2026-12-31 (`stage1-002`, 3 calls with synthetic text, one of them canceled). `cache/conversation_metadata.json` never appeared in that run, so its deletion has been tested only with a fake `agy`. Stage 2 ran on 2026-12-31 (`stage2-001`, 4 calls with real transcripts, 3 notes saved); the maintainer then decided against Stage 3 for now.** History before that: **Stage 0A (`stage0a-002`, 2026-12-23, 0 model calls, `agy 1.6.3`, one Google account — OAuth sign-in, plan type not shown by the CLI):** Completed (`COLLECTED`) and confirmed that `agy usage --json` contains no plan, tier, subscription, or account field (the macOS SSH Keychain split is the likely cause of the earlier `stage0a-001` signed-out result). **`stage0a-003` (2026-12-26, 0 model calls, `agy 1.6.4`)** found the same 48 usage fields, models and quota groups, and the adapter classified the reply as `google_ai_plan` (information only). **Stage 0B (PR #67 merged at `52cf878`; hold lifted 2026-12-25 for personal use; `stage0b-002` on 2026-12-26 ended in `FAIL` in the control turn, and `stage0b-003` in `FAIL` because a global MCP server started; `stage0b-004` then passed on the separate home).** **What those passes don't prove:** which tools a real model is offered, that the hook also blocks a tool call of a real model (it was tested signed out, with a fake local server, and it fails open), that `AGY_CLI_DISABLE_AUTO_UPDATE=true` stops updates, and sign-in access on Linux or Windows. |
| **Provider and OS behavior accepted by maintainer for personal use (2026-12-25 Section C) — cannot be reliably guaranteed today** | Absence of provider-internal SSE retries (no documented off switch; KnowQuarry never retries or switches engines itself), absence of background CLI self-updates (`AGY_CLI_DISABLE_AUTO_UPDATE=true` is set in the minimal environment per the `1.6.2` changelog, but no test proves that it works; pre/post binary hash and `--version` checks remain active with a narrow TOCTOU window), macOS SSH sign-in visibility in KnowQuarry's minimal `SSH_*`-stripped environment (probably reported as signed out, failing closed safely), `useG1Credits: false` override over account-level credit overages (cannot be proved non-destructively without exhausting quota with credits available; maintainer confirms account overages are OFF), real Workspace Gemini Team `usage --json` shape without a Team account (the CLI does **not** prove personal vs. Workspace Team; accepted under personal-use policy with negative-signal filtering), server-side tools unreported in `stream-json`, detached background children that close stdout/stderr and outlive a normally completed process or already-reparented `setsid()` orphans on POSIX without OS cgroup/job containment, and ephemeral execution (`IS-05`: `agy` persists conversations locally in the separate home, mostly under `.gemini/antigravity-cli/brain/`, and KnowQuarry deletes them after each run; disclosed before sending). |

[Antigravity FAQ](https://antigravity.google/docs/faq/) · [Headless CLI](https://antigravity.google/docs/cli/headless/) · [CLI reference](https://antigravity.google/docs/cli/reference/) · [Install & auth](https://antigravity.google/docs/install/?tab=cli) · [Offline acceptance plan](../evals/antigravity/acceptance-plan.md) · [Staged live protocol](../evals/antigravity/live-protocol.md)
