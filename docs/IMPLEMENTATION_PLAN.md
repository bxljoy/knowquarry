# Implementation plan — gated vertical slices

Audience: human maintainer working with Claude Code or Codex. Read SPEC, DESIGN_PRINCIPLES, ARCHITECTURE, EVAL_STRATEGY and COMPETITIVE_RESEARCH first. These are proposed specifications, not implemented capabilities. Work one phase at a time; don't generate the entire target tree up front.

## Working agreement
At each phase: inspect repository and existing decisions; propose minimal changes; implement; run relevant tests; show evidence and unresolved issues; update ADRs and status; stop at gate for human review. No external download, paid run, credential access, schedule install, Git push or publishing without appropriate user authorization. No broad permission bypass. Do not fabricate test output, benchmarks, source content or provider features. Use small commits when requested, not automatically push. Record upstream versions and commands. Explain key design choices to maintainer, who wants to learn the engineering rather than handwrite all code.

## Phase 0 — validate upstream and scope
- [ ] Create research sandbox and inventory versions, licenses, and required access; verify actual CLI flags and skill install paths from official docs/local help.
- [ ] Run provider comparison on approved inputs and offline fixtures per COMPETITIVE_RESEARCH.
- [ ] Inspect competing workflows and select reference baseline; record which claims are verified vs documented only.
- [ ] Confirm macOS prerequisites (Python, uv, yt-dlp, applicable JS runtime/EJS, chosen agent runtime).
- [ ] Decide direct yt-dlp vs upstream normalizer; record ADR, license notices and source policy.
Gate: reproducible ingestion or working local-import fallback, evidence-based provider choice. If access prohibited/unavailable, do not bypass; continue local-only.

## Phase 1 — one source, one note
- [ ] Bootstrap minimal package, typed config, CLI `doctor`, `import`, `ingest`, `analyze`; pytest/Ruff and offline CI.
- [ ] Implement local transcript import first, then approved YouTube provider; archive raw bytes, segments, metadata, normalized Markdown and hashes.
- [ ] Write portable `skills/deep-learning/SKILL.md`, reference analysis contract and output template; default general profile, explicit AI profile.
- [ ] Implement first runtime adapter (Claude Code proposed), isolated task workspace and typed failures; verify actual sandbox capabilities.
- [ ] Generate structured notes with citations and deterministic rendering; implement schema/segment validation, timeout and partial coverage.
- [ ] Add fixture tests: overlapping captions, repeated legitimate words, malformed timestamps, Unicode, missing metadata, injection and path traversal.
Gate: one authorized video or local transcript produces complete, readable notes with traceable references and no raw mutation; manual review confirms useful explanations. Demo nontechnical input without changing core code.

## Phase 2 — learning quality before automation
- [ ] Implement profile schema and examples; chunk manifest for long sources, coverage tests and partial result semantics.
- [ ] Create small reference-annotated dataset; record rights and holdout split.
- [ ] Run summary baseline A and skill B; document metrics and human reading/knowledge check results.
- [ ] Implement evidence-first C only as a bounded experiment; evaluate with same inputs/settings and report latency/usage.
- [ ] Decide production analysis strategy using ADR; improve failure cases, not arbitrary complexity.
Gate: deterministic checks pass and EVAL_STRATEGY quality targets reviewed; select simplest satisfactory approach. No unsupported performance claims.

## Phase 3 — durable weekly workflow
- [ ] Add SQLite migrations, subscriptions, source IDs, queue, stage states, hashes, run locking and retry leases.
- [ ] Implement discovery with overlapping windows, verified dates, pagination/boundary tracking, persistent backlog and explicit unknowns. Simulate pinned, duplicate, reordered, delayed and missing-date items.
- [ ] Implement `run`, `status`, `retry`, versioned reanalysis, limits, atomic publication/reconciliation and recovery tests (including crash after publish before DB commit).
- [ ] Add Codex adapter and shared conformance tests; verify actual supported permission settings and provider auth separately.
- [ ] Add digest skill and ISO-week digest, coverage/failure report, recommendation reasons and links. Handle empty week and late completion.
- [ ] Implement opt-in macOS scheduler, removal and missed-run recovery. Test with user authorization; no unattended secrets or bypass flags.
Gate: multi-channel mock weekly run plus permitted live pilot; repeated runs do not duplicate published artifacts; interrupted run resumes; both runtimes demonstrated or explicitly blocked; deferred/failed items visible. If live provider unavailable, report release blocker rather than mark complete.

## Phase 4 — open-source release and portfolio
- [ ] Package CLI and standalone skills; confirm clean installation/uninstallation; write README with quick start, configuration and security/privacy limits.
- [ ] Add MIT license if owner approves; verify name availability separately; document notices and source rights. Exclude raw third-party transcripts, private logs, tokens, state and personal configuration via ignore rules; inspect staged files.
- [ ] Publish architecture diagram, ADRs, reproducible eval instructions and real benchmark report. Include negative results and limitations. Use synthetic demo or permissioned example.
- [ ] Run lint, type checks if adopted, unit/integration tests and clean install smoke test. CI requires no network/model credentials by default.
- [ ] Document manual installation of scheduler and standalone skill, compatibility matrix and troubleshooting.
Gate: release checklist in SPEC satisfied, quality metrics documented, no outstanding critical security or data-loss issues. Public release only after maintainer review.

## Suggested first coding session
Ask the agent to read the six docs, create `docs/adr/` and `research/`, inspect local installed tools, and execute Phase 0 only using approved sources. Do not scaffold future modules until selection and first vertical slice are reviewed. If internet or permissions unavailable, use synthetic fixtures, write the precise blocker and commands for user to run.

## Definition of done for any task
Acceptance test mapped to requirement; code reviewed for unnecessary abstraction; relevant tests executed (actual commands and output summarized); errors and uncertainty visible; docs updated; secrets and copyright constraints checked; maintainer can explain why design was chosen. Keep `STATUS.md` with completed work, evidence, decisions, remaining blockers and next gate.
