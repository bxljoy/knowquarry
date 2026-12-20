# ADR 0004 · Use an explicit catalog for weekly discovery

Proposed at the Phase 3 review gate. **Retired on 2026-12-20.**

> The queue, its commands (`discover`, `status`, `retry`, `run`, `digest`), its screen and the offline mock were removed. They only made extractive previews, which were easy to mistake for AI notes, and [batch analysis](0008-batch-analysis.md) has its own progress and recovery.
>
> - **Kept:** `weekly.sqlite3`, its `jobs` table and `.weekly.lock`. Subscriptions, collection and Library deletion share this state, so existing workspaces need no migration and version 0.3.0 can still open them. Library deletion still removes the records of a deleted transcript. Nothing else reads or runs them.
> - **Kept:** files in `digests/`, and old previews. Previews are labelled, are never searched or counted as notes, and don't keep a transcript out of a batch.
> - **Settings:** a configuration with `runtime = "mock"` is read as no engine. The file changes only when the user saves Settings, and then the key is left out, which older versions also accept.
>
> The text below describes the original decision.

Record local source and profile pairs in a versioned SQLite queue. Accept a publication date only from the catalog. Treat a full catalog rescan as cheap and idempotent and process all dated backlog by default. This supplies catch-up without a remote discovery watermark for local files. Revisit watermarks if paginated discovery becomes an approved input.

Keep a workspace-wide OS lock for weekly commands and use short SQLite transactions. Commit the running state before invoking the mock. Validate and publish through the existing analysis path, then commit the outcome. An interrupted worker can resume the same attempt, reusing an existing validated result where available. A transient timeout is the only automatically retried runtime failure in this slice. No retry loop sleeps inside the command.

Render the digest deterministically from the queue and atomically replace its current revision. The index lists exactly the selected publication week and reports unresolved dates separately. Add semantic ranking only when reviewed learning notes and an evaluation can justify it.

See the [local review and replay](../PHASE_3.md) for the alternatives left open and verification.
