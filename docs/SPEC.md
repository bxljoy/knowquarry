# KnowQuarry — Product specification

Status: proposed V1, 2026-12-15. Tagline: From information to understanding.

## Purpose and users
An open-source local-first agent-powered knowledge pipeline for continuous learning. Primary user is an experienced software engineer following AI talks; the product must equally support history, economics, design or other domains through profiles. Personal learning and portfolio evidence are the goals; commercialization is explicitly excluded.

## User journeys
- Install with `uv tool install knowquarry`, run `knowquarry`, complete a short setup wizard, and land on a dashboard. No adapters, login modes, source IDs, configuration files or flags need to be understood to start. See the [interactive experience](UX_PROPOSAL.md).
- Import a local transcript or collect authorized YouTube subtitles. Preserve the original material and normalized transcript; choose later which items to analyze.
- Subscribe to channels and use **Scan & Collect** for one subscription or all enabled subscriptions. Eligible, authorized subtitles are collected without per-video selection. Review outcomes and resume remaining collection. Scheduling is a separate, later capability.
- Read a weekly index to prioritize learning; open individual notes; locate original source segments; reanalyze with a different profile or model without altering raw input.
- Install an analysis skill independently and use it with an existing local transcript, without subscriptions or scheduler.

## Functional requirements
| ID | Requirement / acceptance |
|---|---|
| FR-01 | `knowquarry` without arguments opens a setup wizard on first launch and a dashboard after that, in interactive terminals only. Non-interactive use never starts a UI, and all subcommands stay backward compatible. Validated configuration lives in `~/.config/knowquarry/config.toml`, separate from the workspace, managed by the UI and never overwritten without confirmation. It never contains credentials, and saved preferences never authorize sending data or paid execution. The wizard reports missing dependencies but never installs them. |
| FR-02 | Accept local TXT/MD/VTT/SRT/JSON and subtitles acquired for a YouTube video through the user's own yt-dlp. YouTube content is acquired only through methods supported in [ADR 0006](adr/0006-source-access.md), and only where the user has the necessary permissions. Missing timecodes must remain null. Never fabricate them. |
| FR-03 | Manage subscriptions and incrementally **Scan & Collect** authorized subtitles for one subscription or all enabled subscriptions. Use stable IDs, verified dates, overlap and missed-scan recovery. Keep discovery and acquisition distinct internally, preserve pending items and report unresolved metadata, and never invoke analysis during collection. See [M3 acceptance tests](IMPLEMENTATION_PLAN.md#offline-acceptance-tests-for-m32m33). |
| FR-04 | Record caption type and language for every transcript. Missing transcripts and acquisition restrictions are explicit statuses. |
| FR-05 | Preserve original bytes, metadata, hash and normalized segments/Markdown. Deduplicate rolling captions conservatively without changing semantic content. |
| FR-06 | Generate full-source notes using profile and portable skill; no silent truncation. Label partial coverage and missing visuals. |
| FR-07 | Support Codex and Claude Code through noninteractive adapters using only their official CLIs; one isolated task per source. Codex uses the user's own ChatGPT login by default, or an explicit API key; Claude Code uses only the user's own Claude Pro or Max plan, never an API key. Never read or manage OAuth credentials, never fall back silently to paid API usage. Missing runtime, login or authorization produces an actionable error. See ADR 0005. |
| FR-08 | Persist state, retry transient errors, resume interruptions, prevent overlapping runs, publish files atomically. |
| FR-09 | Generate weekly digest with counts, topic synthesis, reading priorities, links and failures; no unsupported trend claims. |
| FR-10 | Reanalyze cached source with selected profile/runtime and preserve version provenance. |
| FR-11 | Validate schemas, source references and completeness; retain quality reports and distinguish unreviewed from evaluated results. |
| FR-12 | Provide documented standalone skill installation, examples, CI and reproducible evaluation commands. |

## Proposed CLI (partly implemented)

Implemented: `setup`, `ui`, `doctor`, `import`, `acquire`, `subscribe`, `subscriptions`, `unsubscribe`, `collect`, `analyze` and `search`. The local queue commands `discover`, `status`, `retry`, `run` and `digest` were retired ([ADR 0004](adr/0004-weekly-workflow.md)), so those in the list below are proposals again. The remainder follows the [UX roadmap](UX_PROPOSAL.md#phased-plan).
```
knowquarry init
knowquarry doctor
knowquarry subscribe URL
knowquarry subscriptions list
knowquarry unsubscribe ID
knowquarry import PATH --title TITLE
knowquarry ingest URL
knowquarry analyze SOURCE_ID --profile ai-engineering --provider codex
knowquarry run --days 7
knowquarry status
knowquarry retry [SOURCE_ID]
knowquarry digest --week 2026-W51
knowquarry schedule install
knowquarry schedule remove
knowquarry eval run --dataset PATH
```
Default commands should be safe to repeat. `run --days` explicitly backfills a window; scheduled run uses the persisted discovery watermark with overlap. Require explicit `--force` or equivalent to create a fresh analysis of identical inputs. `doctor` checks installed versions, filesystem and agent availability without exposing tokens or calling a model.

## Example configuration

The actual file is TOML at `~/.config/knowquarry/config.toml`, written by the setup wizard. The fields below are the proposed long-term shape; M1 implements the workspace, runtime, model, profile and output language.
```yaml
version: 1
channels:
  - url: https://www.youtube.com/@aiDotEngineer/videos
    enabled: true
    initial_lookback_days: 30  # 7, 14, or 30
    subtitle_language: original
    min_duration_seconds: null
    max_duration_seconds: null
    exclude_shorts: true
    exclude_active_and_upcoming_livestreams: true
discovery:
  overlap_days: 2
schedule:
  enabled: false
  weekday: monday
  local_time: '08:00'
  timezone: Europe/Stockholm
runtime:
  provider: codex
  auth: chatgpt               # codex: chatgpt (default) or api-key; claude-plan: no auth option
  max_parallel: 1
  timeout_seconds: 600        # at most 1800
  max_tasks_per_run: 30
  automatic_retries: 0        # model runs are not retried unless configured
output:
  directory: ~/KnowledgeBase/KnowQuarry
  language: zh-CN
  weekly_digest: true
```
The M3 subscription defaults are approved; the remaining settings illustrate the proposed long-term configuration, not approved limits. Keep scheduler opt-in. Pending items beyond limits remain queued. If provider usage is unavailable, do not claim a hard token or currency cap; enforce local call/time limits. Subscription runs take no USD budget and never report an API price estimate as their cost. Treat a usage or rate limit as a distinct, non-retried failure.

## Learning profile
Versioned YAML: name, domain, expertise, background, interests, output_language, analysis_focus, preserve_original_terminology, explain_prerequisites, examples, knowledge_checks. Supply general and AI-engineering examples and one nontechnical sample. The general profile defaults to intermediate readers, source language, and no specific project. Optional user context is explicit, never automatically harvested from other repositories.

## Learning document contract
1. Source metadata and coverage/caption limitations.
2. Executive overview and learning objectives.
3. Chronological detailed walkthrough with source references.
4. Core concepts: what, how, why, examples, limitations.
5. Mechanisms, architecture or arguments where relevant; diagrams/pseudocode only when justified, labeled as source-derived or illustrative.
6. Decisions, alternatives, assumptions and trade-offs (adapt to domain).
7. General practical applications, not personal project references.
8. Critical analysis: speaker claims vs independent explanation vs inference; evidence quality and open questions.
9. Prerequisites and terminology.
10. Knowledge checks and final takeaways; recommended source sections.

Distinguish source claims, explanations, background knowledge from outside the source, inferences and unverified assumptions. When captions are automated, acknowledge possible transcription errors in names and specialised terms. Correct clear ASR errors only in an explicitly derived note or correction log; retain original wording and segment ID for uncertain changes. Missing slide/code details are unknown, not invented. External fact-checking is opt-in and out of default V1; label claims as unverified when appropriate.

## Weekly digest
Not implemented. The local index of the retired queue was removed; a digest of real notes is future work.

Local calendar week (ISO week, configured timezone) with published-date membership, generated-at time and coverage. List discovered, completed, partial, missing captions, deferred and failed items. Each recommendation links to note/source and explains why. Distinguish patterns among processed sources from broader real-world trends. Regeneration after late completion updates same week with revision metadata. Empty weeks are valid.

## Nonfunctional requirements
- No raw file overwrite; checksum verification; stable paths; private workspace excluded from Git.
- Bounded timeouts, retry/backoff, run locking and safe subprocess invocation; errors redact credentials.
- macOS first; portable core tested on Linux; Windows scheduler not promised.
- Local-only ingestion where permitted; external model calls require configured provider consent.
- Subscription login is for user-initiated runs. Unattended scheduled runs use an API-key mode unless the provider's terms allow otherwise.
- No account/billing, hosted service, web UI, vector DB, RAG, graph, MCP, podcast/RSS/PDF, audio transcription or slide capture in V1.

## Release acceptance
A clean macOS install processes a permitted sample and local fixture, produces grounded notes in two domains, supports Codex with ChatGPT login after explicit configuration, repeats a weekly run without duplicate work, recovers from interrupted analysis, and produces a digest with truthful coverage. Offline CI covers deterministic paths and mock runtime; actual provider runs documented separately. Meet evaluation release gates in EVAL_STRATEGY. No unlicensed source corpus in public repo.
