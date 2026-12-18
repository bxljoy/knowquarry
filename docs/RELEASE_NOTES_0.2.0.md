KnowQuarry 0.2.0 adds a terminal workspace for reading transcripts and studying them with optional AI assistance.

- **Setup and Library:** Run `knowquarry` to choose a workspace, learning profile, and note language. Import local transcripts, read timestamped paragraphs or timed segments, and search without sending anything off-device.
- **YouTube subtitles:** Subscribe to channels and use **Scan & Collect** for authorized subtitles. Collection is language-aware, paced, resumable, and separate from analysis. English is the default for new acquisition; machine translations are not used.
- **Learning notes:** Analyze one transcript with explicit consent using Codex with ChatGPT sign-in, or Claude Code with an API key and a per-run budget. Read clean Markdown notes with evidence in a separate view, or use offline previews without a model.
- **Manage archives:** Filter by subtitle language, reacquire another language, or review and move selected transcripts and their analyses to recoverable workspace Trash.

**Upgrade:** `uv tool upgrade knowquarry` or `python -m pip install --upgrade knowquarry`. Back up your workspace first. Existing archives and jobs remain readable, but v0.1.0 cannot reopen a state database upgraded by subscription management.

**Limits:** Initial discovery may require broad enumeration and individual date checks; incomplete scans do not advance checkpoints. Automatic captions may contain errors. Trash restoration is manual and does not restore prior database state. Batch AI analysis and scheduled collection are not included.
