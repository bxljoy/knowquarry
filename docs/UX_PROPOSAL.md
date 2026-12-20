# Interactive experience proposal

Status: **approved 2026-12-16** with the decisions below. Written against `main` at `49f64ff`; milestones are implemented in separate PRs.

## Decisions

| Topic | Decision |
|---|---|
| Install and launch | `uv tool install knowquarry`, then `knowquarry`: setup wizard on first launch, dashboard after that, in interactive terminals only. Every existing subcommand stays backward compatible |
| UI framework | Textual, as a **required** dependency. The argparse CLI stays; no Typer migration |
| Configuration | `~/.config/knowquarry/config.toml`, separate from the workspace, managed by the UI. Never overwritten without confirmation. **Saved preferences never authorize sending data or paid execution** |
| Authentication | Codex through its official `codex login`, detected, never managed. Claude Code through its official `claude auth login` in the same way, with a Pro or Max plan only. It is switched off until that use is cleared (ADR 0005) |
| Sources | Discovery and acquisition are separate ([ADR 0006](adr/0006-source-access.md)). Subscriptions and incremental discovery are core. A video without a transcript is *awaiting acquisition*. Open acquisition questions never block onboarding or local learning |
| Scheduling | Collection only. Scheduled model execution stays out of scope |

## Goal

Install KnowQuarry, type `knowquarry`, answer a few questions, and start learning. The user should not need to know about runtime adapters, login modes, source IDs, profile files or flags. Underneath, KnowQuarry stays the same local-first CLI. Every existing subcommand keeps working for scripts, tests and automation.

## What exists today

| Area | Current state | Consequence for the UI |
|---|---|---|
| Entry point | `cli.py`: argparse with required subcommands. With no subcommand, `knowquarry` exits with a usage error. | The no-argument behaviour is free to define. Scripts can't depend on it. |
| Configuration | **None.** The workspace is a flag defaulting to `~/KnowledgeBase/KnowQuarry`. Provider, model, profile and timeout are per-call flags. | Needs a new, small config module. This is the main real gap. |
| Workspace | `sources/local/<sha256>/` (immutable, checksummed), `analyses/<sha256>/<analysis key>/`, `weekly.sqlite3`, `digests/`, `.knowquarry/<provider>/run-*/`, lock files | Reusable as is. The library and note views can be built from these files. No new database. |
| Doctor | Python version, workspace writable, whether `claude`, `codex`, `uv`, `node`, `yt-dlp` are on PATH | Reusable as the wizard's first step once it returns structured, per-check results |
| Codex login | `codex.check_chatgpt_login` runs the official `codex login status` and fails closed | Reusable for detection once it reports a state instead of only raising |
| Analysis | `analysis.analyze(root, args)` handles mock, candidate, Codex and Claude Code. It enforces consent, locks, validation and atomic publication | Reusable unchanged in substance. It currently reads an argparse namespace |
| Queue | `weekly.py`: SQLite jobs, retry, digest. `finish_job` hard-codes the mock provider | The pending-queue view reads it. Model-backed queue processing needs a provider parameter |
| Profiles | `general` and `ai-engineering`, bundled. Names are hard-coded in `Settings` | Fine for a picker. Output language lives in the profile today |
| Errors | `Failure` messages are fixed and user-safe by design | Can be shown in the UI verbatim. |
| **YouTube** | M3.1 adds single-video subtitle acquisition via yt-dlp for permitted content. `discover` still reads a local JSON catalog. | Reuse the acquisition path for subscription collection in M3.2–M3.3. |
| Scheduler | Not implemented; deferred in the plan; macOS launchd intended | The wizard can record a preference but must not install anything |

## Technology

Textual was compared with Typer, Rich and Questionary.

| | Textual | Typer + Rich + Questionary |
|---|---|---|
| Shape | Full-screen app: screens, tables, keyboard and mouse, modal dialogs, background workers | Sequential prompts and printed output |
| Wizard | Good: a screen per step, with back and forward | Good: this is what it's built for |
| Dashboard, library, queue | Natural: sortable `DataTable`, multi-select, live status | Weak: no persistent view. Selecting from long lists is clumsy. Re-printing replaces a dashboard |
| Progress for a 1–2 minute model run | Worker thread plus live status, with the UI still responsive | Spinner. Blocks the terminal |
| Offline testing | `App.run_test()` with a headless `Pilot`, which works in pytest and CI | Possible, but prompts are awkward to drive in tests |
| Dependencies (PyPI today) | `textual` 8.2.8, which pulls Rich, markdown-it-py, Pygments, platformdirs and typing-extensions. All pure Python and permissively licensed | `typer` 0.29.3 pulls pydantic. `questionary` 2.1.1 pulls prompt_toolkit |
| Fit with the CLI | Sits beside argparse | Typer would invite rewriting a working argparse CLI for no user benefit |

**Chosen: Textual for both the wizard and the app, as a required dependency; argparse stays for the CLI.** One framework covers onboarding and the dashboard, and the wizard is the first slice of the same app. Textual is imported lazily, only when the UI starts, so subcommands and scripts load nothing new. KnowQuarry previously had no runtime dependencies. The lockfile pins the new ones, and THIRD_PARTY_NOTICES and the release review list them.

## Launch behaviour

```mermaid
flowchart TD
  A[knowquarry] --> B{Subcommand given?}
  B -- yes --> C[Existing CLI, unchanged]
  B -- no --> D{stdin and stdout are TTYs,<br/>TERM is not dumb,<br/>CI and KNOWQUARRY_NO_UI unset?}
  D -- no --> E[Print short help, exit 2.<br/>Never start a UI]
  D -- yes --> F{Valid configuration?}
  F -- no --> G[Setup wizard]
  F -- yes --> H[Dashboard]
  G --> H
```

There are also two explicit subcommands: `knowquarry setup` runs the wizard again, and `knowquarry ui` opens the dashboard. Both refuse to start without a terminal.

## Setup wizard

The wizard shows the current step and offers **Back**. Preview mode skips model selection. Preferences are saved at Review; explicitly approved sign-in and installation can take effect sooner.

| # | Step | Behaviour and default | Safety |
|---|---|---|---|
| 1 | Environment | Runs the checks: Python, `codex`, `claude`, workspace writability. Shows ✓ or "not found" with a one-line install hint | Detects only. Never installs anything |
| 2 | Workspace | Default `~/KnowledgeBase/KnowQuarry`. If it already holds sources or notes: "Use existing workspace (42 sources, 17 notes)" | Never moves, clears or overwrites. Refuses symlinks, as today. A non-empty unknown folder needs explicit confirmation |
| 3 | AI engine | Preselects the only ready engine, currently Codex signed in with ChatGPT. Asks if more than one is ready. If none is, explains what is missing and selects Preview mode. Claude Code is shown as not available yet. A saved engine stays selected | No silent fallback to paid API usage. Codex API-key mode is not offered in the wizard; it remains a CLI flag for advanced users |
| 3a | Codex sign-in | If Codex isn't signed in with ChatGPT: "Sign in now" suspends the UI and runs the official `codex login` in the terminal, then checks again | Uses the official flow only. Never reads, copies or stores credentials |
| 3b | Model | Provider default, a selectable list, or a custom identifier. Codex uses the documented [app-server `model/list`](https://developers.openai.com/codex/app-server/#list-models-modellist) with a short fallback list. Reasoning effort can be saved for models with known support. | No inference during setup. An omitted model is recorded as provider default, not as a known model ID |
| 3c | Claude Code | Can't be chosen while it is switched off. Once enabled: sign in through the official `claude auth login`, then Claude Opus 5.5 at Medium effort. A choice saved for the removed API-key mode stays selected, with an explanation, until the user changes it | Never converted to another sign-in or engine. An API key in the environment is mentioned, never used |
| 4 | Learning profile | General (default) or AI engineering, each with one line of description | Bundled profiles only |
| 5 | Output language | "Same as the source" (default) or a language picked from a short list | Becomes a profile override. It's part of the request, so it gets its own analysis key |
| 6 | Subscriptions | **M3.** Add channels by URL. Discovery and subtitle acquisition use the user's own yt-dlp; the step reports yt-dlp, EJS and a JavaScript runtime, with install hints | No Google setup or key. Subtitles only, no cookies or login ([ADR 0006](adr/0006-source-access.md)) |
| 7 | Collection schedule | **M5.** Default: off. If on, weekly on Monday at 08:00 local time, collection only | Shows the exact launchd file and asks before installing |
| 8 | Review | Every choice in plain words, plus what leaves the machine: "Analyses you start send the transcript to OpenAI through your ChatGPT account." Save or Back | Atomic write. Asks before replacing an existing config, and shows a diff |

## Screens (initial UI)

```
┌ KnowQuarry ─────────────────────────────── Codex · ChatGPT · gpt-6.2-sol ┐
│ Dashboard │ Library │ Queue │ Notes │ Subscriptions │ Settings          │
├──────────────────────────────────────────────────────────────────────────┤
│ Ready to analyse    3     Analysed this week   2     Needs attention  1  │
│                                                                          │
│ Recent notes                                                             │
│  ▸ Improving Agents Is a Data Mining Problem   complete   16 Dec         │
│  ▸ …                                                                     │
│                                                                          │
│ Needs attention                                                          │
│  ⚠ "Talk title"  timeout · press r to retry                              │
├──────────────────────────────────────────────────────────────────────────┤
│ i import · a analyse · o open note · ? help · q quit                     │
└──────────────────────────────────────────────────────────────────────────┘
```

- **Library:** a table of imported sources (title, origin, language, caption type, date, latest note status). Select rows with space or the mouse; source IDs are never typed. **Import** opens a file picker for `.txt/.md/.vtt/.srt/.json` with the same title, language and caption-type fields as `import`.
- **Analyse** (from Library or Queue): a confirmation dialog states the engine, model, profile, the number of transcripts, and where they're sent. It is confirmed per batch. A background worker then shows the stages per source: checking login, running, validating, published or failed, plus the elapsed time.
- **Queue:** shows existing offline weekly jobs by transcript title, with recorded status, attempts, retry timing, readable errors, and access to archived notes. Requeue resets eligible profiles for the selected source without running analysis. Model-backed batch processing is M4.
- **Notes:** the analyses list with coverage, runtime, model and date. **Open note** offers the system default or detected Cursor/VS Code, can remember the choice in KnowQuarry, and can reveal the file or copy its path. No editor is built.
- **Subscriptions (M3):** manage channel preferences and choose **Scan & Collect** for one subscription or all enabled subscriptions. Eligible, authorized subtitles are collected automatically; no per-video selection. Show the channel scope and one authorization before scanning, then elapsed time, aggregate counts, cancellation, and a final summary. Open the Library from that summary to read saved transcripts; analysis remains a separate decision.
- **Navigation:** Dashboard leads with **Open Library** and **YouTube subscriptions**; settings and dependency setup remain in the footer. The Library groups intake under **Add transcripts**, and evidence, offline preview (when not the primary action), and Queue under **More actions**. The clean note and original transcript have separate readers.
- **Settings:** the wizard's steps as an editable form, plus "Run checks again".
- **Failures:** one sentence on what happened, one on what to do (for example: "Your ChatGPT plan's Codex limit is used up. Check account usage before trying again."), and the run record's path for details.

## Smart defaults

| Setting | Default | Why |
|---|---|---|
| Workspace | `~/KnowledgeBase/KnowQuarry`, or the existing workspace if found | The current default. Visible in Finder |
| Config file | `~/.config/knowquarry/config.toml` on macOS and Linux | Kept outside the workspace so the workspace stays pure content. Readable with `tomllib` |
| Runtime | The only ready engine; a choice if more than one is; otherwise preview mode | ADR 0005. No automatic fallback to API-key billing |
| Model | Codex: provider default. It can be changed | Provider defaults can change; choose an explicit version to pin it |
| Profile | General | Neutral. Profiles can be switched per analysis |
| Output language | Same as the source | Current profile behaviour |
| Collection frequency (M5) | Weekly, Monday 08:00 local; **off** until approved | SPEC proposal. The scheduler is opt-in |
| Lookback | 30 days by default on first collection (7/14/30 per subscription); incremental overlap thereafter | Recover missed work using the last safe checkpoint |
| Collection limits | Sequential and cancellable; an operation may have a cap | Remaining eligible work stays pending; no proportional change to authorization |
| Analysis batch (M4) | 5 per user action, adjustable up to 30 | One to two minutes each on a ChatGPT plan; limits plan-quota use per click |
| Timeout | 600 s, maximum 1800 | Current default |
| Retries | Model runs: **0 automatic** (ADR 0005). Quota exhaustion: never retried. Collection stops on restriction, anti-bot response, or rate limit. Mock timeouts: as today | ADR 0006 governs collection; model limits remain separate |

**Collection and analysis are separate.** Scheduled collection is deferred to M5, subject to source-access policy, and never calls a model. Analysis is always started by the user from the UI or CLI. This keeps ChatGPT-login runs user-initiated, as SPEC NFR requires, and removes any risk of an unattended paid fallback.

## Architecture changes

Shared logic stays where it is. The UI never imports `sqlite3`, `subprocess` or adapter modules directly.

```mermaid
flowchart LR
  CLI[cli.py · argparse] --> S
  UI[ui/ · Textual, lazy import] --> S
  S[services.py<br/>plain functions + dataclasses] --> AR[archive.py]
  S --> AN[analysis.py]
  S --> W[weekly.py]
  S --> CF[config.py · new]
  S --> D[checks · from doctor]
  AN --> RT[runtime.py] --> CX[codex.py] & CC[claude_code.py]
```

| Change | What it is | Why it's needed |
|---|---|---|
| `config.py` (new) | Versioned TOML schema; validation; atomic write; `exists`/`load`/`save(replace=False)`; secrets never accepted | Nothing stores choices today |
| `services.py` (new, thin) | `checks()`, `workspace_summary()`, `list_sources()`, `list_notes()`, `import_file(...)`, `analyze(...)`, `queue()`, `retry(...)`. Returns plain dataclasses. Optional `on_progress` callback | One entry point for CLI, TUI and a future web UI. No framework types cross it |
| Typed analysis request | `analysis.analyze` and the adapters' `Options.from_args` take a small `AnalysisRequest` dataclass instead of an argparse namespace; `cli.py` builds it from flags | The UI can't sensibly fake an argparse namespace. All consent and billing checks stay in `Options` |
| Structured checks | `doctor` returns a list of checks (name, status, hint). The CLI JSON keeps the existing keys | The wizard and the CLI show the same facts |
| Codex login state | `codex.login_state()` returns `chatgpt`, `api_key`, `signed_out` or `unavailable`. `check_chatgpt_login` becomes a thin wrapper that raises | Detection without duplicating the parsing |
| Library listing | Read and verify `metadata.json` / `manifest.json` / `validation.json` files | No index or new database. The files remain the source of truth |
| Queue provider (M4) | `finish_job` takes the runtime from the request instead of hard-coding the mock | Batch analysis is separate from the M2 offline Queue view |
| CLI defaults | `--workspace` falls back to the config. **Other flags don't**: `analyze` still defaults to mock and still needs `--allow-remote` | Existing scripts can't start sending transcripts because someone ran the wizard |
| Launch rule | `main()` with no arguments applies the TTY check above | Interactive by default, never in pipelines |

Not needed: a UI-framework abstraction, a plugin system, a new database, an API server.

## Phased plan

| Milestone | Scope | Exit criteria |
|---|---|---|
| **M0 · Source access** | Research and [ADR 0006](adr/0006-source-access.md) | Supported and unsupported methods documented, open questions listed |
| **M1 · Onboarding and configuration** | `config.py`; structured checks; `codex.login_state()`; the launch rule; `knowquarry setup`; wizard steps 1–5 and 8; a minimal dashboard (config summary, checks, recent notes read from disk). CLI `--workspace` falls back to the config | Fresh machine: `knowquarry` → wizard → dashboard. Second launch goes straight to the dashboard. Piped or CI `knowquarry` prints help. An existing config or workspace is never overwritten without confirmation. No model calls. Headless Textual tests and a clean-wheel install test in offline CI |
| **M2 · Library, notes, analysis** | Library and import picker; analyse one source with explicit per-transcript consent and progress; open notes; inspect and requeue offline weekly jobs | The run-002 flow possible without typing an ID or flag. Offline tests cover consent, queue refresh, note access, and requeue |
| **M3 · Subscriptions and collection** | M3.1 single-video acquisition; M3.2 incremental subscription Scan & Collect in existing SQLite state; M3.3 Subscriptions screen, then action cleanup | No per-video confirmation. Pending work survives limits and interruption. [Offline acceptance tests](IMPLEMENTATION_PLAN.md#offline-acceptance-tests-for-m32m33) |
| **M4 · Batch analysis and digests** | User-initiated batch analysis from the queue (`finish_job` takes the runtime); weekly digests in the UI | Consent per batch. No automatic model retries |
| **M5 · Collection-only scheduler** | Opt-in launchd install and remove; missed-run recovery | Shows the plist and asks before installing. Never runs a model. macOS CI made required |
| Later | A local web UI over `services.py`, if wanted | Not designed now beyond keeping the services free of Textual types |

## Risks

- Codex app-server may be unavailable on older installations. Fall back to the provider default and a small documented list; preserve existing custom selections.
- Textual's major version moves quickly (8.x today). Pin it and test the minimum supported version in CI.
- Terminal differences (colours, mouse, small windows) need a smoke test on macOS Terminal and iTerm2.
- The UI adds a second way to start remote runs. Its consent dialog must be tested as strictly as `--allow-remote`.
- yt-dlp breaks when YouTube changes and can be rate-limited or blocked. The UI reports the tool's age and the exact failure, and never works around a block.
- Using yt-dlp leaves platform-terms questions unresolved ([ADR 0006](adr/0006-source-access.md)). The UI states that acquisition is for content the user has permission to use.
