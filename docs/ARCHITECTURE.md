# KnowQuarry — Architecture

Status: proposed; implementation decisions must be validated in Phase 0. Python 3.11+ (confirm upstream compatibility), uv, Typer, Pydantic, SQLite, pytest, Ruff. No service process required.

## Component boundaries
```mermaid
flowchart TD
  CLI[CLI / scheduler] --> H[Deterministic orchestrator]
  H --> S[YouTube / local source]
  S --> T[Transcript provider]
  T --> R[Immutable source archive]
  H --> DB[(SQLite job state)]
  R --> C[Context builder]
  P[Learning profile + portable skill] --> C
  C --> A[Claude Code / Codex adapter]
  A --> V[Schema and grounding validation]
  V --> N[Versioned learning notes]
  N --> D[Weekly digest]
  V --> E[Evaluation reports]
```

Source adapters enumerate and fetch; ingestion normalizes; the orchestrator owns state and scheduling; runtime adapters execute a bounded request; learning owns analysis instructions; validators check output; repository owns filesystem paths and publication. Keep the CLI thin. Start with concrete modules and add a Protocol only at actual substitution points. No dynamic plugin registry.

## Suggested repository
```
src/knowquarry/{cli,config,models,repository}.py
src/knowquarry/sources/{youtube,local}.py
src/knowquarry/ingestion/{provider,normalize}.py
src/knowquarry/runtimes/{base,claude_code,codex}.py
src/knowquarry/pipeline/{orchestrator,state,schedule}.py
src/knowquarry/learning/{context,analysis,digest}.py
src/knowquarry/quality/{validators,render}.py
skills/deep-learning/{SKILL.md,references/,assets/}
skills/knowledge-digest/{SKILL.md,references/,assets/}
profiles/  tests/  evals/  docs/adr/
```
Use packaged resources for installed skills; resolve paths independent of working directory. Standalone skill distribution uses the same analysis contract. CLI supplies the same instructions explicitly in unattended mode rather than relying on automatic skill discovery.

## Contracts (illustrative Python types)
```python
@dataclass(frozen=True)
class SourceItem:
    source_id: str          # youtube:<video ID> or local:<sha256>
    source_type: str
    canonical_url: str | None
    title: str
    published_at: datetime | None
    duration_ms: int | None
    creator: str | None

@dataclass(frozen=True)
class Segment:
    segment_id: str
    start_ms: int | None
    end_ms: int | None
    text: str
    raw_cue_ids: tuple[str, ...]

@dataclass(frozen=True)
class Transcript:
    source_id: str
    language: str | None
    caption_type: str       # manual, auto, local, unknown
    raw_sha256: str
    segments: tuple[Segment, ...]
    normalization_version: str

class TranscriptProvider(Protocol):
    def fetch(self, item: SourceItem, target: Path) -> FetchResult: ...

class AgentRuntime(Protocol):
    def analyze(self, request: AnalysisRequest) -> AnalysisResult: ...
```
`FetchResult` includes typed outcome and provenance, not just text. `AnalysisRequest` includes explicit trusted instructions, untrusted source data, profile, schema, timeout, allowed working directory and task ID. Result includes validated candidate payload or failure, model/version when exposed, wall time, token usage when available, and exit status. Missing telemetry is null. Use explicit schema versions and migration tests. Canonical serialization and SHA-256 support stable caching.

## Evidence and output
Example structured payload (illustrative, not actual source):
```json
{"schema_version":1,"claim_id":"c01","kind":"source_claim","statement":"The speaker recommends isolating sessions.","segment_ids":["s0042"],"uncertainty":null}
```
Claim kinds: source_claim, explanation, background, inference, assumption, open_question. Source claims require existing segment IDs; added explanations must not masquerade as quotes. Knowledge from outside the source is `background`, and its references locate the topic rather than support it. Unverified premises are `assumption`. An explanation can link related claims without implying that the speaker stated it. Render timestamps from segment metadata, never model guesses. For untimed sources use segment anchors. Preserve per-section coverage and missing/uncertain areas. Render Markdown deterministically from the structured result where practical. V1 baseline may be a single structured analysis call; explicit evidence-first extraction is an experiment, not a mandatory extra agent.

## Context and long sources
Estimate input size conservatively using runtime capability and reserve output headroom. If unknown, use configurable conservative limits. Partition contiguous segments on chapter/paragraph boundaries with bounded overlap. Record chunk manifest and IDs. Each chunk must be represented or explicitly failed; merge by claim/segment IDs, retain conflicting interpretations, and synthesize across all chunks. Never truncate by arbitrary character count. If chunks are incomplete, label partial, do not report complete. Digest consumes notes and their metadata rather than entire raw corpus. Keep source instructions in delimited data with clear trust separation.

## Persistence and file layout
```
~/.config/knowquarry/config.toml   # application configuration, outside the workspace
<workspace>/
  state.sqlite3
  sources/youtube/<video-id>/<raw-hash>/
    metadata.json
    original.vtt
    segments.json
    transcript.md
  sources/local/<content-hash>/...
  analyses/<source-key>/<analysis-key>/<run-id>/
    learning-notes.md
    analysis.json
    manifest.json
    validation.json
  digests/2026-W51.md
  logs/                  # redacted; private
```
Paths are generated from validated IDs, not user titles. Raw artifacts immutable. Analysis key hashes normalized source, profile, skill, schema, runtime config and known model version; run ID supports explicit reruns. If provider does not expose a model version, mark it unknown; cache reuse is based on requested config, not proof of identical inference.

SQLite tables: subscriptions(id, canonical_url, profile, enabled, discovery_watermark); sources(id, type, url, published_at, metadata_json); subscription_sources(subscription_id, source_id); artifacts(source_id, raw_hash, path, normalization_version); jobs(id, source_id, stage, status, attempt, next_retry_at, lease_until, error_code, analysis_key); runs(id, job_id, started_at, finished_at, runtime_metadata, validation_status); digests(week, revision, path). Unique constraints on source identity and logical job keys. Use migrations, foreign keys, short transactions, and a single-run OS lock plus job lease expiry. Never hold a DB transaction across network/model calls.

## Workflow and recovery
DISCOVERED -> FETCHED -> NORMALIZED -> ANALYSIS_PENDING -> ANALYZED -> VALIDATED -> COMPLETED. Independent states for stages, with RETRY_PENDING, BLOCKED, NO_CAPTIONS, PARTIAL, FAILED. `VALIDATED` means deterministic checks passed, not factual truth. Record semantic review separately. Retry transient network/timeouts with bounded exponential backoff+jitter, honor provider cooldown; permanent errors require user action. A missing-caption retry policy has an expiry and can be manually retriggered. Persist discovered backlog before advancing watermark; if enumeration fails or hits an unscanned boundary, do not advance past it. Overlap and stable IDs handle late indexing; periodic explicit backfill handles older omissions. Prefer known upload dates, never infer from playlist position. Apply budget limits to processing, not discovery completeness.

Write files in temporary directory on same filesystem; validate then rename atomically. Commit DB status after publish. Crash between rename and commit is repaired by matching manifest and hashes; orphan temp files quarantined. No claim of exactly-once remote inference: a crash can repeat a call; publication is idempotent. Persist attempts and cap retries. Stage logs contain IDs/status/timing, not transcript contents by default.

## Runtime safety and scheduling
Use subprocess argv without shell interpolation; validate URL scheme/host and reject unsupported URLs, redirects and filesystem traversal at appropriate boundary. Do not fetch arbitrary linked material. Resolve symlinks before access; constrain write paths. Use per-task temporary working directory, read-only source copy, minimal environment and explicit runtime permission/sandbox settings. Disable unrestricted tools/network where runtime supports it; required provider network is distinct from agent web/tool access. Never use blanket bypass flags. If safe unattended mode cannot be established, fail closed or require manual interactive analysis. Verify actual CLI versions, flags and behavior using local help and official docs; do not assume equal semantics across runtimes. Treat agent output as untrusted; no direct publication or executable code from model. No credentials in prompts, logs or archived metadata. Do not promise full OS isolation without testing it.

Engine names, defaults, billing text and readiness live in one table, `engines.py`, used by every screen and `doctor`. Adapters declare the cache identity of their results.

Authenticate only through each runtime's official CLI ([ADR 0005](adr/0005-runtime-authentication.md), [ADR 0009](adr/0009-antigravity-cli-runtime.md)). Codex defaults to the user's own ChatGPT login: pass the `CODEX_HOME` path but never read it, strip API-key variables, check `codex login status` and force the login method, so a run cannot fall back to API billing. Codex API-key mode requires an explicit key in the environment. Claude Code has one mode, the user's own Pro or Max plan (`claude-plan`): a minimal environment without API keys, a sign-in check before every run, and no user settings. The removed API-key mode (`claude-code`) can't run and only keeps earlier notes and settings readable. Google Antigravity (`antigravity`, `antigravity.py`, [ADR 0009](adr/0009-antigravity-cli-runtime.md)) uses the official `agy` CLI in a separate home folder with its own sign-in, checks for a personal Google AI plan, and remains disabled behind a fail-closed `UNAVAILABLE` gate pending real-CLI preventive isolation and billing-route validation. Execution limits (timeout, one remote task per workspace, tasks per run, no automatic model retries) are separate from billing. Run records store login mode, billing class and reported usage, with a null cost for subscription runs. The shared process boundary is in `runtime.py`; adapters are `codex.py`, `claude_plan.py` (which reuses the request limits and result checks in `claude_code.py`), and `antigravity.py`.

macOS launchd optional per-user scheduler; opt-in install/remove with explicit config and absolute paths. Respect local timezone/DST; document launchd local calendar semantics, missed runs and sleep behavior. Catch up using persisted watermark, not fixed seven-day lookback alone. Manual CLI works everywhere supported; Linux scheduler instructions may be manual initially. No schedule automatically installed during development.

## Security and rights
Only process content the user is authorized to access and process; respect platform terms and access restrictions. No automated cookie extraction, proxy evasion or arbitrary downloads. Explain that configured remote runtimes receive input text. Keep corpus outside Git, apply restrictive permissions where supported, provide delete/export documentation. Public tests use synthetic or explicitly licensed fixtures. See DESIGN_PRINCIPLES and SPEC. Add threat-model tests for injection, malicious path, oversized inputs, timeout and secret redaction.
