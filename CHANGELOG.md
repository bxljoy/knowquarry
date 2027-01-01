# Changelog

KnowQuarry uses [Semantic Versioning](https://semver.org/). Release tags use `vMAJOR.MINOR.PATCH`; the package version is declared in `pyproject.toml`.

## Unreleased

- **Filter and sort the Library.** Press **f** or choose **Filter & sort** to filter by channel, learning note status and publication date, together with the language selector, and to sort by title, newest or oldest. Transcripts without a channel or date have their own **Unknown** choice. The Library shows how many transcripts match, such as "12 of 340 transcripts", and how many archives could not be read. Filters stay while you read and until you quit. Nothing in your workspace changes.
- **Find evidence for a question.** Press **e** on the Dashboard or in the Library and ask in your own words. KnowQuarry picks the key words, which you can edit, and lists passages that contain any of them: statements from learning notes first, then labeled transcript paragraphs for sources without a note. Results come from many sources, at most 3 passages each, within a fixed size. Words found nowhere are named, and weak results are marked. No AI, nothing sent, no files changed.
- **Ask your library.** Press **a** on the Dashboard or in the Library, or choose **Ask**. KnowQuarry finds evidence across your whole library on your computer; **Answer with AI…** then shows one **Generate an answer?** review with selected sources and **Exactly what is sent**, and sends it once under the workspace task lock with a private run record. Answers display readable text with compact **[E1]** citations, mark inference, disagreements and gaps, and list statements whose citations don't hold apart under **Unverified**. What a note marks as background, an unverified premise, an interpretation or an open question stays marked, and doesn't count as a source on its own. Citations are checked to exist in the approved passages, not for meaning. Scroll independently with **Up**/**Down**, move between citations with **Left**/**Right** or **Tab**, press **Enter** to open the note statement or transcript paragraph, and press **i** (**Evidence**) for full metadata and excerpts on demand. Answers are saved privately in `.knowquarry/answers/`; reopen or delete them with **v**, without sending anything, and see which passages changed since. Version 0.4.0 ignores this folder.
- **Tag your transcripts.** In the Library, press **t** to add or remove tags, with completion from the tags you have. Mark several rows with **Space** to tag them together. Filter by tag, and rename or merge tags under **More actions**. All languages of a video share its tags, and they survive new analyses. Tags are kept in their own file in your workspace, so archives, notes and search don't change, and version 0.4.0 still works there and ignores them. See [ADR 0010](docs/adr/0010-personal-tags.md).
- **Very short transcripts are shown when opened.** A transcript that fits on one line could open as an empty page until something redrew it.
- **Folders without access are no longer taken for empty ones.** If macOS or Linux refuses access to part of a workspace, KnowQuarry now says so and stops. Before, it could show an empty Library or no saved answers, or hide a paused batch and start another. With Python 3.14 it could also analyze a transcript again although its note existed, or delete a transcript and leave its notes behind. A batch that loses access pauses and can be continued. Nothing in the workspace format changes.
- **Control characters in learning notes are cleaned.** Text from an AI engine could carry terminal escape sequences or characters that reorder words into saved notes and onto the screen. New notes are saved without them, and earlier notes are shown without them; their files don't change. Line breaks, tabs, emoji and right-to-left text keep working.
- **Control characters in transcripts no longer reach the screen.** The transcript readers, search, evidence, saved answers and the Library show transcript text, titles and channels without them. This also lets search find words that such a character was attached to. Archived files don't change, so a transcript opened in another app still contains them.
- **Rejected AI answers say what was wrong.** If an answer doesn't pass KnowQuarry's checks, the message now names the check, such as "source_id is not the one of this transcript" or "2 cited segments do not exist", and the position of the item. The run record in `.knowquarry` keeps this as `reason`, also for a batch. What is accepted doesn't change, and the rejected answer is still not kept.
- **Antigravity CLI runtime integration (off by default).** Integrated the official Antigravity CLI (`agy`) runtime adapter (`antigravity/1`), Setup/Settings/Dashboard/`doctor`/Analyze/Batch/Ask engine UX, dynamic first-party Gemini model catalog (`gemini-4-neon` at `medium` recommended default), disclosures about AI credit overages and about the local copies that `agy` saves (KnowQuarry deletes them after each run; if that fails or KnowQuarry is killed, it tries again at its next check, even with the switch off, and tells you if copies stay), and the provider-neutral offline acceptance suite with canonical `FakeAgy` (`tests/fake_antigravity.py`). `agy` runs in a separate home folder with its own sign-in and a hook that denies every tool, so your own Antigravity setup is neither used nor changed. It can be turned on only with `KNOWQUARRY_ANTIGRAVITY_CLI`, a switch meant for the maintainer, on macOS with Apple silicon and with the one `agy` file that passed the safety tests. Without the switch, Setup, Settings and the review screens list it only if it is your saved engine. KnowQuarry checks that file before every start and never uses an `agy` from `PATH`, so `doctor` no longer lists `agy` under `optional_on_path` ([ADR 0009](docs/adr/0009-antigravity-cli-runtime.md), [Antigravity adapter](docs/ANTIGRAVITY_ADAPTER.md)). Existing Codex and Claude Code behavior, cache identities, and archived notes are unchanged.

## [0.4.0]

- **Claude Code now uses your own Claude plan (Pro or Max)** through the official Claude Code on your computer, the same way Codex uses ChatGPT. Choose it in setup or Settings. New setups start with Claude Opus 5.5 at Medium effort. Your sign-in is checked before every analysis, and an API key is never used. Anthropic has not endorsed this use; see [billing and limits](README.md#3-choose-an-ai-engine-optional). **Downgrade:** version 0.3.0 and older can't read a configuration that uses it.
- **Removed: running Claude Code with an API key.**
  - Your existing notes, caches and run records are kept and stay readable.
  - If it is your saved engine, nothing is sent until you choose an engine again. Your settings are not changed for you.
  - A batch paused in that mode can't continue. Its finished notes are kept, and you can discard the rest.
  - `knowquarry analyze --provider claude-code` stops with an explanation. Use `--provider claude-plan`.
- **Choose the engine, model and effort for one analysis or batch on its review screen.** Your saved settings are preselected and never changed by it.
- **New batches skip every transcript that already has a valid AI note**, whichever engine or settings made it. Choose **Analyze with current settings** to add notes made with other settings on purpose; notes made with exactly the same settings are still reused. Continuing a batch never adds transcripts to what you first confirmed.
- If a note made with exactly the chosen settings exists, **Analyze with AI** opens it and sends nothing.
- **Removed: Preview mode, the offline preview and the weekly queue.** They never used AI, and batch analysis replaces them.
  - Gone from the app: **Run offline preview**, **Open offline Queue** and the Preview mode engine. You can still use KnowQuarry without an AI engine: importing, reading, searching and collecting subtitles work as before, and **Analyze with AI** explains how to set one up.
  - Gone from the command line: `discover`, `status`, `retry`, `run`, `digest` and `--provider mock`. `knowquarry analyze` now needs `--provider codex`, `--provider claude-plan` or `--candidate`. `doctor` no longer reports `default_runtime`.
  - Your files are kept. Old previews stay readable and are marked **Old preview**. Old queue records and `digests/` files are left alone, and nothing runs them. A configuration saved with Preview mode means that no AI engine is set up.
- Save a reasoning effort in Settings. It applies to single analyses and new batches, and you can still change it each time. If the model doesn't support the saved effort, you are asked to choose another. **Downgrade:** version 0.3.0 and older can't read a configuration with a saved effort other than the recommended one. Set it back to the recommended effort first.
- See whether the chosen engine is ready before you send anything, with the same provider, sign-in, model, effort and billing details for single analyses and batches. `knowquarry doctor` reports the engines under `analysis_engines`. KnowQuarry never switches engines by itself.
- Remove email addresses and account or organization IDs from the error text kept for failed Codex runs. API keys were already removed.
- Keep reusing existing notes when the code that runs an engine changes without affecting results.

**Upgrade:** Back up your workspace first. Upgrading changes no file in the workspace: notes, evidence, caches, transcripts, old previews, queue records and paused batches are kept as they are. 0.3.0 can still open the workspace afterwards, but not settings that use Claude Code with your plan or a non-recommended saved effort, and it can't continue a batch started with Claude Code with your plan. See the [release notes](docs/RELEASE_NOTES_0.4.0.md).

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

[0.4.0]: https://github.com/bxljoy/knowquarry/releases/tag/v0.4.0
[0.3.0]: https://github.com/bxljoy/knowquarry/releases/tag/v0.3.0
[0.2.2]: https://github.com/bxljoy/knowquarry/releases/tag/v0.2.2
[0.2.1]: https://github.com/bxljoy/knowquarry/releases/tag/v0.2.1
[0.2.0]: https://github.com/bxljoy/knowquarry/releases/tag/v0.2.0
[0.1.0]: https://github.com/bxljoy/knowquarry/releases/tag/v0.1.0
