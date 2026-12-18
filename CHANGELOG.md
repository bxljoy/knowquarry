# Changelog

KnowQuarry uses [Semantic Versioning](https://semver.org/). Release tags use `vMAJOR.MINOR.PATCH`; the package version is declared in `pyproject.toml`.

## Unreleased

- Subscribe to YouTube channels and scan and collect authorized subtitles from the Dashboard or CLI, with filters, incremental checkpoints, and a resumable backlog. Collection never starts AI analysis. The Library groups secondary actions and can read archived transcripts directly.
- Prefer native English subtitles for new acquisition, with an explicit Original option and no translated or unrelated fallback. Collect in paced batches without repeated approval, and report unverified discovery separately from saved transcripts.
- Filter the Library and batch-deletion list by subtitle language. Check the selected language variants and associated analysis count before moving anything to recoverable Library Trash. Restoration is manual and does not restore prior database state.
- Reveal an archive, reacquire subtitles in another language, and move individual notes or selected transcripts and analyses to recoverable Library Trash.
- Read clean learning notes in a built-in Markdown reader and inspect citations, validation, and run evidence separately. The Library offers Medium reasoning effort and per-run overrides when model support is known.
- Add opt-in single-source analysis through Codex (ChatGPT login or explicit API-key mode) and Claude Code (API key and a per-run budget).
- Add a terminal setup wizard, settings, dashboard, and a transcript Library that imports local files, runs offline previews or explicitly consented AI analysis, and opens archived notes.
- Add a Library Queue view for offline weekly job status, failure details, archived notes, and requeueing.
- Include caption metadata and distinguish background knowledge and assumptions in the learning-note contract.
- Fetch one YouTube video's subtitles with the user's own yt-dlp (`knowquarry acquire`, Library **Add transcripts → Fetch one YouTube video**): subtitles only, no cookies or sign-in, original bytes archived with provenance. `doctor`, the wizard and the dashboard report yt-dlp, EJS and the JavaScript runtime. See the ADR 0006 amendment.
- Offer optional YouTube support in the setup wizard and Settings (`[youtube] enabled` in config.toml). A shared YouTube setup dialog, opened from the wizard, the dashboard and the Library, checks yt-dlp, EJS and the JavaScript runtime. If yt-dlp is missing and uv is available, it can run `uv tool install 'yt-dlp[default]'` after you confirm that exact command, and reports success only after verification. `doctor` adds a `next_step` hint.
- Validate and attest release artifacts before publishing them from an explicitly published GitHub Release.

## [0.1.0] — 2026-12-16

Initial local-first preview. Archive authorized local transcripts, preserve raw bytes and stable segment IDs, generate deterministic mock previews, and validate citations in structured study notes. A manual SQLite-backed weekly queue produces a reading index. The wheel includes the standalone learning skill and profiles.

[0.1.0]: https://github.com/bxljoy/knowquarry/releases/tag/v0.1.0
