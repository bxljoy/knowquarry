# ADR 0009 · Antigravity CLI runtime architecture, modified Option B, and fail-closed contract

Proposed on 2026-12-22 (XIA-110); **architecture and modified Option B approved by the maintainer on 2026-12-22 for offline implementation preparation behind a fail-closed `UNAVAILABLE` gate.**
**Status: Accepted for offline implementation (XIA-109 / XIA-111); unrestricted live dispatch remains blocked pending safety validation (XIA-108 / XIA-112).**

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
4. **Subscription authentication, billing-route verification, and credit-overage behavior (exact Pro vs. Ultra tier not required).**
   - KnowQuarry does **not** require distinguishing Google AI Pro from Google AI Ultra (neither `agy login --status` nor `agy usage --json` reports the exact tier name). KnowQuarry must never claim or infer "Ultra" from login.
   - KnowQuarry **does** require: (a) native Google OAuth subscription sign-in (`agy login --status`), (b) billing-route verification via stripped API/ADC env, `login --status` without `--settings` (catching on-disk `modelProvider: "gemini"`), and `agy usage --json` confirming consumer `gemini-weekly` + `gemini-5h` quota buckets (rejecting API-key, GCP PAYG, Gemini Enterprise, Workspace PAYG, Free/Plus weekly-only, signed-out, and unknown states; Workspace Gemini Team JSON differentiation to be verified in XIA-112), and (c) explicit credit-overage handling: pass `"useG1Credits": false` in transient `--settings`, disclose before sending that AI credit overages may apply if enabled in the user's Google account or Antigravity settings, and verify actual override precedence in XIA-112.
5. **Provider-internal retries and CLI auto-updates are documented limitations.**
   `agy` performs internal SSE/network retries and background CLI self-updates (observed updating `1.6.1` → `1.6.2` during non-inference diagnostics) with no documented disable flags. KnowQuarry records `runtime_version` on every run, documents both limitations, and **never** automatically retries a failed run or switches providers/models.
6. **Recommended default: Gemini Neon at Medium with dynamic model discovery.**
   Model options come strictly from `agy models` discovery, restricted to first-party single-model Gemini families (`gemini-*` excluding `Orchestrator` and third-party partner models). New setups recommend the first available of `gemini-4-neon`, `gemini-4-carbon`, `gemini-helium`, `gemini-4-hydrogen` supporting `medium`—selecting **`gemini-4-neon` at `medium`** (pinned CLI slug `gemini-4-neon-medium`) on eligible plans. No hardcoded unsupported models and no provider-default alias.
7. **Offline implementation authorization and fail-closed gate.**
   - Engine key: `"antigravity"`, module `src/knowquarry/antigravity.py`, label `"Antigravity"`, cache identity `IDENTITY = "antigravity/1"`, `auth_mode = "google-plan"`, `billing = "google_ai_plan"`, `MINIMUM_VERSION = (1, 6, 1)`.
   - **XIA-109** (adapter) and **XIA-111** (engine UX) are authorized to proceed in parallel in separate worktrees against the frozen interface in [research/antigravity-cli-feasibility.md](../../research/antigravity-cli-feasibility.md), verified with fake providers only, and **retaining a non-empty `UNAVAILABLE` gate** that blocks every dispatch entry point.
   - Reuse `runtime.Task` (XIA-100) so single note generation, sequential batches, and Ask (after XIA-102 merges) share one task-neutral pipeline. Existing `codex`, `claude-plan`, and retired `claude-code` identities, configs, notes, and paused batches remain byte-identical.
8. **Staged safety validation and separate acceptance gates (XIA-108 / XIA-112).**
   - Remaining isolation and billing validations (custom zero-tool agent `init.tools == []`, global hooks/MCP/rules/skills suppression vs. optional OS-level masking, `--settings` nested-object merge/replace semantics, `useG1Credits: false` precedence, Workspace Team `usage --json` shape, and `--json-schema` compatibility) are coordinated with XIA-108 (offline fixtures and safety matrix) and XIA-112 (integration and pre-dispatch verification).
   - Clearing `UNAVAILABLE`, synthetic live smoke, real-library sample comparison, bulk missing-note analysis, PR merge, and release placement each remain separate explicit approval gates.

## Policy and terms reading (verified 2026-12-22, not legal advice)

| Use | Reading |
|---|---|
| Unmodified local `agy` CLI invoked via supported headless interface (`agy -p` / `stream-json`) by a user on their own machine with their own native Google Account login | **Expressly permitted** by Google's published Antigravity FAQ (*"Running the unmodified Antigravity harness through its supported interfaces is permitted—including wrapping it with a third-party UI..., calling it as a tool or subagent from another harness, using the Antigravity CLI in headless mode (`agy -p`)..."*). |
| Raw model proxy, external agent loop, OAuth/credential extraction, modified runtime, or multi-user entitlement pooling/reselling | **Expressly prohibited.** |
| Direct third-party Google sign-in ("participating apps" program) | **Distinct program.** KnowQuarry does not claim or assume eligibility. |

## Remaining blockers before clearing `UNAVAILABLE`

| Blocker | Status | Validation owner |
|---|---|---|
| **Preventive tool containment** (`--agent knowquarry-no-tools` with `excludeDefaultComponents: true` + `tools: []` yielding `init.tools == []`, including blocking uncovered built-in tools like `search_web`, `invoke_subagent`, `schedule`, `generate_image`, `run_workflow`) | Unverified on live `agy` turn | XIA-108 (test case) + XIA-112 (approved synthetic check) |
| **Global customization isolation** (whether `excludeDefaultComponents: true` suppresses `~/.gemini/config/hooks.json`, `mcp_config.json`, plugins, global `AGENTS.md`/`GEMINI.md`, and global skills—or whether scoped OS-level path masking is needed) | Unverified on live `agy` turn | XIA-108 (fixtures) + XIA-112 (approved synthetic check) |
| **`--settings` nested-object & `useG1Credits: false` precedence** (override vs. merge with disk `settings.json` and App account toggle) | Unverified on live `agy` turn | XIA-112 |
| **Workspace Gemini Team vs. personal Pro/Ultra `usage --json` distinction & `--json-schema` `span` compatibility** | Unverified on live `agy` | XIA-112 |

## Consequences

- Parallel offline development can start immediately on XIA-109 and XIA-111 in separate worktrees without waiting indefinitely for upstream `agy` flags, while fail-closed safety (`UNAVAILABLE`) prevents accidental real dispatch until XIA-108 and XIA-112 close the remaining blockers.
- Consent and settings disclosures honestly state that `agy` persists headless conversations locally under `~/.gemini/antigravity-cli/`, does not report Pro vs. Ultra, may draw AI credits if overages are enabled in the user's account/settings, and may perform internal retries or background updates.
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
