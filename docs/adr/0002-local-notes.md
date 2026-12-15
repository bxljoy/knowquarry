# ADR 0002 · Separate source evidence from a draft note

Proposed for Phase 1 review · 2026-12-15

## Decision

Use standard-library Python for the bounded local formats and a single offline mock worker. Generic timed JSON preserves the AI Engineer source IDs. WebVTT supports the MIT original. Keep overlapping cues because the [Phase 0 comparison](../../research/README.md) found legitimate repetition lost by cleanup. The available passage normalizer did not expose the original cue mapping. Prefer a maintained parser when format demands exceed this tested subset.

Validate a local candidate through the same schema and renderer used for the mock. Separate section coverage from cited evidence and semantic review. Preserve raw bytes and deterministic, versioned artifacts under content-derived paths. Python dataclasses and CLI flags suffice for the current configuration. Revisit configuration files when there is a second active runtime.

## Consequences

The [pilot](../PHASE_1.md) exercises ingestion, evidence mapping and failure handling without a paid request. The mock cannot teach or assess semantic quality. Local candidates make human review possible now. Unlike the proposed live adapter, the worker requires no network or credentials. Remote execution fails closed. Revisit a Claude Code adapter after explicit disclosure approval, usage limits and verification of unattended isolation. Never treat a temporary working directory as an OS sandbox.
