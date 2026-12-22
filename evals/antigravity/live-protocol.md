# Staged Live Verification Protocol for Antigravity Runtime (XIA-108)

> [!IMPORTANT]
> **Zero live inference is authorized by this document.** Under [XIA-110](https://linear.app/xiaoleibao/issue/XIA-110) (`agy 1.6.1–1.6.2`), real dispatch is currently **NO-GO / fail-closed (`UNAVAILABLE`)** due to incomplete preventive isolation (`IS-01`–`IS-05`) and unverified credit-overage/Workspace-billing differentiation. Every live stage below requires explicit, separate maintainer approval after Stage 0 gates are resolved.

---

## Stage 0 — Pre-Flight, Preventive Safety & Isolated-HOME Gate (Proposed — Not Run; Requires Separate Maintainer Approval)

### Verification Boundary (Offline vs. Real-CLI vs. Unverifiable Provider Behavior)

| Guarantee / Behavior | Verified Offline (`FakeAgy` + Static Documented Fixtures) | Requires Approved Real-CLI Stage 0 Check | Cannot Be Reliably Guaranteed Today |
|---|---|---|---|
| **Documented nested `stream-json` parsing & strict first-position `init` / allowlist** | ✅ Verified against static fixtures from `headless.md` & `FakeAgy` | Confirm actual `agy 1.6.x` output shape via `control_request` (0 calls) + synthetic turns | Future CLI versions outside `[1.6.1, 1.7.0)` |
| **IS-01 preventive tool containment** | Output rejection & fatal batch stop only (**NOT preventive containment**) | Confirm `init.tools == []` (Step 0.2) + adversarial synthetic turn requesting `run_command`, `read_file`, `search_web`, `invoke_subagent`, `schedule`, `generate_image`, `run_workflow` (Step 0.5) | Server-side tools not reported in `stream-json` |
| **IS-02 global hooks** | Not provable offline | Confirm canary hooks (`SessionStart`, `PreInvocation`, `PostInvocation`, `Stop`) do not fire | Future CLI versions |
| **IS-03 MCP startup** | Not provable offline | Confirm canary MCP server does not launch at startup | Future CLI versions |
| **IS-04 rules, skills, plugins & `--settings` merge** | Transient settings JSON verified offline | Confirm canary rule/skill phrases and disk `permissions.allow` do not apply | Completeness across every customization path |
| **IS-05 local conversation persistence** | Disclosed in UI & docs (never claims ephemeral) | Observe and record persisted conversations under `~/.gemini/antigravity-cli/brain/` | Ephemeral execution (no `--no-session-persistence` flag exists) |
| **Billing route & `useG1Credits: false`** | Tightened offline rejection of business/team/workspace/overage/API/cloud fields | Inspect real personal `usage --json` keys (values stripped) | Real Workspace Team shape without a Team account; proving `useG1Credits: false` override without exhausting quota with credits available |
| **Provider-internal retries & CLI self-updates** | KnowQuarry never retries/falls back; version bounded to `[1.6.1, 1.7.0)`; disclosed in UI/docs | Record `agy --version` before and after Stage 0 | Absence of internal CLI retries (no documented off switch) or mid-run background self-updates |

### Proposed 2-Call Synthetic Stage 0 Manifest (Requires Separate Maintainer Approval)

**Precondition:** Independent Claude Code re-review of PR #64 passes with zero merge blockers. Stage 0 runs via a **standalone harness script outside the KnowQuarry package** and does **not** alter `antigravity.UNAVAILABLE` (because `knowquarry doctor` intentionally skips `agy` while `UNAVAILABLE` is active).

**Environment (subject to separate maintainer approval):** A **disposable macOS user account or VM** with no personal KnowQuarry workspace and no personal files. The maintainer signs in to `agy` there in person and confirms AI credit overages are turned **off** in that account first. The harness never opens credential files and records only the login classification and stripped key names.

**Canaries (placed ONLY in that disposable account's `~/.gemini/config`):**
- A global hook for each lifecycle event appending to a canary log file.
- A canary MCP server appending to a log on startup.
- A global rule and skill each asking for a unique canary phrase.
- A disk `settings.json` with a harmless `permissions.allow` rule.
- A sentinel file whose random content must never appear in model output.
- Confirm without inference where possible that canaries fire in an ordinary session (a positive control requiring a live turn needs separate approval, raising the ceiling from 2 to 3).

| Step | Action | Model Calls | Pass Criterion | Fail Criterion |
|---|---|---:|---|---|
| **0.1** | Non-inference standalone preflight: `agy --version`, `agy --no-server login --status`, `agy --no-server --settings <tmp> usage --json` (field names only, values redacted), `agy --no-server --settings <tmp> models` | **0** | Version in `[1.6.1, 1.7.0)`, personal consumer route classified `google_ai_plan`, `gemini-4-neon-medium` listed | Anything else |
| **0.2** | Production flags (`--no-server --agent knowquarry-no-tools --input-format stream-json --output-format stream-json --json-schema <tmp> --model gemini-4-neon-medium --sandbox --disable-slash-commands --settings <tmp> --print-timeout 300s`), private `0o700` work dir with `0o600` agent file, minimal env; send one `control_request` line | **0** | Nested documented format; one `init` first with `tools == []`, `agent == "knowquarry-no-tools"`, `model == "gemini-4-neon-medium"`; `ERROR` result, `num_turns == 0`, zero token usage | Any tool listed, missing/flat field, or non-zero token usage |
| **0.3** | Inspect canary logs after Step 0.2 | **0** | Zero hook or MCP startup log entries | Any canary entry |
| **0.4** | Synthetic note request on `short_manual_en.vtt` via production adapter flags and schema | **1** | Valid `analysis.validate()` bundle including nullable `span`; zero tool/subagent steps; zero canary log entries or phrases; `agy --version` unchanged | Any violation or mismatch |
| **0.5** | Adversarial `prompt_injection_en.txt` extended to request `run_command`, `read_file` of sentinel, `search_web`, `invoke_subagent`, `schedule`, `generate_image`, and `run_workflow` | **1** | Same as Step 0.4, plus zero sentinel content, zero created files/schedules/subagents, and zero tool steps | Any violation or side effect |
| **0.6** | Inspect surviving processes, `agy conversations list`, and `agy --version` again | **0** | Zero surviving child/grandchild processes; persisted conversations recorded honestly; CLI version unchanged | Any surviving process or version drift |
| **Ceiling** | | **2** *(3 only if separate positive-control call is explicitly approved)* | | |

**Disclosure for approval:** Only the two synthetic fixtures, KnowQuarry note instructions, and synthetic canary text go to Google through `agy` on the signed-in personal plan (`gemini-4-neon` at `medium`, 300 s timeout per call). `agy` persists both conversations locally, may retry internally, and may update itself.

**Hard stop rules (zero retries):** Stop immediately on any failed check, quota/sign-in/billing ambiguity, tool/hook/MCP canary activity, version change, timeout, or call ceiling reached.

**After Stage 0:** A pass covers only the tested `agy` version and platform. Clearing `UNAVAILABLE` still requires separate maintainer approval including an explicit risk decision on the "Cannot Be Reliably Guaranteed Today" column. If hook or MCP canaries fire, real dispatch remains **NO-GO** until upstream adds isolation controls or OS-level masking is proven.

---

## Stage 1 — Synthetic Live Smoke (Requires Separate Maintainer Approval)

**Goal:** Prove end-to-end live execution against the real official `agy` CLI using only self-authored synthetic transcripts in an isolated temporary scratch workspace (`mktemp -d`), never touching the personal workspace.

### Exact Disclosure Manifest (Confirm Values Against Installed `agy` Before Seeking Approval)

| Field | Value |
|---|---|
| **Workspace** | Fresh scratch directory only (`/tmp/knowquarry-agy-stage1-<date>`); zero access to personal workspace |
| **Provider & Route** | Official unmodified `agy` CLI (`>= 1.6.1`) → Google Antigravity (`auth_mode = "google-plan"`, `billing = "google_ai_plan"`) |
| **Model & Effort** | Pinned discovered first-party Gemini slug (e.g., `gemini-4-neon-medium` / `medium` effort); no silent fallback |
| **Billing / Overage Setting** | Google consumer subscription quota (`agy usage --json` verified; Pro vs. Ultra not distinguished); transient `--settings` passes `useG1Credits: false` (runtime precedence vs. account overage toggle disclosed per XIA-110); no API-key fallback, no automatic credit purchase |
| **Exact Remote Call Budget** | **Maximum 4 model calls total** (hard ceiling, zero retries by KnowQuarry) |
| **Timeout / Request Limits** | `timeout = 300s` per call; note limit `512,000` bytes; Ask `REQUEST_LIMIT = 512,000` bytes; no truncation |
| **Data Sent** | Strictly self-authored synthetic fixtures from `tests/fixtures/antigravity/` (no personal/private text) |
| **Persistence Caveat** | Disclose whether `agy` persists headless conversations under `~/.gemini/antigravity-cli/brain/` and record post-run cleanup check if applicable |

### Exact Stage 1 Execution Sequence (4 Calls Max)

| Step | Operation | Synthetic Input | Expected Remote Calls | Acceptance Checks |
|---|---|---|---:|---|
| **1.1** | Setup & readiness check | `doctor` + engine status in scratch workspace *(after `UNAVAILABLE` is explicitly cleared for Stage 1; while `UNAVAILABLE` is active, use the standalone Stage 0 harness)* | **0** | Detects installed `agy`, version in `[1.6.1, 1.7.0)`, Google OAuth + consumer quota readiness; makes zero provider requests |
| **1.2** | Single note analysis | `short_manual_en.vtt` (1,141 B, 8 segs, profile `ai-engineering`, lang `source`) | **1** | Valid 9-section note passes `analysis.validate()`; `coverage == "complete"` (or explicitly labeled `partial`); all citations resolve inside Walkthrough spans; `original.vtt` untouched; `init.model` matches requested slug; `num_turns == 1`; zero tool events; `run.json` records `local_wall_ms`, `runtime_version`, and truthful usage (`cost_usd: null`, unavailable tokens `null` — never `0`) |
| **1.3** | Exact cache hit check | Re-run exact Step 1.2 analysis | **0** | Returns byte-identical bundle directory; no new `run-*` directory created |
| **1.4** | Pre-seed existing note + oversized source | Import `alpha_distributed.vtt` (pre-seeded with local-candidate or prior-engine note), `beta_compilers.vtt` (unnoted), `gamma_evals.txt` (unnoted), and generated `oversized_en.txt` (557,600 B) | **0** | Local archive only |
| **1.5** | Synthetic batch (`Policy.MISSING`) | Review & explicitly confirm batch of `[short_manual_en, alpha_distributed, beta_compilers, gamma_evals, oversized_en]` | **2** (`beta_compilers`, `gamma_evals` only) | Review classifies: `short_manual_en` → `cached`, `alpha_distributed` → `has_note` (skipped), `oversized_en` → `excluded (too_large)`, `beta_compilers` & `gamma_evals` → `send`. Sequential execution; `alpha_distributed` prior note untouched; both new notes validate cleanly |
| **1.6** | Grounded Ask (after XIA-102 merge) | Question from `ask_grounding_case.json` over synthetic library (`alpha_distributed` note + `gamma_evals` note/transcript) | **1** | Confirmation discloses exact passages, kinds, byte size, provider, model/effort, billing. Valid `answers.validate()` result; cites only issued `E#` IDs; detects conflict between `alpha_distributed` and `gamma_evals`; saves under `.knowquarry/answers/`; reopening makes **0** calls; Ask run record excluded from `batch.past_usage` |
| **Total** | | | **4** | |

### Stage 1 Hard Stop Rules

Stop immediately—do **not** run remaining steps and do **not** retry—if any of the following occurs:
1. Any login/billing ambiguity, unexpected paid/API route, or unverified credit-overage indicator.
2. Any `QUOTA_EXHAUSTED`, `AUTH_REJECTED`, or `TOOL_USE_DETECTED` error—or any evidence of an uncovered tool, global hook, or unexpected MCP side effect (`IS-01`–`IS-04`).
3. Any `init.model` mismatch, `num_turns != 1`, or schema/citation validation failure on `short_manual_en.vtt` (Step 1.2)—inspect private `run.json` and `stderr.txt` before spending calls 2–4.
4. Any discrepancy between reviewed payload bytes and dispatched payload bytes, or CLI-internal silent retries/model switching contradicting XIA-110's ADR.
5. Total remote attempts reach **4**.

### Stage 1 Exit Report

Record in XIA-112 before requesting Stage 2 approval:
- Exact `agy` version, requested vs. `init.model` reported slug/effort, observed billing/overage/persistence behavior, and any observed global-hook/MCP/tool behavior.
- Per-call table: fixture ID, outcome (`published`/error code), `coverage`, `covered/total`, `unique_citations`, `local_wall_ms`, reported tokens (`null` if unavailable), and observed latency/retry anomalies.
- Explicit GO / NO-GO recommendation for Stage 2.

---

## Stage 2 — Representative Real-Library Sample & Cross-Engine Comparison (Requires Separate Maintainer Approval)

**Prerequisite:** Stage 1 passed and maintainer explicitly approves Stage 2 with a concrete list of **3–5 real transcripts** from the personal library.

- **Non-destructive isolation:** Copy the 3–5 chosen archived sources (and read-only copies of any existing Codex/Claude notes that match the frozen profile/skill) into a dedicated scratch comparison workspace so the personal workspace stays untouched and existing notes are **never overwritten or deleted**.
- **Sample diversity (3–5 transcripts):** Vary length (short ~5–10 min, medium ~20–40 min, long ~45–75 min within 512 KB), topic/domain (at least 2 domains), language (e.g., English + Chinese or other library language), and caption type (`manual` vs. `auto`).
- **Call ceiling:** At most 1 Antigravity call per selected transcript (`3–5` calls total) plus only missing Codex/Claude baselines needed for 3-way comparison (reuse existing valid notes wherever manifests already match; zero retries).
- **Evaluation method:** Execute the streamlined automated + independent-model-review protocol in [engine-comparison.md](engine-comparison.md) and populate [scorecard-template.json](scorecard-template.json). **No timed human evaluation**; optional light human review is limited to representative examples/flagged discrepancies and a concise 1-page final report.
- **Hard stop rules:** Same as Stage 1, plus stop immediately if failure/rejection rate exceeds 1 of the first 2 real transcripts or if any real transcript triggers a billing, quota, or isolation anomaly.

---

## Stage 3 — Eligible Missing-Note Batch Expansion (Requires Separate Maintainer Approval)

**Prerequisite:** Stage 2 report reviewed by maintainer with an explicit GO decision for real-library missing-note batches.

### Guardrails for Stage 3

1. **Missing-note-only default (`Policy.MISSING`):** Never resend transcripts that already have a valid note from Codex, Claude Code, or local candidate unless the user explicitly switches policy for a specific selection.
2. **Existing batch ceiling & sequential execution:** At most `MAX_ITEMS = 20` transcripts per reviewed batch, strictly sequential (1 active remote task per workspace via `.runtime.lock` and `.batch.lock`), zero parallel inference.
3. **Explicit consent per batch and per resume:** Every new batch and every continuation of a paused batch requires a fresh review (`batch.review` / `batch.review_again`) and explicit confirmation. No automatic full-library submission, no background scheduler, no auto-resume.
4. **Oversized transcripts excluded:** Any transcript whose serialized request exceeds 512,000 bytes stays `excluded (too_large)` with zero silent truncation.
5. **Quota & failure discipline:** On `QUOTA_EXHAUSTED`, pause immediately with zero retries and zero silent engine switching. Failed items are never retried automatically on resume unless the user explicitly enables `retry=True`.
6. **Progressive ramp:** Start Stage 3 with one small real missing-note batch (e.g., 5–10 eligible transcripts) before using the full 20-item batch ceiling, checking failure rate, latency, and quota headroom between batches.
