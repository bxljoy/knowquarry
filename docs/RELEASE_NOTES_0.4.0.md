KnowQuarry 0.4.0 adds Claude Code with your own Claude plan, lets you choose the engine for each analysis, and removes the offline preview and weekly queue.

- **Claude Code with your Claude plan:** choose **Claude Code** in setup or Settings to analyze with the official Claude Code on your computer, signed in with a Claude Pro or Max plan. This works like Codex with ChatGPT. KnowQuarry checks the sign-in before every analysis and never uses an API key, so it can't fall back to API billing. If you turned on usage credits in your Claude account, Claude may use them after your plan limit; KnowQuarry can't see or prevent that and says so before sending. New setups start with Claude Opus 5.5 at Medium effort.
- **Choose the engine, model and effort for each analysis:** both review screens start from your saved settings, and changes there apply to that analysis or batch only.
- **Batches fill in missing notes:** a new batch skips every transcript that already has a learning note, whichever engine made it. Choose **Analyze with current settings** to add notes made with other settings on purpose. If a note made with exactly the chosen settings exists, **Analyze with AI** opens it and sends nothing.
- **Use KnowQuarry without AI:** importing, reading, searching and collecting subtitles need no engine. Setup offers **No AI engine for now**, and **Analyze with AI** explains how to set one up.

**Removed**

- Preview mode, **Run offline preview** and the Queue screen. Previews were extracts made without AI and were easy to mistake for learning notes.
- The commands `discover`, `status`, `retry`, `run` and `digest`, and `--provider mock`. `knowquarry analyze` now needs `--provider codex`, `--provider claude-plan` or `--candidate`; it no longer has a default engine. `doctor` reports `analysis_engines` instead of `default_runtime`.
- Running Claude Code with an API key (engine `claude-code`). `--provider claude-code` stops with an explanation.

**Upgrade:** `uv tool upgrade knowquarry` or `python -m pip install --upgrade knowquarry`. Back up your workspace first. No migration runs and no file in the workspace is changed by upgrading:

- Learning notes, evidence, transcripts and search work as before. A note is reused when you analyze again with the same settings.
- Old previews stay readable, labeled **Old preview (no AI)**. They are never searched, never counted as notes and never keep a transcript out of a batch.
- Old queue records and `digests/` files are left alone, and nothing runs them.
- If your saved engine was Preview mode, KnowQuarry starts with no engine and doesn't choose one for you. If it was Claude Code with an API key, nothing is sent until you choose an engine again.
- A paused batch continues with its original settings and only the transcripts you first confirmed. A batch paused in the removed API-key mode can't continue: its finished notes are kept, and you can discard the rest.

**Going back to 0.3.0** works for workspaces, notes and batches, with two exceptions: 0.3.0 can't read settings that use Claude Code with your plan or a saved reasoning effort other than the recommended one, and it can't continue a batch started with Claude Code with your plan. Change those settings first, or keep a copy of `config.toml`.

**Claude plan terms:** Anthropic has not reviewed or endorsed this use. Its [terms](https://code.claude.com/docs/en/legal-and-compliance) allow you to sign in to the unmodified Claude Code with your own plan, but don't let third-party developers "route requests through Free, Pro, Max, or Ultra plan credentials on behalf of their users". Whether that covers a local tool like KnowQuarry is unresolved. Read the terms and decide for yourself. See [ADR 0005](https://github.com/bxljoy/knowquarry/blob/main/docs/adr/0005-runtime-authentication.md).

**Limits**

- Claude Code needs an exact model, and Fable models are refused. Team and Enterprise plans are not accepted. Costs are recorded as unknown.
- Batches still run only in the terminal app, one transcript at a time, and stop at any provider problem. Nothing is retried automatically.
- Search matches words and English word stems, not meaning.

A direct API runtime, scheduled collection and analysis, and a batch command are not included.
