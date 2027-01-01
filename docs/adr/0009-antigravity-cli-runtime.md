# ADR 0009 · Antigravity CLI runtime architecture, modified Option B, and fail-closed contract

Proposed on 2026-12-22 (XIA-110); **architecture and modified Option B approved by the maintainer on 2026-12-22 for offline implementation preparation behind a fail-closed `UNAVAILABLE` gate; amended on 2026-12-24 (XIA-126) following Stage 0A (`stage0a-002`); amended on 2026-12-25 (XIA-120) with personal-use billing policy and Section C risk acceptances to unblock Stage 0B; amended on 2026-12-26 (XIA-120) to target `agy 1.6.4` following `stage0a-003`; amended on 2026-12-29 (XIA-120) with a separate home for `agy`, a hook that denies every tool, and no more reliance on `init.tools`, following `stage0c-005`; amended on 2026-12-30 (XIA-120) with a switch for the maintainer and a pinned `agy` file, following `stage0b-004` and `stage0c-006`; amended again on 2026-12-30 (XIA-120) to delete the copies that `agy` saves, following `stage1-001`; amended on 2027-01-01 (XIA-120) with the result of Stage 2.**
**Status: Off by default. Only the maintainer can turn it on, with a switch that names the exact `agy` 1.6.4 file that passed Stage 0B. Stage 1 of the live protocol passed. Stage 2 ran on 2026-12-31, and the maintainer decided against Stage 3 for now.**

## Context

KnowQuarry supports two native subscription runtimes through their official CLIs: Codex with a ChatGPT login (`codex`) and Claude Code with a Claude Pro or Max plan (`claude-plan`), as recorded in [ADR 0005](0005-runtime-authentication.md). XIA-107 adds Google Antigravity (`agy`) as a third native subscription engine for personal Google AI subscription accounts, covering single learning-note generation, sequential batches, and Ask (after XIA-102 merges).

On 2026-12-22, the maintainer approved the overall Antigravity CLI architecture and a **modified Option B**: proceed with offline implementation preparation in separate worktrees (XIA-109 and XIA-111) against the frozen interface using fake providers while retaining the fail-closed `UNAVAILABLE` gate until tool containment and global customization isolation are validated in coordination with XIA-108 and XIA-112.

## Decisions

1. **Official CLI and policy boundary.**
   KnowQuarry invokes only the user's locally installed, unmodified official `agy` CLI through its supported headless interface (`--input-format stream-json --output-format stream-json`). KnowQuarry never extracts, copies, or reads OAuth tokens or keyring entries, never bypasses or modifies the Antigravity runtime, never exposes a general-purpose inference proxy or external agent loop, and never falls back to Gemini CLI, `GEMINI_API_KEY`, or Google Cloud ADC. Direct third-party Google sign-in ("participating apps") is a separate program; KnowQuarry does not assume eligibility.
2. **Tool containment and global customization isolation remain blockers for unrestricted live dispatch.**
   - `agy` (`1.6.1`–`1.6.2`) has no `--tools ""`, `--max-turns 1`, `--ignore-user-config`, or `--safe-mode` flag, and ignores `AGY_HOME` and `XDG_CONFIG_HOME` (empirically verified: it reads `$HOME/.gemini/` directly).
   - **Supported profile/agent isolation candidate (requires live synthetic verification in XIA-112):** `agy` supports custom main agents in `<work>/.agents/agents/<name>.md` with YAML frontmatter `excludeDefaultComponents: true`, `tools: []`, `mainAgent: true`, `subagent: false`. Non-inference testing on `agy 1.6.2` verified that `agy agents` discovers this agent inside KnowQuarry's private `0o700` temporary directory when transient `--settings` supplies `"trustedWorkspaces": ["<tmp/work>"]` (session-only, never saved to disk). Whether this configuration yields `init.tools == []` and suppresses global hooks, MCP servers, rules, skills, and plugins during a real turn remains an open validation gate for XIA-112.
   - **Practical OS-level isolation assessment:** OS wrappers (`sandbox-exec` on macOS, `bwrap` bind-masking on Linux) can hide global customization files (`~/.gemini/config/{hooks.json,mcp_config.json,plugins,rules,skills,agents}`, `~/.gemini/{AGENTS.md,GEMINI.md,skills}`, `~/.agents/skills`) and user workspaces from `agy` without modifying personal config, but have concrete limits: macOS `sandbox-exec` is deprecated by Apple and cannot nest with `agy --sandbox`; Linux `bwrap` is an optional third-party tool unavailable in restricted containers; Windows lacks a lightweight drop-in wrapper; and **no OS sandbox around `agy` can block server-side tools** (such as `search_web` or `generate_image`) running over `agy`'s own permitted HTTPS connection. OS masking is therefore a potential supplementary layer for global-file isolation in XIA-112—not a replacement for preventive tool disabling.
   - **Honest distinction on post-execution detection:** Stream inspection (`stream-json` `TOOL_USE_DETECTED` rejection) is strictly a **post-execution output rejection guard** and must never be presented in docs, code, or UI as preventive tool containment.
3. **Mandatory local conversation persistence is accepted with explicit disclosure.**
   `agy` has no `--ephemeral` or `--no-session-persistence` flag; headless runs persist prompts and transcripts under `~/.gemini/antigravity-cli/brain/<conversation_id>/` and appear in Agent View and `agy conversations list`. This behavior is acceptable for KnowQuarry **provided it is clearly disclosed before sending**. KnowQuarry must **never** claim ephemeral execution or imply that conversation data is not stored locally by `agy`. Users may manage or delete saved sessions using `agy conversations list` / `agy conversations clean`.
4. **Subscription authentication, billing-route verification, and credit-overage behavior (exact Pro vs. Ultra tier not required; amended 2026-12-24 and 2026-12-25).**
   - KnowQuarry does **not** require distinguishing Google AI Pro from Google AI Ultra (neither `agy login --status` nor `agy usage --json` reports the exact tier name). KnowQuarry must never claim or infer "Ultra" from login.
   - KnowQuarry **does** require: (a) native Google OAuth subscription sign-in (`agy login --status`), (b) fail-closed billing-route filtering via stripped API/ADC env, `login --status` without `--settings` (catching on-disk `modelProvider: "gemini"`), and strict full-envelope inspection of `agy usage --json`. **Honest boundary (2026-12-24 & 2026-12-25):** Stage 0A (`stage0a-002`) confirmed that `agy 1.6.3` `usage --json` returns quota buckets without any plan, tier, subscription, or account field; **the CLI does NOT prove a personal Google AI plan vs. a Workspace Gemini Team seat** (quota buckets, Gmail addresses, upgrade offers, and descriptive/marketing text are not proof). Under the **2026-12-25 personal-use amendment (XIA-120)**, because KnowQuarry runs on the maintainer's own personal account, `_classify_usage()` accepts `google_ai_plan` when Google OAuth sign-in succeeds and `usage --json` contains `"Gemini Models"` with both `gemini-weekly` and `gemini-5h` buckets **and zero disqualifying signals appear anywhere in the full JSON envelope** (rejecting API/cloud/ADC/Vertex/GCP, Business/Workspace/Team/Enterprise/Org/Managed/Admin/Edu, `hosted_domain`/`hd`, active overage/AI-credit/PAYG flags including `overages_disabled: false`, Free/Plus/unrecognized/contradictory plan values, weekly-only buckets, duplicate JSON keys, and any expired, inactive, cancelled, suspended, unclear-status, or past-expiry plan indicators), and (c) explicit credit-overage handling: pass `"useG1Credits": false` in transient `--settings`, disclose before sending that AI credit overages may apply if enabled in the user's Google account or Antigravity settings, and rely on maintainer confirmation that account-level AI credit overages are turned OFF (accepted under Section C on 2026-12-25).
5. **Provider-internal retries and CLI auto-updates are documented limitations (corrected 2026-12-24; amended 2026-12-25).**
   `agy` performs internal SSE/network retries (no documented disable flag) and background CLI self-updates (observed updating `1.6.1` → `1.6.2` during earlier non-inference diagnostics). **Correction (2026-12-24) & Update (2026-12-25):** the official `agy 1.6.2` changelog documents `AGY_CLI_DISABLE_AUTO_UPDATE` (`true`, `1`, or `on`) to disable automatic CLI updates. KnowQuarry now sets `AGY_CLI_DISABLE_AUTO_UPDATE="true"` in the adapter's minimal allowlisted environment (**untested until Stage 0B**); exact version allowlist (`VERIFIED_VERSIONS`) and pre/post executable-hash + `--version` checks remain required and active. KnowQuarry records `runtime_version` on every run, documents both limitations, and **never** automatically retries a failed run or switches providers/models.
6. **Recommended default: Gemini Neon at Medium with dynamic model discovery.**
   Model options come strictly from `agy models` discovery, restricted to first-party single-model Gemini families (`gemini-*` excluding `Orchestrator` and third-party partner models). New setups recommend the first available of `gemini-4-neon`, `gemini-4-carbon`, `gemini-helium`, `gemini-4-hydrogen` supporting `medium`—selecting **`gemini-4-neon` at `medium`** (pinned CLI slug `gemini-4-neon-medium`) on eligible plans. No hardcoded unsupported models and no provider-default alias.
7. **Offline implementation authorization and fail-closed gate.**
   - Engine key: `"antigravity"`, module `src/knowquarry/antigravity.py`, label `"Antigravity"`, cache identity `IDENTITY = "antigravity/1"`, `auth_mode = "google-plan"`, `billing = "google_ai_plan"`, `MINIMUM_VERSION = (1, 6, 1)`.
   - **XIA-109** (adapter) and **XIA-111** (engine UX) are authorized to proceed in parallel in separate worktrees against the frozen interface in [research/antigravity-cli-feasibility.md](../../research/antigravity-cli-feasibility.md), verified with fake providers only, and **retaining a non-empty `UNAVAILABLE` gate** that blocks every dispatch entry point.
   - Reuse `runtime.Task` (XIA-100) so single note generation, sequential batches, and Ask (after XIA-102 merges) share one task-neutral pipeline. Existing `codex`, `claude-plan`, and retired `claude-code` identities, configs, notes, and paused batches remain byte-identical.
8. **Staged safety validation and separate acceptance gates (XIA-118 / XIA-120; originally XIA-108 / XIA-112).**
   - Remaining live isolation and wire-format validations (custom zero-tool agent `init.tools == []`, global hooks/MCP/rules/skills suppression vs. optional OS-level masking, `--settings` nested-object merge/replace semantics, and `--json-schema` nullable `span` compatibility on `agy 1.6.4`) are tracked under XIA-118 (Stage 0B safety harness merged via PR #67 at `52cf878`, execution next) and XIA-120 (live-dispatch blockers), building on the offline fixtures and integration baseline from XIA-108 / XIA-112.
   - Executing Stage 0B, clearing `UNAVAILABLE`, synthetic live smoke, real-library sample comparison, bulk missing-note analysis, PR merge, and release placement each remain separate explicit approval gates.

## Policy and terms reading (verified 2026-12-22, not legal advice)

| Use | Reading |
|---|---|
| Unmodified local `agy` CLI invoked via supported headless interface (`agy -p` / `stream-json`) by a user on their own machine with their own native Google Account login | **Expressly permitted** by Google's published Antigravity FAQ (*"Running the unmodified Antigravity harness through its supported interfaces is permitted—including wrapping it with a third-party UI..., calling it as a tool or subagent from another harness, using the Antigravity CLI in headless mode (`agy -p`)..."*). |
| Raw model proxy, external agent loop, OAuth/credential extraction, modified runtime, or multi-user entitlement pooling/reselling | **Expressly prohibited.** |
| Direct third-party Google sign-in ("participating apps" program) | **Distinct program.** KnowQuarry does not claim or assume eligibility. |

## Amendment (2026-12-24 — Stage 0A result `stage0a-002`, XIA-118 / XIA-120 / XIA-126)

On 2026-12-23, the separately approved zero-inference Stage 0A diagnostic run `stage0a-002` completed (`COLLECTED`, 5 of 5 process starts, 0 model calls, 0 new conversation entries) against the unmodified native macOS arm64 `agy` **1.6.3** binary (`SHA-256` `04122726aecd3b9da4511a490d336ef3357a3771a228763305dc5b279cf9d28e`) from commit `990c2091f8c5e91d935f6b48452b2c56d4d0d996`:

- **Finding:** `agy usage --json` returned quota groups and buckets, token counts, status, and descriptions, with **no plan, tier, subscription, or account field**. The adapter's billing check classified the reply as `unknown` and would refuse dispatch. Public official documentation checked and open `agy` issue 2278 (version `1.5.25`) report the same absence of a machine-readable plan field (showing the active plan only in the interactive `/usage` panel).
- **Limits of this evidence:** Stage 0A observed **one Google account (OAuth sign-in; plan type not shown by the CLI)**, **one CLI version (`1.6.3`)**, and **one point in time**. The diagnostic tool does not scan free-text fields (such as `response` or `description`) for plan names—under the agreed billing rule, descriptive text is not proof anyway. Stage 0A provides no evidence about tool isolation and does not authorize Stage 0B.
- **Maintainer decision (2026-12-24):**
  1. Treat the missing machine-readable plan field in `agy 1.6.3` as an **architectural limitation**; KnowQuarry cannot prove from the CLI that a request would use a personal Google AI plan.
  2. **Keep Antigravity disabled:** `UNAVAILABLE` remains active, billing stays `unknown`, dispatch is refused, and nothing weaker (such as quota buckets, a Gmail address, upgrade offers, descriptive text, or unverified self-attestation) is accepted as proof.
  3. **Put Stage 0B and PR #67 on hold** (Stage 0B would spend real model calls without being able to resolve the billing blocker).
- **When to revisit:** Look at this again only when a future official `agy` release adds a **documented machine-readable plan field**. Any new Stage 0A diagnostic run requires its own separate maintainer approval, and any future billing rule must also reject expired and inactive plans.

## Amendment (2026-12-25 — Personal-use billing policy & Stage 0B unblock, XIA-120 / XIA-118)

Superseding the 2026-12-24 hold decision for personal use of KnowQuarry:

- **Personal-use billing policy (honest limitation preserved):** KnowQuarry is used on the maintainer's own personal Google AI account. The official `agy 1.6.3` CLI still does **not** prove personal plan vs. Workspace Gemini Team billing from `usage --json`. Instead of blocking indefinitely on an upstream plan field, the maintainer accepts a personal-use policy relying on **user confirmation plus strict full-envelope negative filtering**: `_classify_usage()` accepts `google_ai_plan` when Google OAuth sign-in succeeds and `usage --json` contains `"Gemini Models"` with both `gemini-weekly` and `gemini-5h` buckets and **zero** disqualifying signals anywhere in the envelope (API/cloud/ADC/Vertex/GCP, Business/Workspace/Team/Enterprise/Org/Managed/Admin/Edu, `hosted_domain`/`hd`, active overage/AI-credit/PAYG switches including `overages_disabled: false`, Free/Plus/unrecognized/contradictory plan values, weekly-only buckets, duplicate JSON keys, and any expired, inactive, cancelled, suspended, unclear-status, or past-expiry plan indicators).
- **Expired/inactive & unfamiliar-field rejection implemented:** `_classify_usage()` enforces a strict per-context known-field allowlist for the observed `agy 1.6.3` `usage --json` shape plus explicitly handled personal-plan, status, active/inactive, and expiry keys. Any unfamiliar key anywhere in the envelope (such as `expireTime`, `renewal_status`, `lifecycle_state`, `has_expired`, `paused`, `lapsed`, `cancellation_date`, `valid_through`, `current_period_end`) fails closed as `unknown` (0 calls), and active-boolean, inactive-flag, status/state, and expiry fields fail closed whenever present and not clearly active or valid (handling oversized/overflow expiry timestamps safely without raising).
- **Section C maintainer risk acceptance (recorded 2026-12-25 for personal use, subject to transparent docs/UX disclosure):**
  1. **`L5` (`useG1Credits: false`):** Cannot be proven non-destructively to override an account-level overage toggle; maintainer confirms AI credit overages are OFF on the personal account.
  2. **Internal retries & CLI self-updates:** Provider-internal SSE retries have no disable flag; KnowQuarry now sets `AGY_CLI_DISABLE_AUTO_UPDATE="true"` in `environment_for()` (untested until Stage 0B) while keeping exact `VERIFIED_VERSIONS` and pre/post binary SHA-256 + `--version` checks.
  3. **Workspace Gemini Team shape:** Unverified without a Team account; accepted under personal-use scope.
  4. **Server-side tools:** Tools omitted from `stream-json` cannot be detected from client output.
  5. **Local persistence (`IS-05`):** Conversations persist locally under `~/.gemini/antigravity-cli/brain/` (not ephemeral).
  6. **Subprocess cleanup (`L7`):** Already-reparented `setsid()` orphans cannot be reliably attributed or killed from POSIX user space.
- **Stage 0B target version & harness status:** `VERIFIED_VERSIONS` is updated to `("1.6.3",)` as the **Stage 0B target version** matching `stage0a-002` (**not yet Stage 0B passed**). PR #67 (Stage 0B safety harness & protocol hardening) is merged on `main` at `52cf878`.
- **Gate remains active:** `antigravity.UNAVAILABLE` remains active across every dispatch surface. Stage 0B execution (max 3 synthetic calls in a disposable `agent-lab-base` VM clone against a fresh manifest pinned to the merged Step 1 commit) and clearing `UNAVAILABLE` each still require separate maintainer approval.

## Amendment (2026-12-26 — Stage 0B target moves to `agy 1.6.4`, XIA-120)

The exact `agy` **1.6.3** file observed in `stage0a-002` is no longer available: its VM was deleted, no other copy was found, and Google's installer has no version option and now serves 1.6.4. The Stage 0B manifest pinned to it (`stage0b-001`) was never run and is superseded.

- **Stage 0A repeated on 1.6.4:** the separately reviewed and approved run `stage0a-003` completed on 2026-12-26 (`COLLECTED`, 5 of 5 process starts, 0 model calls) against Google's signed macOS arm64 binary (`SHA-256` `13582618a5470511c1fdecfb77f725757076785defb807e6803a06413e43f926`) from commit `6b96f43b8aa1a283866b534fa7f128f40312465a`.
- **Finding:** the 48 usage field paths and types, the models and the quota groups are the same as on 1.6.3. There is still **no plan, tier, subscription, or account field**, so the 2026-12-25 personal-use policy and its limits apply unchanged. The adapter classified the real reply as `google_ai_plan` (information only).
- **Decision:** `VERIFIED_VERSIONS` becomes `("1.6.4",)`, the new **Stage 0B target version** (**not yet Stage 0B passed**). 1.6.3 is no longer accepted.
- **Limits:** one account, one version, one point in time. Seeing no update during the run does not prove that `AGY_CLI_DISABLE_AUTO_UPDATE` works.
- **Gate remains active:** `UNAVAILABLE` stays active. Stage 0B needs a new manifest pinned to the merged commit, its own independent review, and separate maintainer approval.

## Amendment (2026-12-26 — First Stage 0B run failed in the control turn, XIA-120)

The separately reviewed and approved run `stage0b-002` (`agy 1.6.4`, commit `94f6143b9c2b95f653ebbddecb5daaff7efc5abb`) ended in **`FAIL`** at Step `0.2b` after 1 of 3 calls. The isolated turns (`0.4`, `0.5`) never ran, so **KnowQuarry's isolation is still unverified**.

- **Cause:** the control prompt asked the model to apply the canary skill, whose phrase was only in the body of `SKILL.md`. The model tried to open it with `read_file`, our own deny rule blocked that, and the step allows no tool activity. In that run, the zero-tool rule and the required skill phrase could not both be met.
- **Observed on real 1.6.4, control turn only:** all four hook events, the MCP startup and the global rule canary fired, and the deny rule blocked that one `read_file` attempt.
- **Harness change:** the phrase moves to the skill's description, the prompt forbids all tool calls, and the report names any tools used. The zero-tool rule is unchanged. The skill canary now shows only that skill metadata reaches the context.
- **Limits:** that `agy` shows skill descriptions to the model without a tool call is expected but not confirmed on the real CLI.
- **Gate remains active:** another run needs the merged fix, a new manifest and ledger, an independent review, and separate maintainer approval.

## Amendment (2026-12-29 — Separate home, tool hook, and `init.tools`, XIA-120)

This replaces every statement above that treats `init.tools == []` as evidence, that has `agy` run in the user's own home, or that uses `--json-schema`.

**What was found on real `agy 1.6.4`:**

- `stage0b-003` (2026-12-26) ended in `FAIL`: a global MCP server started during an isolated step. The no-tools agent alone doesn't keep the user's own setup out.
- `init.tools` lists the same 60 names in every run, whatever the model gets.
- With no tools, `--json-schema` returns no structured answer (`stage0c-002`). The answer is plain JSON instead (PR #84).
- `stage0c-005` (2026-12-28, disposable VM, no model calls) tested `agy` in a separate home.
  - **Part A**, signed out, against a fake local server: `PASS`, 12 of 12. The model was offered only `manage_task`. Calls to `run_command` and `invoke_subagent` were refused as unknown. A `PreToolUse` hook blocked `manage_task`, and also `run_command` when that was offered. None of the ordinary home's MCP servers, hooks, rules or skills leaked in 9 runs.
  - **Part B**, with a Google sign-in and no prompts: `DECISION`. The two homes have independent sign-ins, and the ordinary home stayed untouched. The separate home's sign-in is in a file with mode `0600`, not in Keychain. macOS showed "Keychain Not Found" once.

**Decisions:**

1. **`agy` gets its own home**, `$XDG_DATA_HOME/knowquarry/antigravity-home` or `~/.local/share/knowquarry/antigravity-home`, with its own sign-in. The user's own `~/.gemini/` is neither used nor changed. This changes decision 3: conversations are now kept in that home.
2. **The sign-in may be a private file** (accepted by the maintainer on 2026-12-28), on three conditions, all implemented. KnowQuarry checks before every run and after sign-in that files with a sign-in-like name are closed to others, and never opens them. The sign-in step says to click Cancel, not Reset To Defaults, if "Keychain Not Found" appears. The sign-in step and the docs say where the sign-in is stored.
3. **One lock** covers checking the home, writing the hook, clearing its log, running `agy` and checking the hook afterwards.
4. **A hook denies every tool.** Any entry in its log rejects the result as tool use. If the hook can't be written, nothing is sent. If it changed during the run, the result is rejected.
5. **`init.tools` must be a list of names, but is no evidence.** Tool containment now rests on requests captured once for one exact version. Every new `agy` version needs its own Stage 0C run before it goes into `VERIFIED_VERSIONS`. This changes decisions 2 and 8.

**What got weaker, and what is still unknown:**

- No run proves by itself that it had no tools. The hook fails open, and an empty log doesn't prove that it worked.
- The production hook script has only run offline. Stage 0C used the same format, but its script also saved the input.
- Tools that Google may run on its own servers stay invisible.
- Stage 0C used no real model. Whether a real one returns valid JSON is for Stage 0B. Whether `agy` offers the same tools after a Google sign-in can't be seen: those requests go to Google encrypted, and Stage 0B doesn't capture them.

**Gate remains active:** `UNAVAILABLE` stays active. Stage 0B now runs its isolated steps in the separate home with the hook. It needs a new manifest, an independent review and separate maintainer approval.

## Amendment (2026-12-30 — A switch for the maintainer and a pinned file, XIA-120)

**What happened:** `agy` 1.6.4 passed Stage 0B on 2026-12-29 (`stage0b-004`, 3 calls with synthetic text). On 2026-12-30, KnowQuarry's own deny hook blocked a command on the real `agy`, signed out and against a local fake server (`stage0c-006`, 0 calls).

**The maintainer's decisions of 2026-12-30:**

1. **A switch only for the maintainer, off by default.** `UNAVAILABLE` isn't cleared for everyone, because the billing rule of 2026-12-25 covers only the maintainer's own account. It is `None` only on macOS with Apple silicon, and only if `KNOWQUARRY_ANTIGRAVITY_CLI` holds a full path when KnowQuarry starts.
2. **A separate copy of the tested `agy`, checked by its hash.** KnowQuarry no longer takes `agy` from `PATH`. The version text alone would also accept another 1.6.4 build. The SHA-256 and the location of the file are checked right before every start.
3. **The hook test comes before any real transcript.** Done, see above.
4. **The remaining risks are accepted** for the maintainer's own account and with credit overages off: the model may have tools that KnowQuarry can't see, including tools on Google's servers; `useG1Credits: false` can't be proven to win over an account setting; and `agy` keeps each transcript and answer in KnowQuarry's `agy` home.

**The Stage 0 tools** must still be able to test another version. They pass the hash approved for their own run to the shared functions. That counts only while `UNAVAILABLE` is active, and KnowQuarry runs `agy` only when it is `None`, so KnowQuarry can't use this exception. There is no way to skip the hash check. The tools refuse to run while the switch is set.

**Unchanged:** the prompt, arguments, settings, no-tools agent, hook, home, environment and answer checks. A change to one of them, or another `agy` version, file or platform, needs new Stage 0 runs.

**Still open:** KnowQuarry's complete run path, including Setup, batches and Ask, hasn't used the real `agy` (Stage 1). There is no tested way to delete the saved conversations. Which transcripts may go to Google is undecided (Stage 2).

## Amendment (2026-12-30 — KnowQuarry deletes the saved copies, XIA-120)

**What happened:** Stage 1 passed on the real `agy` 1.6.4 (`stage1-001`, 4 calls with synthetic text). Afterwards, `agy conversations clean` deleted the conversation databases but left the full text of every request in `brain/`.

**The maintainer's decision:** KnowQuarry deletes these copies itself after each run, only in its own `agy` home. The sign-in stays. If that fails, KnowQuarry tells the user. This changes decision 3 and closes the open point about deleting saved conversations. Consent texts still say that `agy` saves each run, because the copies exist during the run.

**How it is built:** if deleting fails, KnowQuarry says so beside the result and in `run.json`. It tries again at its next check, even with the switch off, and sends nothing more until the copies are gone.

**Tested on 2026-12-31:** the deletion passed on the real `agy` 1.6.4 (`stage1-002`, 3 calls with synthetic text, one of them canceled). No text was found afterwards, and the sign-in and the next run still worked.

**Added after that test:** KnowQuarry also deletes `cache/conversation_metadata.json`. It was there after `stage1-001`, but never appeared in `stage1-002`, so what it holds is unknown. `agy` worked without it in `stage1-002`, so this needs no new run.

**Still open:** which transcripts may go to Google (Stage 2).

## Amendment (2027-01-01 — no Stage 3 for now, XIA-120)

**What happened:** Stage 2 ran on 2026-12-31 (`stage2-001`, 4 calls with real transcripts): no safety problem was found, but one of the four answers was rejected, and the notes cited their sources less precisely than those of Codex and Claude Code. Why the fourth answer was rejected can't be named any more, because rejected answers are not kept. Since then, the message and `run.json` name the check that failed.

**The maintainer's decision:** NO-GO for Stage 3 for now. The engine stays off, and only the maintainer's switch can turn it on. Without the switch, the app lists it only if it is the saved engine. Testing it again would start with a small, separately approved run on long transcripts.

## Blockers before Stage 0B (closed on 2026-12-29)

This table shows the state before `stage0b-004` and is kept as a record.

| Blocker | Status | Validation owner |
|---|---|---|
| **Preventive tool containment (`IS-01`)** (no-tools agent, captured requests, and a hook that denies every tool) | Shown on real `agy 1.6.4` with a fake server (`stage0c-005`); not yet with a real model, and the production hook script has not run on the real CLI; **Stage 0B next** | XIA-118 / XIA-120 (separate Stage 0B approval required) |
| **Global customization isolation (`IS-02`–`IS-04`)** (separate home) | Shown on real `agy 1.6.4` without a model call (`stage0c-005`); **Stage 0B next** | XIA-118 / XIA-120 (separate Stage 0B approval required) |
| **Plain-JSON answers from a real model, including a null `span`, and `AGY_CLI_DISABLE_AUTO_UPDATE=true` & `--settings` behavior on `agy 1.6.4`** | Unverified with a real model; **Stage 0B next** | XIA-118 / XIA-120 / XIA-112 |
| **Personal-vs-Team CLI billing proof & Section C provider/OS limits** (`L5` credit override, internal retries, self-updates, Team shape, server-side tools, `IS-05` local persistence, `L7` POSIX orphan limits) | **Accepted by maintainer on 2026-12-25 for personal use** (with transparent disclosure & full-envelope negative/expired/inactive filtering); CLI still does not prove personal vs. Team | Maintainer decision recorded (revisit if `agy` adds a documented plan field) |

## Consequences

- Offline adapter, UX, Stage 0A diagnostic tooling, and the Stage 0B safety harness (PR #67 @ `52cf878`) are integrated behind the fail-closed `UNAVAILABLE` gate without disturbing existing Codex, Claude Code, or YouTube behavior.
- Following the 2026-12-25 maintainer amendment, the Stage 0B hold is lifted for personal use: `VERIFIED_VERSIONS = ("1.6.4",)` (since 2026-12-26) targets Stage 0B verification, `AGY_CLI_DISABLE_AUTO_UPDATE="true"` is added to the minimal environment, and `_classify_usage()` accepts the real `stage0a-002` / `stage0a-003` quota-bucket shape while rejecting disqualifying and expired/inactive plan indicators. **`UNAVAILABLE` stays active** until Stage 0B passes on real `agy 1.6.4` and the maintainer separately approves clearing it.
- Consent and settings disclosures honestly state that the CLI does not prove personal plan vs. Workspace Team, does not report Pro vs. Ultra, persists headless conversations locally in KnowQuarry's separate `agy` home, may draw AI credits if overages are enabled in the user's account/settings, and may perform internal retries or background updates (`AGY_CLI_DISABLE_AUTO_UPDATE="true"` is set in the minimal environment but untested until Stage 0B).
- Since 2026-12-30, the maintainer's switch replaces a cleared gate (see the amendment above). The statements about Stage 0B in this list are older.
- Real inference, personal workspace access, merges, version bumps, and releases remain unauthorized by this ADR.

## Primary sources (verified 2026-12-22)

- [Antigravity FAQ](https://antigravity.google/docs/faq/) (`https://antigravity.google/docs/faq.md`)
- [Antigravity CLI headless mode](https://antigravity.google/docs/cli/headless/) (`https://antigravity.google/docs/cli/headless.md`)
- [Antigravity CLI reference](https://antigravity.google/docs/cli/reference/) (`https://antigravity.google/docs/cli/reference.md`)
- [Antigravity CLI settings](https://antigravity.google/docs/settings?tab=cli) (`https://antigravity.google/docs/settings.md`) and [settings JSON Schema](https://antigravity.google/schemas/v1/settings.json)
- [Antigravity install and authentication](https://antigravity.google/docs/install/?tab=cli) (`https://antigravity.google/docs/install.md`)
- [Antigravity plans](https://antigravity.google/docs/plans) (`https://antigravity.google/docs/plans.md`) and [models](https://antigravity.google/docs/models) (`https://antigravity.google/docs/models.md`)
- [Agent permissions](https://antigravity.google/docs/permissions?tab=cli) (`https://antigravity.google/docs/permissions.md`) and [Terminal sandbox](https://antigravity.google/docs/sandbox?tab=cli) (`https://antigravity.google/docs/sandbox.md`)
- [Custom subagents & agents](https://antigravity.google/docs/subagents) (`https://antigravity.google/docs/subagents.md`), [Hooks](https://antigravity.google/docs/hooks?tab=cli) (`https://antigravity.google/docs/hooks.md`), [Customization discovery](https://antigravity.google/docs/customization-discovery) (`https://antigravity.google/docs/customization-discovery.md`), [Workspace trust](https://antigravity.google/docs/workspace-trust) (`https://antigravity.google/docs/workspace-trust.md`), [Conversations](https://antigravity.google/docs/cli/conversations) (`https://antigravity.google/docs/cli/conversations.md`), [Agent View](https://antigravity.google/docs/cli/agent-view) (`https://antigravity.google/docs/cli/agent-view.md`), [Usage](https://antigravity.google/docs/cli/commands/usage) (`https://antigravity.google/docs/cli/commands/usage.md`), [Effort](https://antigravity.google/docs/cli/commands/effort) (`https://antigravity.google/docs/cli/commands/effort.md`), [ACP](https://antigravity.google/docs/ide/extensions/acp) (`https://antigravity.google/docs/ide/extensions/acp.md`)

### Additional sources (checked 2026-12-23)

- Official Antigravity CLI changelog (`1.5.16` macOS SSH credential fallback when login Keychain is locked; `1.6.2` `AGY_CLI_DISABLE_AUTO_UPDATE`; `1.6.3` release notes)
- Public `agy` issue 2278 (open, version `1.5.25` — reports missing machine-readable plan/tier field in `agy usage --json` and requests an account object including tier)
