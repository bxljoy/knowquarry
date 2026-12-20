KnowQuarry 0.3.0 adds search across your library and analysis of several transcripts in one go.

- **Search:** Press **/** on the Dashboard or in the Library to search learning notes or all archived transcripts. Results open at the matching section or timestamp, and can be filtered by channel and publication date. `knowquarry search` does the same from the command line. Search runs on your computer, without AI calls or changes to your workspace.
- **Analyze several transcripts:** In the Library, choose **More actions → Analyze several transcripts** and pick up to 20. One review shows what will be sent, to which provider and with which settings. Nothing is sent until you confirm.
- **Keep working while it runs:** Transcripts are analyzed one at a time while you browse, read and search. Transcripts that already have a matching note are not sent again.
- **Stop and continue:** Stop after the current transcript or right away. Finished notes are kept, progress is saved, and you can continue later after a new review. Nothing resumes or retries by itself.

**Upgrade:** `uv tool upgrade knowquarry` or `python -m pip install --upgrade knowquarry`. Workspaces from v0.2.x need no migration, and existing notes stay valid. Back up your workspace first.

**Limits of search**

- It matches words and English word stems, not meaning, and has no language filter.
- A quoted phrase split across two paragraphs is not found as a phrase, and "C++" also matches "C".
- Notes and transcripts are searched separately. Only the newest analysis of each source is searched, and offline previews are not.

**Limits of batch analysis**

- It runs only in the terminal app while it is open, one transcript at a time.
- Any provider failure or timeout stops the batch, even if it affects one transcript. Claude Code usage limits appear as a general provider failure.
- Usage for a call that was stopped or interrupted may already have been counted. If KnowQuarry is killed, a call that has already started may finish on its own, and its result is not saved.
- A continued batch keeps its original settings. Settings, deletion and other analyses wait while a batch runs.

Scheduled collection, scheduled or parallel analysis, and a batch command are not included. Automatic captions may contain errors, and a bounded scan does not prove complete channel coverage.
