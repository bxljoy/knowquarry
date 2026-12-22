# Staged Live Verification Protocol for Antigravity Runtime (XIA-108)

> [!IMPORTANT]
> **Zero live inference is authorized by this document.** Under [XIA-110](https://linear.app/xiaoleibao/issue/XIA-110) (`agy 1.6.1–1.6.2`), real dispatch is currently **NO-GO / fail-closed (`UNAVAILABLE`)** due to incomplete preventive isolation (`IS-01`–`IS-05`) and unverified credit-overage/Workspace-billing differentiation. Every live stage below requires explicit, separate maintainer approval after Stage 0 gates are resolved.

---

## Stage 0 — Pre-Flight, Preventive Safety & Isolated-HOME Gate (Required Before Any Live Request)

All of the following must be complete and recorded in Linear before requesting Stage 1 approval:

1. **XIA-110 safety & policy gate resolved (Option A upstream controls OR explicit Option B maintainer risk-acceptance amendment to ADR 0009):**
   - Official `agy` CLI version (`>= 1.6.1`) and headless task interface verified.
   - **Preventive isolation (`IS-01`–`IS-05`) addressed explicitly:** fake-provider tests alone do **not** satisfy `IS-01`–`IS-05`, and post-execution `TOOL_USE_DETECTED` rejection is **not** preventive containment. Either upstream `agy` provides full tool-disable/max-turns, global-hook/MCP/config isolation, and `--no-session-persistence` (Option A), **or** the maintainer explicitly approves an ADR 0009 risk-acceptance amendment plus targeted real-CLI safety verification in XIA-112 (Option B).
   - **Auth & billing readiness verified without inference:** plain-text `agy login --status` confirms Google OAuth (not API key) and `agy usage --json` confirms consumer Gemini quota buckets; exact Pro vs. Ultra identification is **not** required, and any ambiguous billing route (signed-out, API key, GCP PAYG/Enterprise, missing consumer buckets, or unparseable output) fails closed (`AUTH_MISMATCH`, 0 calls). Document `useG1Credits` overage status and caveat.
   - **Model & effort pinned from dynamic discovery:** first-party Gemini model from `agy models` (preferred `gemini-4-neon` at `medium` → `gemini-4-neon-medium`), never hardcoded unsupported slug or silent switching.
2. **Code, integration & conformance complete ([XIA-109](https://linear.app/xiaoleibao/issue/XIA-109), [XIA-111](https://linear.app/xiaoleibao/issue/XIA-111), [XIA-102](https://linear.app/xiaoleibao/issue/XIA-102), [XIA-112](https://linear.app/xiaoleibao/issue/XIA-112)):**
   - Integrated on approved `main` including XIA-102 (Ask screen).
   - `tests/test_antigravity_acceptance.py` executes with `"antigravity"` (`FakeAgy`) enabled alongside `"codex"` and `"claude-plan"`, clearly separating Codex/Claude baseline passes from Antigravity fake-provider passes.
   - **One complete, unsplit offline regression run under a consistently isolated `HOME`** (`HOME=$(mktemp -d) .venv/bin/pytest`), plus `tests/test_identity.py`, `tests/test_runtime_golden.py`, `ruff check src tests`, `ruff format --check src tests`, and clean wheel install all pass with zero personal-workspace access.
   - Independent review in XIA-112 reports zero open blockers.
3. **Non-inference environment check on maintainer's machine:**
   - Run `knowquarry --workspace <scratch-dir> doctor` (0 model calls) and record installed `agy` version, plain-text login status classification, `agy usage --json` bucket presence, and discovered first-party Gemini catalog.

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
| **1.1** | Setup & readiness check | `doctor` + engine status in scratch workspace | **0** | Detects installed `agy`, version (`>= 1.6.1`), Google OAuth + consumer quota readiness; makes zero provider requests |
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
