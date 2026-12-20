# Changelog

KnowQuarry uses [Semantic Versioning](https://semver.org/). Release tags use `vMAJOR.MINOR.PATCH`; the package version is declared in `pyproject.toml`.

## Unreleased

- Set up Codex and Claude Code the same way. If only one is ready, setup preselects it; if both are, you choose. New Claude Code setups start with Claude Opus 5.5 at Medium effort. Saved settings don't change, and KnowQuarry never switches engines by itself.
- Save a reasoning effort in Settings. It applies to single analyses and new batches, and you can still change it each time. If the model doesn't support the saved effort, you are asked to choose another. **Downgrade:** version 0.3.0 and older can't read a configuration with a saved effort other than the recommended one. Set it back to the recommended effort first.
- See whether the chosen engine is ready before you send anything, with the same provider, sign-in, model, effort and billing details for single analyses and batches. `knowquarry doctor` reports both engines under `analysis_engines`.
- Turn off Claude Code's own retries and model changes, so a failed request stops instead of being repeated or answered by another model. A few rejected requests are still repeated by Claude Code itself; see the [adapter review](docs/CLAUDE_CODE_ADAPTER.md). Claude Code 2.1.285 or later is now required for Claude analysis.
- Report Claude Code usage limits and refused API keys as such, for single analyses and batches.
- Continue a batch after one malformed Claude Code answer. Two unusable results in a row still stop it.
- Reject a Claude result if an exact model was requested and another one was used.
- Remove email addresses and account or organization IDs from the error text kept for failed Codex and Claude Code runs. API keys were already removed.
- Keep reusing existing notes when the code that runs Codex or Claude Code changes without affecting results.

## [0.3.0]

- Analyze up to 20 chosen transcripts in one batch: in the Library, choose **More actions → Analyze several transcripts**. Review what will be sent and confirm once. Transcripts run one at a time while you keep reading and searching. Existing matching notes are reused, progress is saved, and a stopped batch can be continued after a new review. Usage limits and provider problems stop the batch, and nothing is retried automatically.
- Search learning notes or all archived transcripts: press **/** on the Dashboard or in the Library, or run `knowquarry search`. Results are ranked by relevance, open at the matching section or timestamp, and can be filtered by channel and publication date. Search runs on your computer, without AI calls or changes to the workspace.

## [0.2.2]

- Open the terminal interface on another workspace for one session with `knowquarry --workspace PATH`. The option was ignored before. Your saved settings keep their own workspace.
- Show the current total in the Library's language selector, instead of an outdated count such as "All languages (0)".

## [0.2.1]

- Make **Scan & Collect** use fresh bounded listings and prioritize recent uploads without draining saved history. Continue recent work or verify older saved candidates explicitly, without re-listing. Existing workspaces require no migration.
- Leave excluded Shorts out of the recent channel listing, so they no longer take places from videos and streams.
- Check recent uploads again when their subtitles were not available yet: at most once a day, for 7 days after publication, and only during a collection you start.
- Show the installed package version with `knowquarry --version` or `knowquarry -V`, without opening a workspace.

## [0.2.0]

- Subscribe to YouTube channels and scan and collect authorized subtitles from the Dashboard or CLI, with filters, incremental checkpoints, and a resumable backlog. Collection never starts AI analysis. The Library groups secondary actions and can read archived transcripts directly.
- Prefer native English subtitles for new acquisition, with an explicit Original option and no translated or unrelated fallback. Collect in paced batches without repeated approval, and report unverified discovery separately from saved transcripts.
- Filter the Library and batch-deletion list by subtitle language. Check the selected language variants and associated analysis count before moving anything to recoverable Library Trash. Restoration is manual and does not restore prior database state.
- Read source text as timestamped paragraphs or compact timed segments, with local search and no archive rewrites. Reveal an archive, reacquire subtitles in another language, or move an individual note or selected transcripts and analyses to Library Trash.
- Read clean learning notes in a built-in Markdown reader and inspect citations, validation, and run evidence separately. The Library offers Medium reasoning effort and per-run overrides when model support is known.
- Add opt-in single-source analysis through Codex (ChatGPT login or explicit API-key mode) and Claude Code (API key and a per-run budget).
- Add a terminal setup wizard, settings, dashboard, and a transcript Library that imports local files, runs offline previews or explicitly consented AI analysis, and opens archived notes.
- Add a Library Queue view for offline weekly job status, failure details, archived notes, and requeueing.
- Include caption metadata and distinguish background knowledge and assumptions in the learning-note contract.
- Fetch one YouTube video's subtitles with the user's own yt-dlp (`knowquarry acquire`, Library **Add transcripts → Fetch one YouTube video**): subtitles only, no cookies or sign-in, original bytes archived with provenance. `doctor`, the wizard and the dashboard report yt-dlp, EJS and the JavaScript runtime. See the ADR 0006 amendment.
- Offer optional YouTube support in the setup wizard and Settings (`[youtube] enabled` in config.toml). A shared YouTube setup dialog, opened from the wizard, the dashboard and the Library, checks yt-dlp, EJS and the JavaScript runtime. If yt-dlp is missing and uv is available, it can run `uv tool install 'yt-dlp[default]'` after you confirm that exact command, and reports success only after verification. `doctor` adds a `next_step` hint.
- Validate and attest release artifacts before publishing them from an explicitly published GitHub Release.

**Upgrade:** Existing local transcripts, notes, and weekly jobs remain readable. Back up the workspace first: using subscription management upgrades the SQLite state, which v0.1.0 cannot reopen. Initial YouTube discovery can still need broad enumeration and individual date checks; incomplete scans do not advance their checkpoint. Automatic captions can be inaccurate. Batch AI analysis and scheduled collection are not part of this release.

## [0.1.0] — 2026-12-16

Initial local-first preview. Archive authorized local transcripts, preserve raw bytes and stable segment IDs, generate deterministic mock previews, and validate citations in structured study notes. A manual SQLite-backed weekly queue produces a reading index. The wheel includes the standalone learning skill and profiles.

[0.3.0]: https://github.com/bxljoy/knowquarry/releases/tag/v0.3.0
[0.2.2]: https://github.com/bxljoy/knowquarry/releases/tag/v0.2.2
[0.2.1]: https://github.com/bxljoy/knowquarry/releases/tag/v0.2.1
[0.2.0]: https://github.com/bxljoy/knowquarry/releases/tag/v0.2.0
[0.1.0]: https://github.com/bxljoy/knowquarry/releases/tag/v0.1.0
