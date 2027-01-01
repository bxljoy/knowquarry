# ADR 0005 · Authenticate model runtimes through their official CLIs only

Accepted by the maintainer on 2026-12-16

## Decision

KnowQuarry supports these runtime modes. Authentication does not need to match across providers.

| Mode | Status | Spending control |
|---|---|---|
| Codex CLI with the user's own ChatGPT login (`--provider codex`) | Preferred default for user-initiated analysis | Plan limits. No USD budget |
| Codex CLI with an explicit `CODEX_API_KEY` (`--auth api-key --allow-paid-api`) | Optional | No CLI cost cap. Set a spend limit in the OpenAI project |
| Claude Code with an explicit `ANTHROPIC_API_KEY` (`--provider claude-code`) | Retained unchanged | Required `--max-budget-usd` |
| Claude subscription login through KnowQuarry | Out of scope | None |
| Third-party OAuth proxies or credential reuse | Out of scope | None |

KnowQuarry never reads, copies, exports or manages OAuth credentials. It never impersonates a native client and never bypasses a provider's subscription rules. For ChatGPT mode it passes only the `CODEX_HOME` path to the official CLI.

## Rationale

Subscription login avoids per-token API charges for personal analysis, but only where the provider officially supports it. OpenAI documents that `codex exec` reuses the saved CLI login. Claude Code in `--bare` mode reads only `ANTHROPIC_API_KEY`. Removing `--bare` to allow a Claude subscription would weaken the isolation reviewed in PR #11, and the policy for third-party harnesses is ambiguous. The account risk is not worth it.

## Consequences

- **No silent paid fallback.** ChatGPT mode strips `OPENAI_API_KEY` and `CODEX_API_KEY` from the child environment. It fails closed unless `codex login status` reports a ChatGPT login, and it sets `forced_login_method="chatgpt"`. On Plus and Pro, OpenAI may let eligible requests spend ChatGPT credits the user already holds after the plan limit. KnowQuarry cannot see or disable this. The user controls it in their ChatGPT account.
- **Limits are separate from billing.** Every remote run has a wall-time timeout: default 600 s, maximum 1,800 s. At most one remote task runs per workspace. Model runs are not retried automatically. A usage or rate limit fails with `quota_exhausted`. USD budgets remain mandatory only for Claude Code API runs.
- **Truthful usage.** Run records store provider, login mode, billing class, CLI version, durations and the token usage the CLI reports. Subscription runs record `cost_usd: null`. KnowQuarry never turns token counts into an API price estimate.
- **User-initiated versus unattended.** OpenAI recommends API keys for programmatic and CI/CD workflows. It allows ChatGPT-managed login only on trusted private infrastructure, never for public repositories. ChatGPT mode is therefore for runs the user starts. A future scheduler must use an API-key mode or document why the user's own machine counts as trusted private infrastructure.
- **Weaker tool isolation for Codex.** Codex has no flag that disables tools. The adapter uses `--sandbox read-only` and rejects any run whose event stream shows a command, file change, web search or MCP call. See the [Codex adapter review](../CODEX_ADAPTER.md).
- **Standalone skill.** The learning skill stays usable interactively inside Claude Code or Codex, without KnowQuarry managing authentication or invoking either CLI. See [skill setup](../SKILL_SETUP.md).
- **Build for today.** Only the single-source `analyze` path uses remote runtimes in this change. Weekly `run` with model runtimes comes in a later change, with tasks per run, no automatic retries and a stop on quota exhaustion.

## Amendment, 2026-12-20

- **Claude Code's own retries and model changes are turned off** where it documents a setting, and versions without those settings are refused. This makes "not retried automatically" true inside the CLI too, apart from the exceptions listed in the [adapter review](../CLAUDE_CODE_ADAPTER.md).
- **Adapters declare their cache identity** instead of using their file's hash. Existing notes still match. A change that could alter results needs a new identity.

- **Both engines are set up the same way** ([`engines.py`](../../src/knowquarry/engines.py)). Setup suggests the only ready one, or asks. A saved engine is never replaced, and one that isn't ready blocks sending. New Claude Code setups use Claude Opus 5.5 at Medium effort.
- **Claude subscription sign-in is deferred, no longer ruled out.** This supersedes "out of scope" above. Anthropic's published terms let users sign in to the unmodified Claude Code themselves, but restrict third-party products from offering claude.ai login without prior approval. It needs a written answer from Anthropic and a separate decision by the maintainer. Whether `--bare`, which ignores that sign-in, is acceptable in the API-key mode is part of the same question.

The supported sign-in modes are unchanged: Codex with ChatGPT, Codex with an explicit API key from the command line only, and Claude Code with an explicit API key and a required budget. Third-party OAuth and credential reuse stay out of scope.

## Amendment, 2026-12-20: Claude Code API-key mode removed

This supersedes the Claude Code rows of the table above and the parts of the previous amendment about running it.

- **Decision:** the maintainer wants one Claude Code mode, with the user's own Pro or Max plan, matching Codex with ChatGPT. The API-key mode is removed instead of being kept beside it.
- **Until then Claude Code can't run.** Using a Claude plan still needs a written answer from Anthropic and a separate approval. The question has not been sent, and no permission is assumed. Setup shows the option as not available.
- **Nothing is converted.** Saved settings, commands and paused batches from the API-key mode are recognized and refused with an explanation. Reading them as consent to use a subscription would change who is billed.
- **History stays.** Notes, run records and cache identities are unchanged. The Claude identity now stands for the removed mode only, so a later mode needs its own.
- **Codex is unaffected,** including its API-key mode on the command line. Direct API providers, if added, are separate engines with their own keys.

The supported sign-in modes are now Codex with ChatGPT, and Codex with an explicit API key from the command line only.

## Amendment, 2026-12-20: Claude Code with the user's Claude plan

This replaces the parts of the amendments above that wait for a written answer from Anthropic.

**Decision.** The maintainer enabled this mode without waiting for that answer. KnowQuarry is first of all their own local, open-source learning tool, and they use their own plan on their own computer. Anthropic has not approved it, and this is not a claim that the risk is gone.

**What stays open.** A reading of Anthropic's published terms, not legal advice:

| Use | Reading |
|---|---|
| A person runs KnowQuarry on their own computer, with their own plan | Close to what the terms describe: an end user signed in to the unmodified program. It is unclear whether transcript analysis started by another program counts as "ordinary, individual usage". Anthropic can enforce its rules without notice |
| KnowQuarry is published with this mode, for example on PyPI | Unresolved. The terms don't allow developers "to route requests through Free, Pro, Max, or Ultra plan credentials on behalf of their users", and the Agent SDK page asks for prior approval. Running Claude Code in a product also needs the Commercial Terms |

Publishing is therefore a separate decision that has to consider the second row. The terms and the Agent SDK page were read again for v0.4.0 on 2026-12-20: the quoted wording is unchanged, and no answer from Anthropic has been received. The maintainer then approved publishing v0.4.0 with this mode on 2026-12-20, accepting that the question stays open. For v0.5.0, both pages were read again on 2027-01-01 and still have the quoted wording. The maintainer then approved publishing v0.5.0 on 2027-01-01, accepting again that the question stays open. Ask uses this mode too. If Anthropic objects or changes its terms, the mode is adjusted or removed. Setting `UNAVAILABLE` in [`claude_plan.py`](../../src/knowquarry/claude_plan.py) to a text stops every entry point.

- **A separate engine, `claude-plan`.** The old name `claude-code` stands for the API-key mode. Its settings, commands, notes and paused batches therefore can't become plan requests.
- **Never API billing.** Claude Code gets an environment without keys, tokens or other providers' settings, and no user settings files. Before every run it must report a claude.ai sign-in with Anthropic and a Pro or Max plan. Anything else, or anything unclear, stops before sending. Team and Enterprise plans are not accepted.
- **Only the official CLI's own sign-in.** KnowQuarry never opens, stores or forwards credentials, and doesn't change Claude Code, its settings or its sign-in methods.
- **An exact model is required.** The provider default and aliases can change, and the model that answered couldn't be checked. Fable models are refused, because Claude Code can bill them to usage credits without asking.
- **Usage credits stay the user's choice.** If turned on in the Claude account, Claude may use them after the plan limit. KnowQuarry can't see or prevent that, and says so before sending.
- **Costs are recorded as unknown.** Claude Code's own estimate assumes API prices.

The supported sign-in modes are now Codex with ChatGPT, Codex with an explicit API key from the command line only, and Claude Code with a Claude Pro or Max plan. See the [adapter review](../CLAUDE_CODE_ADAPTER.md) for the isolation and its measurements.

## Cross-reference, 2026-12-22: Antigravity CLI runtime (ADR 0009)

A third native subscription engine—Google Antigravity (`agy` CLI with a personal Google AI plan, engine key `antigravity`, cache identity `antigravity/1`)—is governed by [ADR 0009](0009-antigravity-cli-runtime.md) and documented in the [Antigravity adapter review](../ANTIGRAVITY_ADAPTER.md). Its offline adapter and engine UX are off by default. Since 2026-12-30, only a switch for the maintainer turns them on, with one tested `agy` file. Existing Codex and Claude Code sign-in modes, cache identities, and notes are unchanged.

Sources: [Claude Code legal and compliance](https://code.claude.com/docs/en/legal-and-compliance), [Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview), [Codex authentication](https://developers.openai.com/codex/auth), [non-interactive mode](https://developers.openai.com/codex/noninteractive), [CI/CD authentication](https://learn.chatgpt.com/docs/auth/ci-cd-auth.md), [pricing](https://developers.openai.com/codex/pricing).
