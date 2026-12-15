# ADR 0004 · Use an explicit catalog for weekly discovery

Proposed at the Phase 3 review gate

Record local source and profile pairs in a versioned SQLite queue. Accept a publication date only from the catalog. Treat a full catalog rescan as cheap and idempotent and process all dated backlog by default. This supplies catch-up without a remote discovery watermark for local files. Revisit watermarks if paginated discovery becomes an approved input.

Keep a workspace-wide OS lock for weekly commands and use short SQLite transactions. Commit the running state before invoking the mock. Validate and publish through the existing analysis path, then commit the outcome. An interrupted worker can resume the same attempt, reusing an existing validated result where available. A transient timeout is the only automatically retried runtime failure in this slice. No retry loop sleeps inside the command.

Render the digest deterministically from the queue and atomically replace its current revision. The index lists exactly the selected publication week and reports unresolved dates separately. Add semantic ranking only when reviewed learning notes and an evaluation can justify it.

See the [local review and replay](../PHASE_3.md) for the alternatives left open and verification.
