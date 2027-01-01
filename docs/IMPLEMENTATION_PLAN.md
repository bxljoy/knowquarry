# Implementation plan — gated vertical slices

Audience: human maintainer working with Claude Code or Codex. Read SPEC, DESIGN_PRINCIPLES, ARCHITECTURE, EVAL_STRATEGY and COMPETITIVE_RESEARCH first. These are proposed specifications, not implemented capabilities. Work one phase at a time; don't generate the entire target tree up front.

## Working agreement
At each phase: inspect repository and existing decisions; propose minimal changes; implement; run relevant tests; show evidence and unresolved issues; update ADRs and status; stop at gate for human review. No external download, paid run, credential access, schedule install, Git push or publishing without appropriate user authorization. No broad permission bypass. Do not fabricate test output, benchmarks, source content or provider features. Use small commits when requested, not automatically push. Record upstream versions and commands. Explain key design choices to maintainer, who wants to learn the engineering rather than handwrite all code.

## Phase 0 — validate upstream and scope · approved

- [x] Inventory pinned upstreams, licenses, tested CLI flags, skill paths and macOS prerequisites. [Upstream evidence](../research/upstreams.md)
- [x] Compare providers on synthetic fixtures and approved publisher inputs. Document access boundaries and competing workflows. [Comparison](../research/README.md)
- [x] Choose the local fallback and record the acquisition and licensing decision. [ADR 0001](adr/0001-phase-0.md)

Open for later work: permitted direct YouTube acquisition. Local import met the Phase 0 fallback gate.

## Phase 1 — one source, one note · local slice approved

- [x] Bootstrap package, typed settings, `doctor`, `import`, `analyze`, pytest, Ruff and offline CI.
- [x] Archive local originals, segments, metadata, normalized Markdown and hashes.
- [x] Provide a portable learning skill, structured note contract and general and AI profiles.
- [x] Exercise mock and locally authored notes with deterministic rendering, citation validation, timeouts, partial coverage and regression fixtures. [Phase 1 evidence](PHASE_1.md)
- [x] Implement the V1 Claude Code adapter and test its subprocess and validation boundaries with a fake executable. [Adapter review](CLAUDE_CODE_ADAPTER.md)
- [x] Decide runtime authentication: Codex with ChatGPT login preferred, Claude Code API-key only (removed after v0.3.0). [ADR 0005](adr/0005-runtime-authentication.md)
- [x] Implement the V1 Codex adapter with ChatGPT and explicit API-key modes, tested offline with a fake executable. [Adapter review](CODEX_ADAPTER.md)
- [ ] **V1 gate:** validate one real source end to end with a Codex ChatGPT-login run, after explicit approval, and compare it with the Phase 2 study guide.
- [ ] **Deferred:** add online `ingest` only if a permitted acquisition path becomes available.

## Phase 2 — learning quality before automation · offline pilot approved

- [x] Provide versioned learning profiles and a reference checklist for the two approved development sources.
- [x] Compare plain summary A with single-pass skill B and document measured coverage, length and limits. [Pilot](../evals/phase2/report.md)
- [x] Select the single-pass skill for study guides and retain A as the baseline. [ADR 0003](adr/0003-evaluation.md)
- [x] Learning Quality Iteration 001: preserve the first live Codex run as a baseline, add attribution kinds, caption metadata, causal and worked-explanation instructions, and a common rubric. [Iteration 001](../evals/v1-codex/README.md)
- [ ] **Iteration 001 gate:** run the second live evaluation after explicit approval and score both runs with the common rubric.
- [ ] **Deferred:** implement versioned chunk manifests and test long-input coverage before promising full-source processing beyond the current input limit.
- [ ] **V1 gate:** freeze held-out annotations and run independent human review and learning checks.
- [ ] **Conditional:** evaluate evidence-first C only if a measured single-pass failure justifies another model stage.

## Phase 3 — durable weekly workflow · local slice approved, later retired

The local queue and its commands were removed on 2026-12-20 ([ADR 0004](adr/0004-weekly-workflow.md)). The list below is history; the open items are not planned in this form.

- [x] Add a versioned SQLite queue, stable source IDs, catalog rediscovery, unresolved dates, locking and bounded retry.
- [x] Implement `run`, `status`, `retry` and `digest` with repeat-run, late-arrival and interruption recovery tests. Current job identity is source plus profile. [Phase 3 evidence](PHASE_3.md)
- [x] Render a deterministic ISO-week index with note links, outcome counts and empty-week handling.
- [ ] **V1:** run weekly `run` with model runtimes: tasks per run, no automatic model retries, stop on quota exhaustion.
- [ ] **V1:** run a permitted live pilot and record usage, and cost only where the provider bills per call.
- [ ] **Deferred:** implement opt-in macOS scheduler, removal and missed-run recovery. Require macOS CI when scheduler work starts.
- [ ] **Moved to Usability M3:** remote subscriptions, discovery overlap and pagination.
- [ ] **Deferred:** add queue-driven versioned reanalysis and a richer digest when reviewed notes justify them.

## Phase 4 — open-source release and portfolio · 0.1.0 preview prep

- [x] Package the CLI and skill, verify clean install and uninstall, and document quick start, compatibility and source handling.
- [x] Add the MIT license and confirm notices and private-data exclusions. PyPI resolution was checked separately. Name assignment awaits the first upload.
- [x] Document the architecture, ADRs, synthetic demo and evaluation replay, including negative results. Run lint, unit/integration tests and Linux and macOS CI. [Release review](RELEASE_REVIEW.md)
- [x] Prepare the release workflow and separate trusted-publishing approval for the approved preview scope. [Publishing procedure](PUBLISHING.md)
- [x] **Release gate:** merge release prep, configure the pending PyPI publisher, then separately authorize the tag and publisher approval. Published as v0.1.0.
- [ ] **V1 gate:** satisfy full [release acceptance](SPEC.md#release-acceptance), including runtime and human quality checks. Document scheduler installation when that feature ships.

## Usability — interactive experience · approved 2026-12-16

See the [interactive experience](UX_PROPOSAL.md). Collection may be scheduled; model execution is always user-initiated.

- [x] **M0:** source access research and [ADR 0006](adr/0006-source-access.md): discovery separate from acquisition.
- [x] **M1:** setup wizard, `config.toml`, environment detection and a minimal dashboard. Offline UI tests and clean-wheel install tests.
- [x] **M2:** source library, file picker, analysis consent, progress and note access.
- [x] **M3:** [subscription collection](#m3--subscription-collection-planned), including incremental discovery and automatic, authorized subtitle acquisition. Merged in PR #29 at `275126d`.
- [ ] **M4:** user-initiated batch analysis and weekly digests in the UI.
- [ ] **M5:** optional collection-only scheduler.

## M3 · Subscription collection (planned)

**User flow:** Subscribe → **Scan & Collect** → open collected transcripts in the Library. Discovery, filtering and acquisition remain separate in the code but are not separate required user actions. No per-video selection or confirmation. An optional discovery-only action is secondary.

- **M3.1:** Reuse the single-video subtitle acquisition and immutable archive. The approved live smoke passed with an original-language automatic subtitle track; this does not establish permissions or language availability for other videos.
- **M3.2:** Add subscription preferences, incremental discovery, and the collection operation to the existing SQLite state and yt-dlp integration. Reuse acquisition, normalizing and archive validation rather than building a batch ingestion pipeline. Store progress durably by video, and run sequentially using existing request pacing. Apply a bounded operation limit if needed; preserve eligible work beyond it for the next run. Do not fetch media or start analysis.
- **M3.3:** Make **Scan & Collect** primary for one subscription and for all enabled subscriptions. Show aggregate counts and one collection-level confirmation when appropriate, not a row-by-row approval flow. Keep the TUI responsive and cancellable. Surface counts for discovered, excluded, already acquired, eligible, completed, unavailable subtitles, failures, and work remaining, as well as any items held for unknown metadata or permission. Consolidate Library and Dashboard actions after this flow exists.

Each subscription has a channel URL, enabled state, an initial **7/14/30-day** window (**30** by default), subtitle language (**English** for new subscriptions; **Original** remains explicit and existing choices are preserved), optional minimum and maximum duration, and switches to exclude **Shorts** and **active/upcoming livestreams** (both on by default). Completed livestream recordings are eligible unless another filter excludes them. Do not infer Shorts status from duration alone. If a date or metadata required by an enabled filter is missing or unreliable, show the uncertainty and retain the item for review; do not silently exclude it or assume it passes. Use [ADR 0006](adr/0006-source-access.md) for collection authorization and stop conditions. A subtitle-language preference does not authorize choosing a machine-translated track.

### Offline acceptance tests for M3.2–M3.3

| Scenario | Expected result |
|---|---|
| New subscription and a scan of all enabled channels | Default 30-day window, English subtitle preference for new subscriptions, Shorts and active/upcoming exclusions. A user can select 7 or 14 days, set duration bounds, and collect one channel or all enabled ones. Disabled channels aren't scanned by the all-enabled action. |
| Mixed metadata and filters | Eligible videos and completed live recordings are collected; Shorts, active/upcoming streams and known out-of-range durations are excluded by enabled filters. Unknown dates, unknown Shorts status, or missing duration with an enabled bound stay visible as uncertain, not dropped. |
| Large first scan with 100+ candidates | One aggregate collection plan and at most one confirmation; no per-video selection. The approved scope collects eligible subtitles sequentially. A declined operation fetches no subtitles. Uncovered items are not acquired just because a subscription exists. |
| Repeat scan, overlaps, or duplicate subscriptions | Deduplicate by video and requested subtitle language across the operation and workspace. Reconcile already-archived video provenance before fetching, including an archive published just before interruption. The Library still keys transcript artifacts by original bytes. |
| Missed scan, capped scan, or discovery failure | Use the checkpoint plus overlap for catch-up; persist discovered candidates before advancing it. A failed, cancelled or incomplete scan cannot advance past unseen work. An acquisition cap does not drop the durable backlog. |
| Language conflict or translations | Prefer native manual then native automatic captions in the requested language. Decline translated or conflicting tracks; no unrelated fallback. Reacquisition can archive a different language while keeping the first transcript. |
| Library deletion | One analysis bundle can be moved to Trash without its transcript. Batch transcript deletion removes only selected unshared bundles and reconciles collection and Queue state; the originals can be reacquired. |
| Unavailable subtitles, cancellation, or partial failure | Distinguish unavailable subtitles from failures and pending work. Completed archives survive and appear in the Library. The remaining eligible items are available on the next operation. |
| Access restriction, anti-bot response or rate limit | Stop the whole operation with an actionable summary. No retries or access workarounds, and no requests for later queued videos or subscriptions. |
| End-to-end collection and study | Fake yt-dlp produces original subtitle bytes with checksums, timestamps and provenance; the new transcript is readable in the Library. Collection never calls a model or creates model-backed work. Choosing to analyze later still requires explicit consent. |

## v0.2.0 · Manual acceptance and feature freeze

The maintainer reported these nine manual passes on [PR #29](https://github.com/bxljoy/knowquarry/pull/29). They are not pending repeat tests unless a regression affects them:

- [x] Transcript Reading view usability.
- [x] Timed segments, search, and scrolling.
- [x] English subtitle acquisition with **Scan & Collect**.
- [x] Automatic continuation past the 30-candidate batch boundary.
- [x] Cancellation, resumption, deduplication, and state persistence.
- [x] Batch deletion of unwanted Arabic transcripts.
- [x] Subscription and Library persistence after restarting.
- [x] Codex analysis of a newly acquired English transcript at Medium reasoning effort.
- [x] Final learning-note quality and reading experience.

The maintainer also passed the final targeted Library checks for language visibility, filtering, batch selection, deletion confirmation and safe deletion. PR #29 passed all applicable automated regression and packaging checks, merged with approval at `275126d`, and passed post-merge `main` CI. M3 is complete.

Released on 2026-12-18 through the existing [release process](PUBLISHING.md).

**Known limits in v0.2.0.** Initial YouTube discovery may need broad enumeration and per-video publication-date checks because yt-dlp does not guarantee reliable dates or ordering. Report incomplete coverage and keep the last complete checkpoint unchanged. Automatic captions can contain transcription errors. Trash restoration is manual at the filesystem level: restoring a bundle does not recreate the old Queue or acquisition records. There is no in-app restoration, permanent deletion, or automatic purge.

**Frozen scope for v0.2.0.** Stabilize existing functionality; allow only release-blocking correctness, data-loss, security, or core usability fixes. Batch AI analysis (M4), scheduled collection (M5), more Library filters or sorting options, advanced knowledge management, additional providers, complete Trash management, and further discovery optimization were deferred. Bounded discovery followed in v0.2.1; the rest remains deferred.

## v0.2.1 · Bounded discovery patch

Ordinary v0.2.0 scans could drain a channel's whole saved backlog. Scans are now bounded and recent-first; older candidates are checked only on request.

| Operation | Listing per channel | Video checks | Soft time limit |
|---|---|---|---|
| Scan & Collect, first scan | Up to 100 entries | 80 per channel, 120 total | 25 min |
| Scan & Collect, routine | Up to 100 entries | 12 per channel, 24 total | 5 min |
| Continue recent | None | 80 per channel, 120 total | 25 min |
| Verify more history | None | 60 total | 15 min |
| Catch-up (CLI only) | Up to 2,000 entries | None | 15 min |

An operation that includes any channel's first scan uses the larger total and time limit. Only a complete, warning-free catch-up listing advances the coverage checkpoint.

- [x] Bounded discovery, continuation and history verification (PR #32).
- [x] Late-subtitle recheck (PR #33), excluded Shorts outside the recent listing (PR #34), and version flags (PR #31).
- [x] Offline regression, packaging and CI checks, and an authorized live CLI check in a scratch workspace.
- [x] Maintainer's hands-on TUI check: two-channel scan, transcript reading, and starting history verification. The outdated total in the Library language selector is fixed in v0.2.2.
- [x] Approve and merge the release-preparation PR, then separately approve the tag, GitHub Release and PyPI deployment. Published on 2026-12-19.

## v0.2.2 · Workspace and Library fixes

- [x] `--workspace` honored by the terminal app, and the Library language selector's total refreshed (PR #37).
- [x] Approve and merge the release-preparation PR, then separately approve the tag, GitHub Release and PyPI deployment. Published on 2026-12-20.

## v0.3.0 · Search and batch analysis

Scope is frozen: Global Knowledge Search and Batch AI Analysis. Command-line batches, scheduled or parallel analysis, automatic retries and AI-backed queries are not included.

- [x] Global Knowledge Search (PR #39, PR #40), with the maintainer's hands-on check.
- [x] Batch AI Analysis ([ADR 0008](adr/0008-batch-analysis.md)): core (PR #43) and terminal screens (PR #44), with the maintainer's hands-on check.
- [x] Prepare the version, changelog, release notes and documentation; complete the offline, packaging, clean-install and upgrade checks.
- [x] Approve and merge the release-preparation PR, then separately approve the tag, GitHub Release and PyPI deployment. Published on 2026-12-20.

### Batch AI Analysis

The maintainer's hands-on check passed on 2026-12-20. It covered these steps:

- Choose transcripts in **Library → More actions → Analyze several transcripts**, and check that the review matches the choice and settings.
- Confirm, then leave the batch screen. Browse the Library, read a note, and search while it runs.
- Find and open the first finished note before the batch ends.
- Choose **Stop after this transcript**, quit, and open KnowQuarry again. The batch is paused and nothing is sent.
- Continue it. The review lists only what is left, and the finished note is not analyzed again.
- Choose the same transcripts again. The review shows that they already have matching notes and offers nothing to send.

Limits:

- A batch holds up to 20 transcripts and runs one at a time, only from the terminal app and only while it is open.
- Any provider failure or timeout stops the batch, even if it affects one transcript, because a stalled provider looks the same as a slow transcript.
- In v0.3.0, Claude Code usage limits appear as a general provider failure.
- Usage for a call that was stopped or interrupted may already have been counted.
- If KnowQuarry is killed, a provider call that has already started may finish on its own. Its result is not saved.
- A continued batch keeps the settings it started with. Failed or stopped transcripts are sent again as a group, and only if chosen in the review.
- Settings, deletion and other analyses wait while a batch runs.

### Global Knowledge Search

Measured with the merged code on the maintainer's Mac, including checksum verification:

| Library | Searching | Prepare index | Added memory | Slowest search tested |
|---|---|---|---|---|
| Real, 90 transcripts | Transcripts | 0.24 s | 16 MB | 10 ms |
| Real, 8 notes | Notes | 0.01 s | 2 MB | 1 ms |
| Synthetic, 900 transcripts | Transcripts | 3.1 s | 122 MB | 79 ms |
| Synthetic, 300 notes | Notes | 0.35 s | 32 MB | 34 ms |

The app prepares each index once per session, then rereads only sources that changed. The command prepares it on every run. Reconsider a stored index if the first transcript search on a real library takes more than 3 seconds or uses more than 150 MB, roughly 1,000 transcripts.

Limits:

- Matching is by word and English word stem. Different words with the same meaning do not match.
- A quoted phrase split across two paragraphs is not found as a phrase.
- Punctuation inside a word is ignored, so "C++" also matches "C".
- Notes and transcripts are searched separately. Only the newest analysis of each source is searched, and offline previews are not.
- Section headings are shown but not searched.
- Opening a note result goes to the matching section, not the exact sentence.
- There is no language filter.
- Search needs SQLite with FTS5; without it, the rest of the app still works.

## v0.4.0 · Codex and Claude Code parity

A direct API runtime is not included.

- [x] Safer Claude Code adapter and declared cache identities (PR #47).
- [x] Shared engine settings, readiness and defaults (PR #48).
- [x] Documentation, and offline checks of existing settings, notes and batches against v0.3.0.
- [x] Account details removed from kept error text (PR #50).
- [x] Claude Code API-key mode removed, with existing notes, caches and batch files unchanged. Its live check is dropped.
- [x] Claude Code with the user's Claude plan (PR #52), checked offline.
- [x] Maintainer's hands-on check and real analyses, with the [live check](CLAUDE_CODE_ADAPTER.md#check-it-with-your-own-plan).
- [x] Engine, model and effort for one analysis or batch, and batches that only fill in missing notes ([ADR 0008](adr/0008-batch-analysis.md)).
- [x] Offline preview, weekly queue and their commands removed ([ADR 0004](adr/0004-weekly-workflow.md)).
- [x] Maintainer's hands-on check of the review screens and of using the app without an engine (XIA-89, XIA-92, XIA-93).
- [x] Prepare the version, changelog, [release notes](RELEASE_NOTES_0.4.0.md) and documentation; complete the offline, packaging, clean-install and upgrade checks.
- [x] Approve and merge the release-preparation PR, then separately approve the tag, GitHub Release and PyPI deployment. Published on 2026-12-20. The maintainer weighed the open question about Anthropic's terms in [ADR 0005](adr/0005-runtime-authentication.md).

## v0.5.0 · Ask, evidence, filters and tags

- [x] Library filters, sorting and accurate counts (PR #57, #63).
- [x] Find evidence for a question without AI (PR #58).
- [x] Ask: one reviewed request, checked citations and saved answers (PR #59 to #61, #101).
- [x] Personal tags ([ADR 0010](adr/0010-personal-tags.md), PR #62).
- [x] Folders without access, control characters, one-line transcripts and reasons for rejected answers (PR #66, #70, #81 to #83, #102).
- [x] Antigravity adapter merged but turned off ([ADR 0009](adr/0009-antigravity-cli-runtime.md)); no Stage 3 for now.
- [x] Maintainer's hands-on check, with real Ask requests, an analysis and a batch.
- [x] Prepare the version, changelog, [release notes](RELEASE_NOTES_0.5.0.md) and documentation; complete the offline, packaging, clean-install and upgrade checks.
- [x] Approve and merge the release-preparation PR, run the macOS checks on `main`, then separately approve the tag, GitHub Release and PyPI deployment. Published on 2027-01-01.

## Suggested first coding session
Ask the agent to read the six docs, create `docs/adr/` and `research/`, inspect local installed tools, and execute Phase 0 only using approved sources. Do not scaffold future modules until selection and first vertical slice are reviewed. If internet or permissions unavailable, use synthetic fixtures, write the precise blocker and commands for user to run.

## Definition of done for any task
Acceptance test mapped to requirement; code reviewed for unnecessary abstraction; relevant tests executed (actual commands and output summarized); errors and uncertainty visible; docs updated; secrets and copyright constraints checked; maintainer can explain why design was chosen. Keep `STATUS.md` with completed work, evidence, decisions, remaining blockers and next gate.
