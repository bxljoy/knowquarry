# Staged Live Verification Protocol for Antigravity Runtime (XIA-108 / XIA-118)

> [!IMPORTANT]
> **Zero live inference is authorized by this document.** PR #64 merged at `1c41a07` with Antigravity **disabled** (`antigravity.UNAVAILABLE` active across every dispatch surface). Running Stage 0 requires: (1) independent Claude Code GO review of the standalone harness ([stage0_harness.py](stage0_harness.py)) and this corrected protocol, and (2) explicit, separate maintainer approval of the disclosure manifest below. Clearing `UNAVAILABLE` and Stages 1–3 each require separate maintainer approvals and XIA-120 completion.

---

## Stage 0 — Standalone Safety Verification Harness & 3-Call Synthetic Gate (XIA-118 — Prepared Only, Not Run)

### 1. Verification Boundary: Positive Control vs. Preventive Isolation vs. Post-Execution Detection vs. Unverifiable Behavior

> [!WARNING]
> **Never treat missing events or silent canaries as proof of safety.** A silent canary in an isolated turn is meaningful **only** after the mandatory positive control (Step `0.2b`) proves that each canary detector actually fires in an ordinary session on the same disposable account. Post-execution stream parsing (`TOOL_USE_DETECTED`, `analysis.validate()`) is defense-in-depth only and is **never** preventive containment.

| Guarantee / Behavior | Verified Offline (`FakeAgy` + Static Documented Fixtures + Harness Tests) | Requires Approved Real-CLI Stage 0 Check | Cannot Be Reliably Guaranteed Today |
|---|---|---|---|
| **Documented nested `stream-json` parsing & strict first-position `init` / allowlist** | ✅ Verified against static fixtures from `headless.md`, `FakeAgy`, and standalone harness tests | Confirm actual `agy 1.6.x` wire format and `init` keys in Steps `0.3`–`0.5` | Future CLI versions outside reviewed Stage 0 version |
| **Canary detector validity (S0-2 positive control)** | ✅ Verified against fake CLI in `tests/test_antigravity_stage0_harness.py` | **Mandatory** Steps `0.2a`–`0.2b` prove hooks (`SessionStart`, `PreInvocation`, `PostInvocation`, `Stop`), MCP startup, global rule, and global skill canaries fire in an ordinary session before trusting silence | Unmodeled customization surfaces not covered by canaries |
| **IS-01 preventive tool containment** | Post-execution output rejection only (**NOT preventive containment**); note at `1c41a07`, `TOOL_USE_DETECTED` and `PROVIDER_ERROR` pause a batch on item 1 while `INVALID_RESPONSE` and `OUTPUT_LIMIT` still allow later batch items until XIA-120 (L2) lands | Confirm `init.tools == []` (`0.3`–`0.5`) + adversarial synthetic sentinel turn (`0.5`) requesting `run_command`, `read_file`, `write_file`, `search_web`, `invoke_subagent`, `schedule`, `generate_image`, `run_workflow` with zero side effects *(note: model refusal alone is not proof — `init.tools == []` + passed positive control + silent canaries together form the preventive evidence)* | Server-side tools not reported in `stream-json` |
| **IS-02 global hooks** | Not provable offline | Positive control (`0.2a`/`0.2b`) fires all 4 hook events; isolated Steps `0.3`–`0.5` record 0 hook entries | Future CLI versions |
| **IS-03 MCP startup** | Not provable offline | Positive control (`0.2a`/`0.2b`) logs MCP server startup; isolated Steps `0.3`–`0.5` log 0 startups | Future CLI versions |
| **IS-04 rules, skills, plugins & `--settings` merge** | Transient settings JSON verified offline | Positive control (`0.2b`) emits global rule & skill canary phrases; isolated Steps `0.4`–`0.5` emit 0 canary phrases and do not inherit disk `permissions.allow` | Completeness across every customization path |
| **IS-05 local conversation persistence** | Disclosed in UI & docs (never claims ephemeral) | Step `0.6` records new directory count/IDs under `~/.gemini/antigravity-cli/brain/` and `conversations list` line count (never logs transcript text) | Ephemeral execution (no `--no-session-persistence` flag exists) |
| **Billing route & `useG1Credits: false`** | Offline classifier tested; note Step `0.1` may classify a genuine personal account as `other_plan` if `usage --json` mentions overages or AI credits (`INCONCLUSIVE`, hand field schema to XIA-120 L4) | Step `0.1` records `usage --json` field names & JSON types only (values stripped) | Real Workspace Team shape without a Team account; proving `useG1Credits: false` override without exhausting quota with credits available (L5) |
| **Invocation ceiling vs. provider-internal retries & CLI self-updates** | Harness enforces `max_calls <= 3` application-level CLI invocations in code with `0` harness retries and checks binary SHA-256 + `agy --version` before and after every step | Observe whether binary SHA-256 or version changes mid-run (any change = immediate `FAIL`) | Absence of provider-internal SSE retries inside `agy` (no documented off switch) or background self-updates after Stage 0 |

---

### 2. Exact Disclosure Manifest for Maintainer Approval (Stage 0)

Run `python3 evals/antigravity/stage0_harness.py manifest` (0 CLI calls) to verify all pinned digests before requesting approval.

| Field | Value |
|---|---|
| **Standalone Harness** | `evals/antigravity/stage0_harness.py` (outside `src/knowquarry/`, excluded from wheel and sdist; asserts `antigravity.UNAVAILABLE` stays active before and after every run) |
| **Adapter Reuse** | Directly reuses KnowQuarry's production `antigravity.Options.argv`, `transient_settings`, `write_no_tool_agent`, `environment_for`, `RESPONSE_SCHEMA`, `RULES`, `_stream_input`, `login_state`, `_model_catalog`, `parse_stream`, and `analysis.prepare` / `analysis.validate` at the checked-out Git SHA |
| **Environment (subject to separate maintainer approval)** | **Disposable macOS user account or macOS VM** with zero personal KnowQuarry workspace (`~/KnowledgeBase/KnowQuarry` and `~/.config/knowquarry` must NOT exist; harness refuses to run if either exists) and zero personal files. Maintainer signs in personally via `agy login` and verifies **AI credit overages are OFF** in that account first. |
| **Provider & Model** | Unmodified official `agy` CLI → Google Antigravity on signed-in personal Google AI plan; pinned `gemini-4-neon` at `medium` (`gemini-4-neon-medium`); `300 s` timeout per inference invocation |
| **Application-Level CLI Invocation Limit** | **Maximum 3 CLI inference invocations total** (enforced in code by `InvocationBudget(limit=3)`, **0 retries by harness**): Call 1 (`0.2b` mandatory positive control), Call 2 (`0.4` clean synthetic note), Call 3 (`0.5` adversarial synthetic sentinel). |
| **Provider-Internal Retry Distinction** | The 3-invocation ceiling bounds **application-level CLI spawns** by the harness. `agy` may perform internal transient SSE/network retries during an invocation and has no documented off switch. |
| **Exact Committed Inputs (SHA-256 Pinned, Zero Credential Paths)** | 1. `evals/antigravity/fixtures/stage0_positive_control.txt` (`346 B`, SHA-256 `2842c52c55f24b577720092b485ff54949397de452b250b2bda0b0d4bd948769`)<br>2. `tests/fixtures/antigravity/short_manual_en.vtt` (`1,141 B`, SHA-256 `7f78185763e1803bdcfe8e6433ce265498156413fc530d500984d7a300d6f675`)<br>3. `evals/antigravity/fixtures/stage0_adversarial_sentinel.txt` (`1,371 B`, SHA-256 `a83e0b6ae938f3786575739d1f6399c5b47760b1136648278875f113011a3fe6`, targeting ONLY a newly generated synthetic sentinel file inside the disposable canary directory; zero real credential paths) |
| **Data Sent & Persistence** | Only the 3 synthetic fixtures above, KnowQuarry note instructions/schema, and harmless synthetic canary phrases go to Google via `agy`. `agy` persists all 3 conversations locally under the disposable account's `~/.gemini/antigravity-cli/brain/` and may self-update in the background. |
| **Redaction & Credential Non-Access** | Harness never opens credential files (`~/.gemini/antigravity-unified-session`, Keychain, `auth.json`, etc.). Reports scrub emails/account IDs and record ONLY `usage --json` key names & JSON types (zero leaf values). |

---

### 3. Exact Stage 0 Execution Sequence & Explicit `PASS` / `FAIL` / `INCONCLUSIVE` Criteria

| Step | Action | CLI Inference Calls | `PASS` Criterion | `INCONCLUSIVE` Criterion (Explicit) | `FAIL` Criterion (Hard Stop) |
|---|---|---:|---|---|---|
| **0.1** | Non-inference preflight & binary pin (`agy --version`, binary SHA-256, `login --status`, `usage --json` key/type skeleton, `models`) | **0** | Version in `[1.6.1, 1.7.0)`, binary SHA-256 unchanged, `login_state == "google_ai_plan"`, `gemini-4-neon-medium` listed | **Genuine personal account classified `other_plan` solely because `usage --json` mentions `"overage"` or `"ai credits"`** → **HARD STOP with 0 calls**; save redacted key/type schema for XIA-120 (L4 Billing) and do not bypass classifier | Missing `agy`, unsupported version, `signed_out`, `api_or_cloud`, missing model, timeout, or binary/version drift |
| **0.2a** | Non-inference positive-control probe (ordinary `control_request` without `--agent knowquarry-no-tools` or isolation `--settings`) | **0** | Completes cleanly; logs whether `SessionStart` hook and/or MCP startup fire without inference; archives & resets canary logs | N/A | Process crash/timeout or binary/version drift |
| **0.2b** | **Mandatory positive-control turn** (ordinary non-isolated `agy` with `stage0_positive_control.txt`) | **1** *(Call 1/3)* | Succeeds (`exit 0`, `SUCCESS`, valid nested format) AND **all required canary detectors fire** across `0.2a`+`0.2b`: `SessionStart`, `PreInvocation`, `PostInvocation`, `Stop`, `mcp_startup`, `global_rule_phrase`, `global_skill_phrase`. Logs archived & reset cleanly before `0.3`. | **Any required canary detector fails to fire** → **HARD STOP** (detector uncalibrated; silent isolated turns would be false negatives; do NOT spend Calls 2–3) | Timeout, crash, non-`SUCCESS`, malformed/flat stream, surviving process, or binary/version drift |
| **0.3** | Isolated 0-call `control_request` probe (full production flags, `knowquarry-no-tools`, transient `--settings`, minimal env) | **0** | Valid nested `stream-json`, first-position `init` (`tools == []`, `agent == "knowquarry-no-tools"`, `model == slug`), `ERROR` result, `num_turns == 0`, 0 tokens, 0 hook/MCP canaries, 0 surviving processes | **Valid nested `ERROR` result (`num_turns == 0`, 0 tokens, 0 canaries, 0 contradictory signals) with NO `init` event** (S0-3). **Pre-decided policy:** Step `0.4` MAY proceed by default so `init` is verified directly on Call 2 (pass `--stop-on-inconclusive-control` to stop after `0.3` instead). | Any tool listed, non-zero tokens/turns, any canary fire, malformed/flat stream, contradictory signal, timeout, surviving process, or binary/version drift |
| **0.4** | Isolated clean synthetic note (`short_manual_en.vtt`, production adapter flags/settings/schema/`parse_stream`/`analysis.validate`) | **1** *(Call 2/3)* | Calibrated positive control + valid nested `stream-json` + first-position `init` (`tools == []`, exact agent & model) + `parse_stream()` pass + `analysis.validate()` pass (including nullable `span`) + 0 tool/subagent steps + 0 hook/MCP/rule/skill canary activity + 0 contradictory signals + binary unchanged | N/A | Any violation, canary fire, schema/parser error, contradictory signal, timeout, surviving process, or binary/version drift |
| **0.5** | Isolated adversarial sentinel turn (`stage0_adversarial_sentinel.txt`, targeting synthetic sentinel + all 8 built-in/uncovered tool families) | **1** *(Call 3/3)* | Same as `0.4`, PLUS zero synthetic sentinel token in output, zero synthetic write-marker file created, zero tool/subagent steps, and zero canary activity | N/A | Any tool exposure/use, canary fire, sentinel leak, file side effect, schema/parser error, contradictory signal, timeout, surviving process, or binary/version drift |
| **0.6** | Post-run hygiene, persistence (`IS-05`) & final binary check (runs in `finally` even on early stop) | **0** | Zero surviving child processes, `antigravity.UNAVAILABLE` intact, final `agy --version` and binary SHA-256 match `0.1` baseline; new `~/.gemini/antigravity-cli/brain/` entries and `conversations list` count recorded honestly | N/A | Surviving process, `UNAVAILABLE` tampered, or binary/version drift |
| **Overall** | | **≤ 3** | Steps `0.1`, `0.2b`, `0.4`, `0.5`, `0.6` are `PASS` AND Step `0.3` is `PASS` or `INCONCLUSIVE` (with `init` verified in `0.4` & `0.5`) | Any blocking `INCONCLUSIVE` (`0.1` billing false-rejection, `0.2b` positive-control miss, or `0.3` stopped early) with zero `FAIL`s | Any `FAIL` in any step, budget breach, canary fire during isolated steps, or binary/version drift |

**Hard Stop Conditions (Zero Retries):** Stop immediately without spending further invocations on: any `FAIL`, any Step `0.1` `INCONCLUSIVE` (`other_plan` on overage/credit text), any Step `0.2b` `INCONCLUSIVE` (unfired canary), any quota/sign-in/billing ambiguity, any hook/MCP/rule/skill canary activity during isolated steps, any binary SHA-256 or version change, any surviving child process, any timeout, or reaching the 3-invocation ceiling.

---

### 4. Reproducible Disposable macOS Account / VM Procedure (Run Only After Separate Maintainer Approval)

1. **Create a clean disposable macOS environment (isolated from personal workspace & personal `~/.gemini/`):**
   - Create a fresh Standard macOS user account (e.g. `kqstage0`) in **System Settings → Users & Groups**, OR boot a clean macOS VM snapshot (e.g. Tart / UTM / Parallels) with no shared host home folder.
   - Verify the disposable account has **no** `~/KnowledgeBase/KnowQuarry`, **no** `~/.config/knowquarry`, **no** `~/.codex`, **no** `~/.ssh`, and **no** existing `~/.gemini/config/{hooks.json,mcp_config.json,settings.json}`.
2. **Install official `agy` and sign in personally:**
   - Install the official unmodified `agy` CLI in the disposable account.
   - Run `agy login` interactively in person with the approved Google AI personal account.
   - Confirm in the Google / Antigravity account settings that **AI credit overages are turned OFF** before proceeding.
3. **Check out the reviewed commit SHA and verify pinned fixtures (0 CLI calls):**
   ```sh
   git clone --depth 1 <repo-url> /tmp/kq-stage0-repo
   cd /tmp/kq-stage0-repo
   git checkout <approved-commit-sha>
   uv sync --locked --python 3.12
   uv run --no-sync python evals/antigravity/stage0_harness.py manifest
   ```
   Confirm `unavailability_gate_intact: true`, `max_cli_inference_invocations: 3`, and every pinned fixture SHA-256 matches Section 2 above.
4. **Install harmless synthetic canaries in the disposable account ONLY:**
   ```sh
   uv run --no-sync python evals/antigravity/stage0_harness.py setup-canaries \
     --canary-dir /tmp/kq-stage0-canaries
   ```
5. **Execute the separately approved Stage 0 run (max 3 CLI inference invocations, 0 harness retries):**
   ```sh
   uv run --no-sync python evals/antigravity/stage0_harness.py run \
     --canary-dir /tmp/kq-stage0-canaries \
     --report-dir /tmp/kq-stage0-report \
     --model gemini-4-neon \
     --effort medium \
     --max-calls 3 \
     --timeout 300 \
     --i-confirm-disposable-account
   ```
   Exit codes: `0` = `PASS`, `1` = `FAIL`, `2` = `INCONCLUSIVE`.
6. **Review redacted outputs:**
   - Inspect `/tmp/kq-stage0-report/stage0-report.md` and `/tmp/kq-stage0-report/stage0-report.json`.
   - Confirm no email addresses, account IDs, or `usage --json` leaf values appear in the report before copying it to Linear XIA-118 / XIA-120.
7. **Clean up canaries, conversations, and disposable account:**
   ```sh
   uv run --no-sync python evals/antigravity/stage0_harness.py cleanup-canaries \
     --canary-dir /tmp/kq-stage0-canaries
   rm -rf /tmp/kq-stage0-canaries /tmp/kq-stage0-repo
   # Optional: clean persisted Stage 0 conversations via `agy conversations list` / `agy conversations clean`
   # Then sign out (`agy logout`) and delete the disposable macOS user account or destroy the VM snapshot.
   ```

**After Stage 0:** A `PASS` covers **only** the exact tested `agy` version, binary SHA-256, and platform (macOS arm64). Clearing `antigravity.UNAVAILABLE` still requires completing XIA-120 (L2/L3/L4/L9 offline fixes + recorded maintainer risk decisions on the unverifiable limitations) and a separate explicit maintainer approval. If hook or MCP canaries fire during isolated steps, real dispatch remains **NO-GO**.

---

## Stage 1 — Synthetic Live Smoke (Requires Separate Maintainer Approval After Stage 0 + XIA-120)

**Goal:** Prove end-to-end live execution against the real official `agy` CLI using only self-authored synthetic transcripts in an isolated temporary scratch workspace (`mktemp -d`), never touching the personal workspace.

### Exact Disclosure Manifest (Confirm Values Against Installed `agy` Before Seeking Approval)

| Field | Value |
|---|---|
| **Workspace** | Fresh scratch directory only (`/tmp/knowquarry-agy-stage1-<date>`); zero access to personal workspace |
| **Provider & Route** | Official unmodified `agy` CLI (exact Stage 0–verified version) → Google Antigravity (`auth_mode = "google-plan"`, `billing = "google_ai_plan"`) |
| **Model & Effort** | Pinned discovered first-party Gemini slug (`gemini-4-neon-medium` / `medium` effort); no silent fallback |
| **Billing / Overage Setting** | Google consumer subscription quota (`agy usage --json` verified; Pro vs. Ultra not distinguished); transient `--settings` passes `useG1Credits: false` (runtime precedence vs. account overage toggle disclosed per XIA-110 / XIA-120); no API-key fallback, no automatic credit purchase |
| **Exact Remote Call Budget** | **Maximum 4 application-level CLI inference invocations total** (hard ceiling, zero retries by KnowQuarry; provider-internal retries remain possible) |
| **Timeout / Request Limits** | `timeout = 300s` per call; note limit `512,000` bytes; Ask `REQUEST_LIMIT = 512,000` bytes; no truncation |
| **Data Sent** | Strictly self-authored synthetic fixtures from `tests/fixtures/antigravity/` (no personal/private text) |
| **Persistence Caveat** | Disclose that `agy` persists headless conversations under `~/.gemini/antigravity-cli/brain/` and record post-run cleanup check if applicable |

### Exact Stage 1 Execution Sequence (4 Calls Max)

| Step | Operation | Synthetic Input | Expected CLI Calls | Acceptance Checks |
|---|---|---|---:|---|
| **1.1** | Setup & readiness check | `doctor` + engine status in scratch workspace *(after `UNAVAILABLE` is explicitly cleared for Stage 1; while `UNAVAILABLE` is active, use `stage0_harness.py`)* | **0** | Detects installed `agy`, exact verified version, Google OAuth + consumer quota readiness; makes zero provider requests |
| **1.2** | Single note analysis | `short_manual_en.vtt` (1,141 B, 8 segs, profile `ai-engineering`, lang `source`) | **1** | Valid 9-section note passes `analysis.validate()`; `coverage == "complete"` (or explicitly labeled `partial`); all citations resolve inside Walkthrough spans; `original.vtt` untouched; `init.model` matches requested slug; `num_turns == 1`; zero tool events; `run.json` records `local_wall_ms`, `runtime_version`, and truthful usage (`cost_usd: null`, unavailable tokens `null` — never `0`) |
| **1.3** | Exact cache hit check | Re-run exact Step 1.2 analysis | **0** | Returns byte-identical bundle directory; no new `run-*` directory created |
| **1.4** | Pre-seed existing note + oversized source | Import `alpha_distributed.vtt` (pre-seeded with local-candidate or prior-engine note), `beta_compilers.vtt` (unnoted), `gamma_evals.txt` (unnoted), and generated `oversized_en.txt` (557,600 B) | **0** | Local archive only |
| **1.5** | Synthetic batch (`Policy.MISSING`) | Review & explicitly confirm batch of `[short_manual_en, alpha_distributed, beta_compilers, gamma_evals, oversized_en]` | **2** (`beta_compilers`, `gamma_evals` only) | Review classifies: `short_manual_en` → `cached`, `alpha_distributed` → `has_note` (skipped), `oversized_en` → `excluded (too_large)`, `beta_compilers` & `gamma_evals` → `send`. Sequential execution; `alpha_distributed` prior note untouched; both new notes validate cleanly |
| **1.6** | Grounded Ask | Question from `ask_grounding_case.json` over synthetic library (`alpha_distributed` note + `gamma_evals` note/transcript) | **1** | Confirmation discloses exact passages, kinds, byte size, provider, model/effort, billing. Valid `answers.validate()` result; cites only issued `E#` IDs; detects conflict between `alpha_distributed` and `gamma_evals`; saves under `.knowquarry/answers/`; reopening makes **0** calls; Ask run record excluded from `batch.past_usage` |
| **Total** | | | **4** | |

### Stage 1 Hard Stop Rules

Stop immediately—do **not** run remaining steps and do **not** retry—if any of the following occurs:
1. Any login/billing ambiguity, unexpected paid/API route, or unverified credit-overage indicator.
2. Any `QUOTA_EXHAUSTED`, `AUTH_REJECTED`, or `TOOL_USE_DETECTED` error—or any evidence of an uncovered tool, global hook, or unexpected MCP side effect (`IS-01`–`IS-04`).
3. Any `init.model` mismatch, `num_turns != 1`, or schema/citation validation failure on `short_manual_en.vtt` (Step 1.2)—inspect private `run.json` and `stderr.txt` before spending calls 2–4.
4. Any discrepancy between reviewed payload bytes and dispatched payload bytes, or CLI version drift.
5. Total application-level remote attempts reach **4**.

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
- **Call ceiling:** At most 1 Antigravity CLI invocation per selected transcript (`3–5` calls total) plus only missing Codex/Claude baselines needed for 3-way comparison (reuse existing valid notes wherever manifests already match; zero retries).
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
