KnowQuarry 0.2.2 fixes two problems in the terminal app.

- **Choosing a workspace:** `knowquarry --workspace PATH` now opens the terminal app on that workspace for one session. Previously the option was ignored and the saved workspace opened instead. Your saved settings keep their own workspace.
- **Library total:** The Library's language selector shows the current number of transcripts. It could previously show an outdated total, such as "All languages (0)", while closed.

**Upgrade:** `uv tool upgrade knowquarry` or `python -m pip install --upgrade knowquarry`. Workspaces from v0.2.0 and v0.2.1 need no migration.

**Limits:** Unchanged from v0.2.1. A bounded scan does not prove complete channel coverage, and automatic captions may contain errors. Batch AI analysis and scheduled collection are not included.
