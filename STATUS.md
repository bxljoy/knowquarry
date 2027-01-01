# v0.5.0 · released

**v0.5.0 was published on 2027-01-01** on [GitHub Releases](https://github.com/bxljoy/knowquarry/releases/tag/v0.5.0) and [PyPI](https://pypi.org/project/knowquarry/0.5.0/). It contains:

- **Ask and Find evidence** ([PR #58](https://github.com/bxljoy/knowquarry/pull/58) to [PR #61](https://github.com/bxljoy/knowquarry/pull/61), [PR #101](https://github.com/bxljoy/knowquarry/pull/101)): evidence for a question without AI, and cited, saved answers after one review.
- **Library filters, sorting and tags** ([PR #57](https://github.com/bxljoy/knowquarry/pull/57), [PR #62](https://github.com/bxljoy/knowquarry/pull/62), [PR #63](https://github.com/bxljoy/knowquarry/pull/63)). See [ADR 0010](docs/adr/0010-personal-tags.md).
- **Fixes** for folders without access ([PR #66](https://github.com/bxljoy/knowquarry/pull/66), [PR #70](https://github.com/bxljoy/knowquarry/pull/70)), control characters in notes and transcripts ([PR #81](https://github.com/bxljoy/knowquarry/pull/81), [PR #82](https://github.com/bxljoy/knowquarry/pull/82)), one-line transcripts ([PR #83](https://github.com/bxljoy/knowquarry/pull/83)) and the reason for a rejected answer ([PR #102](https://github.com/bxljoy/knowquarry/pull/102)).
- **The Antigravity adapter, turned off** and listed in the app only if it is the saved engine or the maintainer's switch is set ([PR #103](https://github.com/bxljoy/knowquarry/pull/103), [PR #104](https://github.com/bxljoy/knowquarry/pull/104)). Details are below.

The maintainer's hands-on checks passed on 2027-01-01 on a copy of the library, with real Ask requests, a single analysis and a stopped and continued batch. An offline upgrade check against the published 0.4.0 changed no workspace file, reused the existing note, and continued paused batches; going back to 0.4.0 works too. No migration runs. Linux and macOS checks, the release workflow and a fresh install from PyPI passed. The maintainer approved publishing with the question about Anthropic's terms still open ([ADR 0005](docs/adr/0005-runtime-authentication.md)). See the [release notes](docs/RELEASE_NOTES_0.5.0.md).

# Antigravity CLI runtime integration · off, no Stage 3 for now

**PR #64 merged at `1c41a07` with Antigravity disabled; offline live-dispatch blockers hardened in XIA-120 (XIA-107 / XIA-112 / XIA-120).** Combines the offline Antigravity workstreams onto `main` without enabling live dispatch, changing existing Codex or Claude Code behavior, or bumping the package version:

- **Architecture and frozen contract (XIA-110):** [ADR 0009](docs/adr/0009-antigravity-cli-runtime.md) (Antigravity CLI runtime; [ADR 0010](docs/adr/0010-personal-tags.md) covers Personal Tags from XIA-103 / PR #62) and [feasibility contract](research/antigravity-cli-feasibility.md).
- **Offline acceptance plan, synthetic fixtures, and staged live protocol (XIA-108 / XIA-118):** [evals/antigravity/](evals/antigravity/README.md) and `tests/test_antigravity_acceptance.py` (43 scenarios: 38 offline scenarios verified against `FakeCodex`, `FakeClaude`, and `FakeAgy` plus independent static documented `stream-json` fixtures in `tests/fixtures/antigravity/documented_stream_events.json`; the 5 real-CLI-only gates `IS-01`–`IS-05` can't run offline). Stage 0A reached `COLLECTED` on `agy 1.6.3` (`stage0a-002`) and again on `agy 1.6.4` (`stage0a-003`, 2026-12-26); PR #67 (Stage 0B safety harness and `evals/antigravity/live-protocol.md`) is merged on `main` at `52cf878`, and Stage 0B passed on `agy 1.6.4` on 2026-12-29 (`stage0b-004`, 3 calls). That doesn't prove all five gates: blocking a tool call of a real model (`IS-01`) and the `useG1Credits: false` override (`IS-04`) stay unproven, and `agy` still saves conversations (`IS-05`, accepted), which KnowQuarry now deletes after each run. Stage 1 passed on 2026-12-30 (`stage1-001`, 4 calls with synthetic text). Stage 2 ran on 2026-12-31; its result is below.
- **Runtime adapter and offline dispatch blockers (XIA-109 / XIA-120):** `src/knowquarry/antigravity.py` (`antigravity/1`), aligned to the documented nested `stream-json` contract (the answer is plain JSON in `result.response`, checked against the schema sent in the prompt, because `--json-schema` returns nothing without tools) with strict first-position `init`, contradictory permission/customization/stream rejection (including `permission_mode: "always-proceed"`, listed MCP/hooks/plugins, `tool_calls`, duplicate JSON keys, mismatched `conversation_id`, and events after `result`), fatal batch termination on any safety or missing-isolation-evidence failure (`FATAL_BATCH_ERRORS`: `tool_use_detected`, `invalid_response`, `output_limit`, plus `provider_error`), exact verified CLI version allowlist (`VERIFIED_VERSIONS = ("1.6.4",)` — it passed Stage 0B on 2026-12-29 with `stage0b-004`, after `stage0b-002` and `stage0b-003` had ended in `FAIL`; never a wildcard `1.6.x` range) with `AGY_CLI_DISABLE_AUTO_UPDATE="true"` in the minimal environment (no test proves that it stops updates) and pre/post-run executable and version checks, strict known-field allowlist + full-envelope personal-use billing checks accepting the `stage0a-002` / `stage0a-003` Gemini quota-bucket shape while failing closed on unfamiliar keys, disqualifying signals, and expired/inactive/past-expiry/overflow plan indicators (ADR 0009 2026-12-25 amendment; CLI does not prove personal vs. Workspace Team), `<` payload escaping, conservative unreaped-only process-group and live-descendant cleanup on cancel/timeout without macOS `PermissionError` masking or post-reap PGID signaling (leaving Codex, Claude Code, and YouTube normal-exit behavior unchanged and documenting POSIX limits), reconciled six-argument `run_task`, and canonical `FakeAgy` (`tests/fake_antigravity.py`).
- **Engine UX and settings (XIA-111 / XIA-120):** Setup, Settings, Dashboard, `doctor`, single Analyze, Batch Review, and Ask support dynamic first-party Gemini discovery, explicit effort pinning, and mandatory disclosures for local CLI conversation persistence (not ephemeral), AI credit overages, provider-internal retries/self-updates, and the CLI's inability to confirm personal Google AI plan vs. Workspace Team billing, with temporary stubs and `probe_models` signature inspection removed and `model_efforts` blocked while `UNAVAILABLE`.
- **Adapter documentation (XIA-112 / XIA-120):** [docs/ANTIGRAVITY_ADAPTER.md](docs/ANTIGRAVITY_ADAPTER.md) and [ADR 0005](docs/adr/0005-runtime-authentication.md) cross-reference.

**Switch and pinned file (XIA-120, 2026-12-30):** the engine stays off unless `KNOWQUARRY_ANTIGRAVITY_CLI` names the exact `agy` 1.6.4 file that passed Stage 0B (`stage0b-004`, `PASS` on 2026-12-29), on macOS with Apple silicon. Its hash and location are checked before every start, and an `agy` from `PATH` is never used. The production deny hook passed on the real `agy` (`stage0c-006`, `PASS` on 2026-12-30, 0 calls). Stage 1 also passed on 2026-12-30 (`stage1-001`), and so did KnowQuarry's own deletion of the copies that `agy` saves, on 2026-12-31 (`stage1-002`). One file, `cache/conversation_metadata.json`, never appeared in that run, so its deletion has been tested only with a fake `agy`. Where an entry above says otherwise, this one is newer.

**Stage 2 result (XIA-120, 2027-01-01):** Stage 2 ran on 2026-12-31 (`stage2-001`, 4 calls with real transcripts): no safety problem was found, but one of the four answers was rejected, and the notes cited their sources less precisely than those of Codex and Claude Code. On 2027-01-01 the maintainer decided **NO-GO for Stage 3 for now**. The engine stays off. Testing it again would start with a small, separately approved run on long transcripts. See the [live protocol](evals/antigravity/live-protocol.md).

**Gate status:** without the switch, `antigravity.UNAVAILABLE` stays active across every dispatch surface. Offline fake-CLI and documented-fixture tests do **not** prove real `agy` CLI compatibility, preventive isolation (`IS-01`–`IS-04`), real `usage --json` / `init` field names, valid plain-JSON answers from a real model, Workspace Team `usage --json` shape, `useG1Credits: false` override precedence, or absence of provider-internal retries/self-updates. Any further live run requires separate maintainer approval. Existing `codex`, `claude-plan/1`, and retired `claude-code` identities, archives, Personal Tags, Search, Ask, and paused batches remain preserved.

# v0.4.0 · released

**v0.4.0 was published on 2026-12-20** on [GitHub Releases](https://github.com/bxljoy/knowquarry/releases/tag/v0.4.0) and [PyPI](https://pypi.org/project/knowquarry/0.4.0/). It contains:

- **Claude Code with the user's Claude plan** ([PR #51](https://github.com/bxljoy/knowquarry/pull/51), [PR #52](https://github.com/bxljoy/knowquarry/pull/52)), replacing the API-key mode, after the shared engine settings and safer adapter ([PR #47](https://github.com/bxljoy/knowquarry/pull/47) to [PR #50](https://github.com/bxljoy/knowquarry/pull/50)). See [ADR 0005](docs/adr/0005-runtime-authentication.md).
- **Engine, model and effort for each analysis, and batches that fill in missing notes** ([PR #53](https://github.com/bxljoy/knowquarry/pull/53)). See [ADR 0008](docs/adr/0008-batch-analysis.md).
- **The offline preview and weekly queue removed**, with use without an engine ([PR #54](https://github.com/bxljoy/knowquarry/pull/54)). See [ADR 0004](docs/adr/0004-weekly-workflow.md).

The maintainer's hands-on checks of all three passed on 2026-12-20. Archive formats, analysis contracts, evidence mappings and cache identities are unchanged, and no migration runs. Offline tests, CI, an upgrade and downgrade check against the published 0.3.0, the release workflow and a fresh install from PyPI passed. The maintainer approved publishing with the question about Anthropic's terms still open ([ADR 0005](docs/adr/0005-runtime-authentication.md)). See the [release notes](docs/RELEASE_NOTES_0.4.0.md).

# v0.3.0 · released

**v0.3.0 was published on 2026-12-20** on [GitHub Releases](https://github.com/bxljoy/knowquarry/releases/tag/v0.3.0) and [PyPI](https://pypi.org/project/knowquarry/0.3.0/). It adds two features:

- **Global Knowledge Search** ([PR #39](https://github.com/bxljoy/knowquarry/pull/39), [PR #40](https://github.com/bxljoy/knowquarry/pull/40)): search learning notes and all archived transcripts, from the terminal app and `knowquarry search`. See [ADR 0007](docs/adr/0007-search.md) and the [measurements and limits](docs/IMPLEMENTATION_PLAN.md#global-knowledge-search).
- **Batch AI Analysis** ([PR #43](https://github.com/bxljoy/knowquarry/pull/43), [PR #44](https://github.com/bxljoy/knowquarry/pull/44)): analyze up to 20 chosen transcripts after one review. See [ADR 0008](docs/adr/0008-batch-analysis.md) and the [limits](docs/IMPLEMENTATION_PLAN.md#batch-ai-analysis).

The maintainer's hands-on checks of both features passed on 2026-12-20. Archive formats, analysis contracts, evidence mappings and cache identities are unchanged, and workspaces from v0.2.x need no migration. Offline tests, CI, upgrade checks from each v0.2.x version, the release workflow and a fresh install from PyPI passed. See the [release notes](docs/RELEASE_NOTES_0.3.0.md).

# v0.2.2 · released

**v0.2.2 was published on 2026-12-20** on [GitHub Releases](https://github.com/bxljoy/knowquarry/releases/tag/v0.2.2) and [PyPI](https://pypi.org/project/knowquarry/0.2.2/). It contains two fixes from [PR #37](https://github.com/bxljoy/knowquarry/pull/37): `knowquarry --workspace PATH` opens the terminal app on that workspace for one session, and the Library's language selector shows the current total. There is no schema change. Offline tests, CI, the release workflow and a fresh install from PyPI passed. See the [release notes](docs/RELEASE_NOTES_0.2.2.md).

# v0.2.1 · released

**v0.2.1 was published on 2026-12-19** on [GitHub Releases](https://github.com/bxljoy/knowquarry/releases/tag/v0.2.1) and [PyPI](https://pypi.org/project/knowquarry/0.2.1/). It bounds discovery: v0.2.0 scans could work through a channel's entire saved backlog before reaching new uploads. [PR #32](https://github.com/bxljoy/knowquarry/pull/32) makes scans bounded and recent-first, with explicit continuation and history verification. [PR #33](https://github.com/bxljoy/knowquarry/pull/33) rechecks recent uploads whose subtitles arrive late, [PR #34](https://github.com/bxljoy/knowquarry/pull/34) keeps excluded Shorts out of the recent listing, and [PR #31](https://github.com/bxljoy/knowquarry/pull/31) adds the version flags. There is no schema change.

Offline tests, CI, and a fresh install from PyPI passed. An authorized live CLI check in a scratch workspace covered continuation, cancellation and resumption, a requested video, and catch-up. The excluded-Shorts listing and the late-subtitle recheck have offline evidence only. The maintainer's hands-on TUI check was satisfactory for a two-channel scan, reading a transcript, and starting history verification. It found one display-only issue, which predates this release and is fixed in v0.2.2: the Library's closed language selector can show an outdated total. See the [release notes](docs/RELEASE_NOTES_0.2.1.md) and [release gates](docs/IMPLEMENTATION_PLAN.md#v021--bounded-discovery-patch).

# v0.2.0 · released

**v0.2.0 was published on 2026-12-18** on [GitHub Releases](https://github.com/bxljoy/knowquarry/releases/tag/v0.2.0) and [PyPI](https://pypi.org/project/knowquarry/0.2.0/).

**Interactive experience approved on 2026-12-16.** The plan is `uv tool install knowquarry`, then `knowquarry`, which opens a setup wizard and then a dashboard built with Textual. The existing CLI stays. See the [interactive experience](docs/UX_PROPOSAL.md).

M0 [source access research](research/source-access.md) and [ADR 0006](docs/adr/0006-source-access.md) separate discovery from acquisition. The [2026-12-17 amendment](docs/adr/0006-source-access.md#amendment-2026-12-17-yt-dlp-acquisition-no-data-api) drops the Data API and makes the user's own yt-dlp, invoked for subtitles only, the first YouTube provider ([reassessment](research/yt-dlp-reassessment.md)).

M1 adds the setup wizard, `~/.config/knowquarry/config.toml`, environment and Codex sign-in detection, and a minimal dashboard. Textual is now a runtime dependency. Offline CI drives the UI headlessly and installs the built wheel in a clean environment on Linux (Python 3.11 and 3.12) and macOS. No model calls.

The Library imports local transcripts, runs offline previews, and opens archived Markdown notes. It supports single-source Codex analysis with explicit consent and elapsed-time progress. Its Queue view shows saved offline jobs, attempts and failures, opens their notes, and requeues failed or waiting profiles without starting work. M3.1 single-video YouTube subtitle acquisition passed an authorized live smoke test in a scratch workspace. M3.2 adds the CLI subscription and Scan & Collect path. M3.3 adds subscription management and cancellable Scan & Collect to the TUI, with an explicit authorization for the whole scope and direct access to readable transcripts in the Library. The maintainer reported all [nine manual M3 acceptance checks](docs/IMPLEMENTATION_PLAN.md#v020--manual-acceptance-and-feature-freeze) passed on [PR #29](https://github.com/bxljoy/knowquarry/pull/29). The maintainer also passed the final targeted Library tests for language visibility, filtering, batch selection, confirmation and safe deletion, and approved the merge. M3 is complete: PR #29 merged at `275126d`, all applicable PR regression and packaging checks passed, and post-merge `main` CI passed.

**Feature scope was frozen for v0.2.0**, with stabilization limited to release-blocking correctness, data-loss, security, and core usability fixes. Its initial discovery could require broad enumeration and individual date checks; v0.2.1 bounds that work. Automatic captions may be inaccurate. Workspace Trash supports manual file restoration, not complete restoration of Queue or acquisition state in the app. Batch AI analysis (M4), scheduled collection (M5), and additional Library filters, sorting, and advanced management are deferred.

# Phase 4 · merged

**The 0.1.0 local-first preview is published** on [GitHub Releases](https://github.com/bxljoy/knowquarry/releases/tag/v0.1.0) and [PyPI](https://pypi.org/project/knowquarry/0.1.0/). The [release review](docs/RELEASE_REVIEW.md) records its scope and the outstanding V1 gates. The [automated release workflow](https://github.com/bxljoy/knowquarry/pull/21) is merged and configured, and published v0.2.0. See [Publishing](docs/PUBLISHING.md).

# Phase 3 · approved

**Local weekly workflow approved and merged.** Catalog discovery, durable mock analysis, retry, and ISO-week digest rendering are implemented. The [Phase 3 report](docs/PHASE_3.md) covers the private replay and remaining live and scheduler work. See the [weekly workflow decision](docs/adr/0004-weekly-workflow.md).

# Phase 2 · approved

**Offline two-source comparison approved by the maintainer.** The plain summaries covered 6/8 required concepts per source. The deep-learning guides covered 8/8, at over four times the length. All 200 guide citation links resolved. See the [pilot and replay](evals/phase2/report.md) and [decision record](docs/adr/0003-evaluation.md).

Both arms were scored by Codex with variant identities visible. No paid calls, live model benchmark, held-out release evaluation or human learning measurement. Stopped for Phase 2 review.

# Phase 1 · approved

**Approved by the maintainer.** Local import, mock analysis and separate candidate validation ran on both approved sources. All 16 tests passed locally. The two study guides contain 200 checked reference links. Their semantic quality remains unreviewed.

- [Review evidence and prompts](docs/PHASE_1.md)
- [Local note decision](docs/adr/0002-local-notes.md)
- [CLI usage](README.md)

Remote analysis remained disabled during Phase 1. Private results are under ~/KnowledgeBase/KnowQuarry.

# Phase 0 · approved

**Local fallback and four publisher samples demonstrated. Direct YouTube access unresolved. Approved by the maintainer.**

- [Specification conflicts, evidence and replay](research/README.md) · 10 synthetic cases, two Python versions, 909 aligned timed cues. Both reading views matched 6/7 valid texts, with different errors.
- [Upstream inventory](research/upstreams.md) · eight repository pages checked. All eight plus EJS pinned in the [revision snapshot](research/revisions.md). No grant identified for youtube-digest. Both agent CLIs present, isolation untested.
- [Accepted build-versus-reuse ADR](docs/adr/0001-phase-0.md) and [source policy](THIRD_PARTY_NOTICES.md).

[Isolated comparison](research/README.md#isolated-provider-comparison) reproduced across fresh hash-checked environments. Prefer direct yt-dlp for a future approved pilot. Keep the notes tool optional because of lost repetitions. See [wheel inventory](research/wheels.txt) before redistribution.

[Authorized publisher pilot](research/pilot.md) · Four sources, 2,258 intervals. All VTT sidecars byte-exact. Notes text matched 2/4 strictly and 4/4 after a post-hoc check for speaker labels and sound markers. Direct YouTube extraction was outside established platform permissions. No model evaluation authorized. Prefer local import with publisher-supplied timed text.
