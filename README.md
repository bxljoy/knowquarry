# KnowQuarry

KnowQuarry is a local-first terminal app and CLI for collecting and reading transcripts and turning them into cited learning notes. It preserves original subtitle bytes and uses stable segment IDs to link notes to source evidence. Collecting, reading and searching work without AI. Using Codex or Claude Code is optional, and nothing is sent until you confirm the exact transcripts.

**v0.4.0** adds Claude Code with your own [Claude plan](#3-choose-an-ai-engine-optional), lets you choose the engine for each analysis, fills in only missing notes in batches, and removes the offline preview and weekly queue. **v0.3.0** added [search](#search-your-library) across notes and transcripts, and [analysis of several transcripts](#analyze-several-transcripts) after one review. **v0.2.2** fixed `--workspace` for the terminal app and an outdated Library total. **v0.2.1** made **Scan & Collect** bounded and recent-first, without working through a channel's whole backlog. **v0.2.0** added interactive setup, a transcript Library, authorized YouTube subscriptions and **Scan & Collect**, plus a clean learning-note reader with evidence kept separate. The package includes the Deep Learning Skill and the General and AI Engineering learning profiles. See [what changed](CHANGELOG.md) and [known limitations](#known-limitations).

## Quick start

### 1. Install KnowQuarry

On macOS or Linux with Python 3.11 or newer:

```sh
uv tool install knowquarry
```

To upgrade an installation managed by uv, run `uv tool upgrade knowquarry`. To pin a fresh install to this version, run `uv tool install 'knowquarry==0.4.0'`. In an activated Python virtual environment, use `python -m pip install knowquarry`, `python -m pip install --upgrade knowquarry`, or `python -m pip install 'knowquarry==0.4.0'`. Use the same tool you originally installed with; do not install a second copy into another environment unless you intend to use both.

**Upgrading from 0.1.0:** Back up your workspace before first use. Choose your existing workspace in the setup wizard to keep local transcripts and notes. Using subscription management upgrades the existing SQLite state in place. 0.1.0 cannot open the upgraded state database; keep a pre-upgrade backup if you may need to downgrade. No reimport or new model run is required to read existing notes.

### 2. Run the setup wizard

```sh
knowquarry          # first run opens the setup wizard, later runs the dashboard
knowquarry setup    # change settings later
knowquarry doctor   # tools, engines and sign-in as JSON, for scripts
```

The wizard checks this computer and asks for a workspace folder, an AI engine, a learning profile, a note language and, optionally, YouTube support. Preferences are saved at the end. Signing in or explicitly approving a yt-dlp installation takes effect immediately.

### 3. Choose an AI engine (optional)

| Engine | You need | Billing | Default model and effort |
|---|---|---|---|
| None for now | Nothing. Import, read, search and collect subtitles without AI | None | None |
| Codex | The official [Codex CLI](https://github.com/openai/codex), signed in with `codex login` using ChatGPT | Your ChatGPT plan and usage limits; additional credits may apply | Codex's own defaults |
| Claude Code | The official [Claude Code](https://code.claude.com/docs/en/overview), signed in with `claude auth login` using a Claude Pro or Max plan | Your Claude plan and its limits; usage credits may apply if you turned them on | Claude Opus 5.5 at Medium |
| Antigravity *(off by default)* | One tested `agy` file, named in the [maintainer's switch](docs/ANTIGRAVITY_ADAPTER.md#the-switch), on macOS with Apple silicon, signed in through `knowquarry setup` with a personal Google AI plan | Your Google AI plan and its limits; AI credit overages may apply if enabled in your account or settings | Dynamically discovered first-party Gemini models (recommended: Gemini Neon at Medium) |

KnowQuarry runs the official command-line tool on your computer. It never installs it or stores its credentials, and it asks before sending anything.

- **Choosing:** setup preselects the engine that is ready and asks if both are. If none is, you can continue without one and choose later in Settings. **Analyze with AI** then explains what is missing and sends nothing. Your saved choice is never replaced, and KnowQuarry never switches engine, model or billing by itself.
- **Models:** pick a listed model or a custom identifier. Codex also offers its provider default. Use an exact model name for reproducible settings, because provider defaults can change. Whether your account can use a model is only known when an analysis runs.
- **Reasoning effort:** models with known support start at Medium. You can save another level in Settings.
- **Codex** needs a ChatGPT sign-in here. KnowQuarry doesn't pass your OpenAI API keys to it in this mode, so it can't fall back to API billing. Using an API key with Codex is possible only [from the command line](docs/CODEX_ADAPTER.md).
- **Claude Code** needs a Claude Pro or Max sign-in, checked before every analysis. KnowQuarry doesn't pass your Anthropic API keys or Claude Code settings to it, so it can't fall back to API billing. The API-key mode of v0.3.0 and earlier was removed: its notes stay readable, and you choose an engine again in Settings.
- **Claude plan terms:** Anthropic has not reviewed or endorsed this use. Its [terms](https://code.claude.com/docs/en/legal-and-compliance) allow you to sign in to the unmodified Claude Code with your own plan, but restrict what other products may do with plan sign-ins. Read them and decide for yourself. See [ADR 0005](docs/adr/0005-runtime-authentication.md).
- **Antigravity (off by default):** Only the maintainer's switch turns it on, and only with the exact `agy` 1.6.4 file that passed the safety tests. It isn't meant for other users yet, so without the switch it isn't listed as a choice. `agy` runs in a separate home folder that only KnowQuarry uses, with its own Google sign-in, which may be a private file there. Isolation and answer format passed Stage 0B with a real model on 2026-12-29. KnowQuarry's complete run path passed Stage 1 with synthetic text on 2026-12-30. The `agy` CLI cannot prove personal Google AI plan vs. Workspace Team billing (KnowQuarry relies on user confirmation of a personal account plus strict negative-signal filtering under [ADR 0009](docs/adr/0009-antigravity-cli-runtime.md)) and `useG1Credits: false` overage precedence cannot be proven non-destructively. Antigravity also saves headless runs locally in its CLI conversation history (not ephemeral; KnowQuarry deletes these copies after each run; if that fails or KnowQuarry is killed, it tries again at its next check and sends nothing more until they are gone), may use AI credits after plan limits if overages are enabled in your account, and may perform internal retries or background CLI self-updates (`AGY_CLI_DISABLE_AUTO_UPDATE=true` is set in the minimal environment, and the file's hash is checked before every start). See [ADR 0009](docs/adr/0009-antigravity-cli-runtime.md) and the [Antigravity adapter](docs/ANTIGRAVITY_ADAPTER.md).

### 4. Add YouTube support (optional)

Local transcript files work without it. YouTube support fetches subtitles with [yt-dlp](https://github.com/yt-dlp/yt-dlp), a separate tool you can install yourself or through an approved setup action. It isn't a KnowQuarry dependency, and upgrades stay manual:

```sh
uv tool install 'yt-dlp[default]'   # recommended; includes yt-dlp-ejs
uv tool upgrade yt-dlp              # upgrade regularly: YouTube changes break old releases
```

`pipx install 'yt-dlp[default]'`, `brew install yt-dlp` or an [official executable](https://github.com/yt-dlp/yt-dlp#installation) also work.

- **JavaScript runtime:** yt-dlp also needs deno 2.3 or later, or Node.js 22 or later. KnowQuarry uses one you already have and never installs Node.js, deno or uv.
- **Installing from the wizard:** if yt-dlp is missing and uv is available, the wizard, the Dashboard’s **YouTube setup** shortcut, and **Add transcripts → Fetch one YouTube video** in the Library can run `uv tool install 'yt-dlp[default]'` for you. You see the exact command first and must confirm it. Setup verifies yt-dlp, its JavaScript runtime and EJS automatically, then shows when it is ready or what needs attention.
- **What KnowQuarry won't do:** it won't use sudo, change PATH or your shell configuration, upgrade a tool, or replace a yt-dlp you already have.

See [YouTube subtitles](#youtube-subtitles) for what is fetched and the permissions question.

## Transcript Library and learning notes

In a terminal, `knowquarry` opens a short setup wizard the first time. It checks this computer, then asks where to keep your workspace, which AI engine to use, and your learning profile and note language. After that, it opens a dashboard. Run `knowquarry setup` to change settings later. To open a different workspace once, run `knowquarry --workspace PATH`; your saved workspace doesn't change. The wizard arrives after the 0.1.0 preview; 0.1.0 on PyPI offers the subcommands below only.

- **Configuration** lives in `~/.config/knowquarry/config.toml`, or under `$XDG_CONFIG_HOME`, separately from your workspace. The wizard writes it, so you never need to edit it. It never holds API keys or passwords, and it is never replaced without your confirmation.
- **Saved settings never authorize sending a transcript or a paid run.** Choosing Codex in the wizard doesn't change `knowquarry analyze`, which needs its own `--provider` and `--allow-remote`. Subcommands only use the configured workspace, when `--workspace` is omitted.
- **Codex** sign-in goes through the official `codex login`. KnowQuarry detects whether you're signed in with ChatGPT but never reads or stores credentials.
- **No UI in scripts.** Without a terminal, or with `CI` or `KNOWQUARRY_NO_UI` set, plain `knowquarry` prints help and exits with status 2. Every subcommand works as before.

On the Dashboard, choose **Open Library → Add transcripts → Import a local file**. Select the imported row to read it. Choose **Open note** to read the saved analysis in the built-in Markdown reader. **Original source** opens the recording link when known or shows the original local transcript. **Open externally** offers the archived Markdown file in the system default, Cursor, or VS Code, with options to remember the editor, show the file in its folder, or copy its path. An older archive may still have the citation-heavy Markdown format; opening it in the reader leaves that file unchanged. Notes marked **Old preview** are extracts from a feature that was removed. They were made without AI, stay readable, and never count as a learning note.

To narrow the Library, use the language selector, or press **f** (**Filter & sort**) to filter by channel, learning note (has a note, no note, or old preview only) and publication date, and to sort by title, newest or oldest. Filters combine. Transcripts without a recorded channel or date have their own choice, **Unknown channel** or **Unknown date**; local imports are listed as **Local imports**. The line above the list shows how many transcripts match, for example "12 of 340 transcripts", and how many archives could not be read. Filters stay while you read a note or transcript and until you quit KnowQuarry. Importing or fetching a transcript that the filters would hide clears them, keeping the order.

To organize the Library, press **t** to tag the selected transcript. To tag several at once, mark them first with **Space**. Type a tag and press **Enter**, or choose from the tags you already have; **[~]** means that only some of the marked transcripts have a tag. Once you have tags, **Filter & sort** can show one of them, and **More actions → Rename or merge tags** changes a tag everywhere. All languages of a video share its tags, and new analyses keep them. Tags are saved in `.knowquarry/library.sqlite3` in your workspace; nothing is sent, and your archives don't change.

For source text, select a Library row and choose **Read transcript**. The default **Reading view** groups caption fragments into paragraphs without changing the words. **Timed segments** shows the archived segment IDs and precise timestamps. Use **Ctrl+F** to find text, **F3** / **Shift+F3** to cycle matches, arrow and page keys to scroll, or **Esc** to return to the same Library selection. Reading and searching do not change the archive or start analysis.

**Analyze with AI** opens a review with your saved engine, model, reasoning effort, profile and output language. You can choose another engine, model or effort there, for this analysis only; your saved settings don't change. If the chosen engine isn't ready, KnowQuarry explains why and sends nothing. It asks before sending the transcript and caption metadata, and shows elapsed time while it runs. If a note made with exactly these settings exists, it opens that note instead. Canceling the prompt sends nothing, and failures are not retried automatically. A provider default or a model with unknown support leaves effort to the provider. The requested settings are recorded; the effort actually used is unknown unless the provider reports it.

## Analyze several transcripts

In the Library, choose **More actions → Analyze several transcripts**. The list starts with transcripts that have no note, and can be filtered by channel. Pick up to 20, then review the batch: what will be sent and to whom, which transcripts already have a note, and which cannot be analyzed. Nothing is sent until you confirm, and the confirmation covers only that list.

- **Analyze transcripts without learning notes** is the default. It skips every transcript that already has a valid AI note, whichever engine or settings made it.
- **Analyze with current settings** also sends transcripts whose notes were made with other settings. The earlier notes are kept. Notes made with exactly the same settings are still reused.

You can choose the engine, model and effort for the batch on the same screen. Your saved settings don't change, and a paused batch keeps the settings it started with.

Transcripts are analyzed one at a time. You can leave the batch screen to browse, read and search; each note is available as soon as it is finished. Changing Settings, deleting items and starting another analysis wait until the batch ends.

- **Stopping:** stop after the current transcript, or stop now. Stopping now ends the running call without a note, and its usage may still count.
- **Problems:** the batch stops at the first usage limit, sign-in problem, timeout or other provider failure. A result that fails the evidence checks only fails that transcript, but two in a row stop the batch. Nothing is retried automatically.
- **Continuing:** finished notes are kept, and progress is saved in the workspace. Open the paused batch from the Dashboard or Library, review what is left and confirm again. Failed or stopped transcripts are sent again only if you tick that option. You can also discard the rest.

Nothing runs after KnowQuarry closes, and a saved batch never starts by itself.

## Search your library

Find material across everything you have saved. Press **/** on the Dashboard or in the Library, or choose **Search** on the Dashboard. Choose **Learning notes** or **Transcripts**, type, and press Enter. Transcripts cover every archived transcript, whether or not it has a note. You can filter by channel and publication date.

Press Enter on a result to open it where it matches: a note at that section, or a transcript at that timestamp. **Evidence** opens the transcript passage a note statement cites, and **Open note** opens a transcript's learning note.

The same search is available as a command:

```sh
knowquarry search context engineering
knowquarry search '"tool calls" latency' --in transcripts
knowquarry search caching --in transcripts --channel 'CHANNEL NAME' --from 2026-11-01 --to 2026-11-30
```

- **Results** list the most relevant sources first, with up to three excerpts each. Note excerpts show their section and kind; transcript excerpts show their time. Add `--json` for structured output with segment IDs.
- **Matching** ignores case and accents, and finds related English forms such as "agent" and "agents". Put a phrase in double quotes. If your words never appear in the same passage, sources containing all of them are listed separately.
- **Notes** means the newest analysis of each source. Offline previews are not searched.
- **Nothing leaves your computer.** Search makes no AI calls and changes no files. Sources with missing or damaged files are counted instead of silently skipped.

Search needs SQLite's FTS5 feature, which standard Python builds include. `knowquarry doctor` shows whether it is available. See [ADR 0007](docs/adr/0007-search.md) for the design.

### Find evidence for a question

Search needs every word to appear. To see what your library says about a question instead, press **e** on the Dashboard or in the Library and ask in your own words, in English, Chinese or both. KnowQuarry picks the key words, shows them for you to edit, and lists the passages that contain any of them. Passages containing more of the rarer key words come first.

- **Learning notes first.** Statements come from each source's newest learning note. A source without one contributes paragraphs of its transcript, labeled **Transcript, no note**. Old previews are never used.
- **Many sources, not one.** At most 3 passages per source, 12 sources, 24 passages and 40,000 characters. Language versions of the same video count once, and the one with a note is preferred.
- **Honest about gaps.** Key words found nowhere are named. Few or weak matches are marked **Limited evidence**, and a question with no matches says so.
- Press **Enter** to open a passage: a note at its section, or a transcript at its first segment. **Esc** returns to the same passage. **Space** leaves a passage out or puts it back.
- No AI engine is needed. Nothing is sent anywhere, and no file changes.

### Ask your library

Press **a** on the Dashboard or in the Library, choose **Ask**, or find **Ask your library** in the command palette. Type a question and press **Enter**: the evidence is found across your whole library as above, on your computer. Then press **g** or choose **Answer with AI…**.

- **One review, one send.** The **Generate an answer?** review shows the question, selected sources and evidence kinds, the request size, and the editable engine, model and effort alongside provider, sign-in and billing, with **Exactly what is sent** one step away. Nothing leaves your computer until you choose **Generate answer**, and then exactly what you reviewed is sent, once, under the workspace's single-task lock with a private run record. If the question or the chosen passages change, it must be reviewed again. Nothing is retried, and no other engine is tried.
- **Answers keep to the evidence.** Each statement cites its passages with compact IDs such as **[E1]**, **[E2]**, marks inference, disagreements and gaps, and lists statements with a citation problem, such as one that wasn't sent, apart under **Unverified**. A valid citation only means the passage was sent: it is not checked for meaning, so open it to confirm.
- **What a source doesn't say stays marked.** A learning note marks background from outside its source, unverified premises, interpretations and open questions. The engine gets these marks with each passage. The answer names these marks where it cites such a passage. A statement “from the sources” that cites nothing else is listed under **Unverified**, also in answers you saved earlier.
- **Read first, evidence on demand.** Scroll the answer with **Up**/**Down** or **PageUp**/**PageDown**; move between citations with **Left**/**Right** or **Tab**; press **Enter** on a citation to open the note at that statement or the transcript at that paragraph, and **Esc** to return to the same position. Press **i** or choose **Evidence** to inspect full titles, metadata, excerpts and the complete citation disclosure on demand.
- **Saved answers.** Every answer is saved privately in `.knowquarry/answers/` in your workspace. Press **v** on the Ask screen to reopen or delete one. Reopening sends nothing; passages that changed or are gone since are marked, never replaced. Saved answers are not notes: search, the Library and batches ignore them.
- Without an AI engine, finding evidence still works, and **Answer with AI…** points you to Settings. **Esc** while an answer is being prepared stops it.

## Get started from source

On macOS or Linux, install Python 3.11 or newer and clone the GitHub repository. Then install into a fresh environment and run the [offline demo](examples/local-library.sh).

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
sh examples/local-library.sh
```

The demo uses a temporary workspace and no AI. It imports a transcript, checks and stores a hand-written note, and searches both.

To import your own authorized transcript, run the following and use the returned ID. The workspace is the one you configured, or ~/KnowledgeBase/KnowQuarry. Use `--workspace PATH` before a subcommand to choose a different location.

```sh
knowquarry doctor
knowquarry import /path/to/transcript.vtt --title "Talk title"
knowquarry search "a phrase from the talk" --in transcripts
knowquarry analyze 'local:YOUR_SOURCE_HASH' --provider codex --model MODEL --allow-remote
```

The last command sends that transcript to OpenAI through your ChatGPT login. It returns a directory containing learning-notes.md, analysis.json, manifest.json, validation.json and checksums.json. New Markdown notes are meant for reading; citation mappings stay in `analysis.json` and resolve to the archived `segments.json` and transcript. In the Library, choose **Evidence details** for those mappings and timestamps, validation, runtime records, and any matching bundled evaluation. For ordinary use, omit `--workspace` throughout to use ~/KnowledgeBase/KnowQuarry. Keep that directory private and outside Git.

### Import and analysis boundaries

- Use local UTF-8 TXT or Markdown paragraphs, simple WebVTT or SRT cues, or JSON with a segments array of startMs, endMs, text and optional unique string id. Times are integer milliseconds. Untimed paragraphs have null bounds. Timed text retains overlaps, repeated words, multiline text and speaker labels. Raw cue references default to one-based positions. The parser supports a conservative subset of caption syntax, without rendering styles, regions or inline timing.
- Supply optional `--title`, `--origin`, `--language` and `--caption-type auto|manual|unknown`. Origin is descriptive only. Titles never determine paths. A repeat import with conflicting metadata fails. The ID is local: plus the original SHA-256. Files are read-only by convention, published by directory rename and verified on reuse. Hashes detect accidental changes, with no protection against a malicious local user replacing all files.
- Analyze with `--profile general` or `--profile ai-engineering`. Profiles are JSON-compatible YAML. The [portable skill](skills/deep-learning/SKILL.md) and [candidate contract](skills/deep-learning/contract.md) ship in the wheel.
- To validate an existing structured draft use `knowquarry analyze "$id" --profile general --candidate /path/to/candidate.json` in the same workspace. Change the profile to match the draft. Check items use open_question. An answer must use another kind. The profile records the intended audience. The validator cannot establish which instructions an external author actually followed.
- Import limit is 2,000,000 bytes. Serialized request and candidate limits are each 512,000 bytes. Oversized requests fail before anything is sent. Default timeout is 600 seconds, configurable up to 1,800 with `--timeout`. Analysis has no default engine, and each command handles one source: `--provider codex` uses your own ChatGPT login through the official Codex CLI and takes no USD budget. It needs `--allow-remote` and `--model`. Failed model runs are not retried automatically.
- A successful command can return partial coverage. Read validation.json for missing sections and uncovered IDs. Complete coverage requires all sections and contiguous declared spans, with valid references. Segment coverage is a diagnostic of declared spans, not proof that the ideas were covered or understood, and valid references are not the same as faithful ones. Claims still need semantic review. Errors exit 2. Use a trusted workspace with a single writer.

### YouTube subtitles

KnowQuarry can fetch one YouTube video's subtitles with a separately installed [yt-dlp](https://github.com/yt-dlp/yt-dlp). It is never bundled or imported, and the wizard installs it only with explicit approval. Use it only for videos you have permission to acquire and use. YouTube's Terms restrict downloading and automated access, and running a tool yourself doesn't settle that question. See [ADR 0006](docs/adr/0006-source-access.md).

Set it up as in [step 4](#4-add-youtube-support-optional), then:

```sh
knowquarry doctor   # its "youtube" entry reports yt-dlp, its age, EJS, the JavaScript runtime and the next step
knowquarry acquire 'https://www.youtube.com/watch?v=VIDEO_ID' [--language en]
```

In the interactive Library, choose **Add transcripts → Fetch one YouTube video**.

- **What is fetched:** subtitles only, never video or audio. English is the default. Choose Original language or another language explicitly. Native manual captions are preferred, then native automatic captions in the requested language. Machine translations and unrelated-language fallbacks are never used.
- **How yt-dlp is run:** no cookies, sign-in, proxies or PO tokens. External yt-dlp configuration, plugins and remote components are disabled. Requests are paced.
- **Failures:** a bot check, rate limit or refusal stops the run without retrying.
- **What is stored:** the original VTT bytes, archived like an import (`local:<sha256>`) with the video URL, channel, upload date, track and yt-dlp version. Rolling automatic captions are collapsed in the readable transcript only.
- **No analysis:** fetching never starts an analysis.
- **JavaScript runtime:** yt-dlp needs one for full YouTube support: deno 2.3 or later, or Node.js 22 or later. KnowQuarry enables a compatible Node.js automatically when deno is missing.

### Subscribe and collect

From the Dashboard, open **YouTube subscriptions** and select **Add channel**. Choose **All enabled channels** or **Selected channel**, then choose **Scan & Collect**. Confirm that you have permission for the displayed scope once; no per-video selection is required. During the run you can see elapsed time and actual counts, or choose **Cancel collection**. Completed transcripts stay saved. Choose **Open Library → Read transcript** to study one without analysis. **Analyze with AI** is separate and still requires explicit consent; for saved notes, **More actions → Evidence details** opens evidence separately.

The same workflow is available from the CLI:

```sh
knowquarry subscribe 'https://www.youtube.com/@CHANNEL_HANDLE'
knowquarry subscriptions
knowquarry collect 'https://www.youtube.com/@CHANNEL_HANDLE' --allow-collection
# With no channel argument, collect from all enabled subscriptions:
knowquarry collect --allow-collection
knowquarry collect --allow-collection --continue-recent
knowquarry collect --allow-collection --verify-more-history
```

Only use `--allow-collection` when you have permission covering the scan and the selected subtitles. A saved subscription does not grant permission. If permission only covers particular videos, restrict acquisition with repeatable `--video VIDEO_ID` flags. Those videos are looked up in a deeper listing of up to 2,000 entries per channel, and the summary counts any it could not find. Add `--discovery-only` for a bounded recent listing without per-video checks or subtitle requests. Collection is sequential and never starts AI analysis.

The first scan defaults to 30 days (`--lookback 7|14|30`), English subtitles (`--language original` or a language tag overrides for new subscriptions), and excluding Shorts and active/upcoming streams. Set optional `--min-duration` or `--max-duration` in seconds. Excluded Shorts don't count toward the recent listing's limit. Use `--include-shorts` or `--include-live` to relax those filters; live subtitles that aren't ready still cannot be fetched. Unknown required metadata is reported, not silently excluded. Run `subscribe` again with your desired preferences to update a channel; omitting `--language` retains its existing setting. Use `--disabled` to skip it in all-enabled collection. `unsubscribe` removes the subscription; it does not delete transcripts.

**Scan & Collect** takes a fresh bounded listing from each channel and prioritizes likely recent uploads. The first run allows more work across paced batches; routine scans use smaller budgets and favor new uploads while giving saved recent candidates a turn. Recent scans use the channel’s chosen lookback as a rolling date window. If recent work remains, **Continue recent** resumes the saved window without listing again. Canceling keeps completed archives and pending work. If a video published in the last 7 days had no usable subtitles, a later scan you start checks it again, at most once a day. The CLI's `--limit` can lower the metadata-check budget.

**Verify more history** checks saved historical candidates without listing again. If you need a deeper listing first, use `knowquarry collect --allow-collection --catch-up` in the same scope, then verify the saved candidates. Catch-up only lists; listing and checking are separately authorized operations. Catch-up leaves the saved recent window as it was. No listing assumes chronological order, and approximate dates only rank or defer candidates. Bounded scans and verification never advance the complete-coverage checkpoint. A catch-up listing can advance it only after storing all entries returned by an untruncated listing with no coverage warnings. That checkpoint is about the listing, not exact dates, caption availability, or completeness of YouTube’s catalog.

The summary reports work done this run, recent candidates still to check, and a separate historical backlog. It can say “No new subtitles collected in this bounded scan,” not that there are no new uploads. Access restrictions, anti-bot responses, and rate limits stop the entire operation without retry.

**Library → More actions** can reveal an archive folder, reacquire YouTube subtitles in another language, or move a note or selected transcripts and their analyses to the workspace’s `.trash` folder. Reacquiring leaves the old transcript and analyses in place. Removing a learning note keeps its transcript; removing a transcript clears its associated collection references. Shared content used by another video or a local import is not removed by these actions. Removing a subscription keeps its archives.

## Known limitations

- A bounded scan does not prove that every upload on a channel was found. yt-dlp does not always supply reliable dates or ordering, so videos still need individual publication-date checks, and only a complete catch-up listing (CLI only) advances the coverage checkpoint. Automatic captions may contain transcription errors.
- Recoverable Library Trash supports manual file restoration, not automatic restoration of prior acquisition state. With KnowQuarry closed, use the batch’s `.trash/library-*/removal.json` to restore whole bundles to the recorded relative paths without overwriting existing files. Tags are dropped when the last language of a video is deleted, and restoring files doesn’t bring them back.
- Search matches words and English word stems, not meaning. A quoted phrase split across two paragraphs is not found as a phrase, and punctuation inside a word is ignored, so "C++" also matches "C". See the [measurements and full list](docs/IMPLEMENTATION_PLAN.md#global-knowledge-search).
- Batch analysis has no command, takes up to 20 transcripts, runs one at a time and stops at any provider problem, including a timeout, even if it affects a single transcript. Usage for a call that was stopped or interrupted may already have been counted. If KnowQuarry is killed during a batch, a provider call that has already started may finish on its own; its result is not saved.
- Claude Code itself can repeat a request that was refused for safety reasons, and some rejected requests, on the same model. A batch that was paused with the removed API-key mode can't continue: its finished notes are kept, and you can discard the rest.
- KnowQuarry doesn't retry failed analyses. Codex's own connection retries have not been measured.
- Antigravity is off by default and can be turned on only by the maintainer's switch, with one tested `agy` file ([ADR 0009](docs/adr/0009-antigravity-cli-runtime.md)). Headless `agy` runs persist conversations locally in KnowQuarry's own `agy` folder, `~/.local/share/knowquarry/antigravity-home` (not ephemeral). KnowQuarry deletes these copies after each run. If that fails or KnowQuarry is killed, it tries again at its next check and sends nothing more until they are gone. `agy` may perform provider-internal retries or background self-updates.
- Scheduled collection, saved Library filters and collections are not included. Library filters are forgotten when you quit KnowQuarry. Tags don’t narrow Search, Find evidence or Ask.

## Development

Run `uv sync --locked --python 3.12` for an editable install: tests then run directly
against `src/`, with the skill and profiles read from the checkout. CI tests the built
wheel instead; add `--no-editable` to reproduce that. Run `uv run --no-sync python -m pytest -q`, `uv run --no-sync ruff check src tests`
and `uv run --no-sync ruff format --check src tests`. Add `-n auto` to `pytest` to run the full
suite in parallel, which is much faster on a multi-core machine. The [CI job](.github/workflows/local.yml)
uses the same lockfile and runs synthetic tests without provider credentials. It runs on Linux;
[macOS checks](.github/workflows/macos.yml) run weekly and on demand.
[Dependabot](.github/dependabot.yml) opens weekly PRs for Python and GitHub Actions updates.

The [Codex adapter review](docs/CODEX_ADAPTER.md) describes the opt-in analysis path and its offline verification. [Claude Code](docs/CLAUDE_CODE_ADAPTER.md) describes the Claude plan mode, its isolation and what remains of the earlier API-key mode. [Antigravity](docs/ANTIGRAVITY_ADAPTER.md) describes the fail-closed Antigravity CLI adapter, its offline verification and remaining real-CLI isolation blockers. [ADR 0005](docs/adr/0005-runtime-authentication.md) and [ADR 0009](docs/adr/0009-antigravity-cli-runtime.md) record which login modes are supported and why.

See [contributing](CONTRIBUTING.md), [review status](STATUS.md), [standalone skill setup](docs/SKILL_SETUP.md) and the [source policy](THIRD_PARTY_NOTICES.md).

## License

KnowQuarry is available under the [MIT License](LICENSE).
See [Third-party notices](THIRD_PARTY_NOTICES.md) for the separate terms and
attribution that apply to external materials.
