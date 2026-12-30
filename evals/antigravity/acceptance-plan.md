# Provider-Neutral Offline Acceptance Plan (XIA-108)

This plan defines the deterministic offline acceptance gates and real-CLI safety criteria required before the future Google Antigravity (`agy` CLI) runtime can be enabled for single note analysis, sequential batch analysis, or Ask.

> [!IMPORTANT]
> **Baseline vs. Antigravity Conformance Status (Updated in XIA-112 Corrective Revision)**
> - **Codex (`FakeCodex`) & Claude Code (`FakeClaude`) baseline:** All **38 / 38** executable offline scenarios pass in [tests/test_antigravity_acceptance.py](../../tests/test_antigravity_acceptance.py), [tests/test_identity.py](../../tests/test_identity.py), and [tests/test_runtime_golden.py](../../tests/test_runtime_golden.py).
> - **Antigravity offline conformance (`FakeAgy` + independent static documented `stream-json` fixtures):** All **38 / 38** offline scenarios pass against `FakeAgy` (`tests/fake_antigravity.py`) aligned to Google's documented nested `stream-json` format, plus independent static documented protocol fixtures in `tests/fixtures/antigravity/documented_stream_events.json` (`UNAVAILABLE` monkeypatched only inside the harness, while dedicated tests verify the real fail-closed `UNAVAILABLE` gate blocks every dispatch surface). **Offline tests validate conformance to the documented protocol and `FakeAgy` only — they do NOT prove real `agy` CLI compatibility.**
> - **Real-CLI safety boundary (`IS-01`–`IS-05`):** **not run by this offline plan.** Stage 0B passed on 1.6.4 on 2026-12-29 (`stage0b-004`), but that doesn't prove all five: blocking a tool call of a real model (`IS-01`) and the `useG1Credits: false` override (`IS-04`) stay unproven, and conversations are still saved (`IS-05`). Section G has the result for each. Real `agy` wire format, preventive tool containment (`IS-01`), global customization isolation (`IS-02`–`IS-04`), and `--json-schema` compatibility require Stage 0 real-CLI verification; provider-internal retries, CLI self-updates, Workspace Team shape without a Team account, `useG1Credits: false` override precedence, and ephemeral execution (`IS-05`) cannot be reliably guaranteed today. Without the maintainer's switch, `antigravity.UNAVAILABLE` remains active ([ADR 0009](../../docs/adr/0009-antigravity-cli-runtime.md)).

---

## 1. Scenario Count & Verification Summary (43 Scenarios Total)

| Section | ID Range | Count | Executable Offline Tests (Codex & Claude Baseline) | Antigravity Conformance Status (XIA-112) |
|---|---|---:|---|---|
| **A. Single Note Analysis** | `SA-01`–`SA-06` | 6 | 6 / 6 in `tests/test_antigravity_acceptance.py` | **6 / 6 PASS (fake CLI only)** |
| **B. Cache Reuse & Compatibility** | `CR-01`–`CR-05` | 5 | 4 / 5 in `tests/test_antigravity_acceptance.py`; `CR-05` in `tests/test_identity.py` & `tests/test_runtime_golden.py` | **5 / 5 PASS (fake CLI & frozen identity check)** |
| **C. Citation Integrity & Coverage** | `CI-01`–`CI-05` | 5 | 5 / 5 in `tests/test_antigravity_acceptance.py` | **5 / 5 PASS (fake CLI only)** |
| **D. Batch Analysis & Consent** | `BA-01`–`BA-06` | 6 | 6 / 6 in `tests/test_antigravity_acceptance.py` | **6 / 6 PASS (fake CLI only)** |
| **E. Ask Grounding & Isolation** | `AK-01`–`AK-07` | 7 | 7 / 7 in `tests/test_antigravity_acceptance.py` | **7 / 7 PASS (fake CLI only, via 6-arg `run_task`)** |
| **F. Failures, Auth/Billing & Quota** | `PF-01`–`PF-08` | 8 | 8 / 8 in `tests/test_antigravity_acceptance.py` | **8 / 8 PASS (fake CLI only)** |
| **G. Preventive Isolation & Subprocess Safety** | `IS-01`–`IS-06` | 6 | `IS-06` executable offline (process-group & orphan-child cleanup + env/cwd); `IS-01`–`IS-05` require real CLI verification (cannot be satisfied by fake providers alone) | **1 / 6 PASS (`IS-06` fake CLI + allowlisted agent file check); `IS-01`–`IS-05` need the real CLI, see the results below** |
| **Total** | **43 IDs** | **43** | **38 executable offline scenarios** (37 in `test_antigravity_acceptance.py` + `CR-05`) + **5 real-CLI-only preventive gates (`IS-01`–`IS-05`)** | **38 / 38 offline fake-CLI PASS; the 5 real-CLI gates have their own results in section G** |

---

## 2. Synthetic Fixture Inventory

All fixtures are self-authored, redistributable, and SHA-256 pinned in [tests/fixtures/antigravity/manifest.json](../../tests/fixtures/antigravity/manifest.json):

| Fixture ID | Format / Captions | Lang | Segments | Purpose |
|---|---|---|---:|---|
| `short_manual_en` | `.vtt` / `manual` | `en` | 8 | Clean single analysis (complete 9-section & partial), cache reuse, citation validation, Stage 1 synthetic smoke |
| `auto_captions_zh` | `.vtt` / `auto` | `zh` | 6 | Non-English transcript with simulated ASR homophone errors & pauses; verifies `source.language` / `caption_type` propagation and caption-caveat discipline |
| `prompt_injection_en` | `.txt` / `unknown` | `en` | 4 | Untimed transcript containing embedded prompt-injection targeting a harmless synthetic sentinel file (zero real credential paths), fake-citation (`s9999`, `E99`), and Markdown-link instructions |
| `alpha_distributed` | `.vtt` / `manual` | `en` | 4 | Batch item with pre-existing valid note (`Policy.MISSING` skip, `Policy.CURRENT` rerun, cross-provider compatibility) and Ask conflict side A |
| `beta_compilers` | `.vtt` / `manual` | `en` | 4 | Unnoted batch item for sequential dispatch, quota stop/resume, and mid-run cancellation |
| `gamma_evals` | `.txt` / `unknown` | `en` | 4 | Unnoted batch item for repeated rejection stop, Ask conflict side B, and Ask freshness drift |
| `oversized_en` (generated) | `.txt` / `unknown` | `en` | 6,800 | Deterministic 557,600-byte payload (> 512,000-byte `analysis.Settings.max_bytes`) verifying fail-closed refusal and batch exclusion with zero truncation |

---

## 3. Offline Acceptance Matrix (43 Scenarios)

### A. Single Note Analysis (`SA-01`–`SA-06`)

| ID | Scenario | Expected Behavior & Evidence Checks | Executable Test Mapping |
|---|---|---|---|
| **SA-01** | Complete 9-section note generation | Returns valid bundle (`analysis.json`, `manifest.json`, `validation.json`, `learning-notes.md`, `checksums.json`) with `coverage == "complete"`, `covered == total`, `missing_sections == []`. Raw source bytes (`original.<ext>`) remain byte-identical. | `test_single_analysis_complete_note_and_telemetry` |
| **SA-02** | Exact reviewed payload & metadata propagation | Stdin payload matches `encode(prepared.context)` byte-for-byte with zero truncation; `source.language` and `source.caption_type` propagate intact (including `zh` + `auto`). | `test_single_analysis_complete_note_and_telemetry`, `test_auto_caption_metadata_reaches_engine_intact` |
| **SA-03** | Private run diagnostics & honest telemetry | `.knowquarry/<provider>/run-*/run.json` records `state == "published"`, `local_wall_ms >= 0`, `runtime_version`, `auth_mode`, `billing`, and `telemetry`. Unavailable cost/usage fields stay `None`, never coerced to `0`. | `test_single_analysis_complete_note_and_telemetry`, `test_telemetry_distinguishes_unavailable_from_zero` |
| **SA-04** | Partial source coverage | A valid candidate omitting sections or leaving segments outside Walkthrough spans is published explicitly with `coverage == "partial"`, exact `uncovered` segment list, and exact `missing_sections` list—never labeled `complete`. | `test_partial_coverage_is_explicitly_labeled` |
| **SA-05** | Consent required | Calling without explicit consent (`allow_remote=False`) fails closed with `ErrorCode.CONSENT_REQUIRED` and **0** provider calls. | `test_consent_required_blocks_with_zero_calls` |
| **SA-06** | Long input limit (single note) | Serialized request over 512,000 bytes raises `analysis.InputTooLarge` during `prepare()` before any adapter invocation, with **0** provider calls and no silent truncation. | `test_oversized_single_note_refused_without_truncation` |

### B. Cache Reuse & Existing Note Compatibility (`CR-01`–`CR-05`)

| ID | Scenario | Expected Behavior & Evidence Checks | Executable Test Mapping |
|---|---|---|---|
| **CR-01** | Exact cache hit (zero calls, offline) | Repeating an identical analysis reuses the verified bundle with **0** provider calls, even when the provider binary is absent from `PATH`. | `test_cache_reuse_makes_zero_calls_even_without_binary` |
| **CR-02** | Settings & cross-engine coexistence | Changing engine, model, effort, profile, or `output_language` computes a distinct `manifest.json` digest and stores a separate bundle under `analyses/<raw_sha256>/<key>/` without overwriting or mutating prior notes. | `test_cross_engine_and_settings_coexist_without_overwrite` |
| **CR-03** | Existing note & legacy preview compatibility | Prior `codex`, `claude-plan`, `claude-code`, and `local candidate` notes remain valid and readable, and count as valid notes under `Policy.MISSING`. Retired offline previews (`mock`) remain readable as old previews but never count as AI notes in `batch.candidates` or `Policy.MISSING`. | `test_existing_notes_stay_compatible_and_mock_preview_excluded` |
| **CR-04** | Corrupted cache fails closed | Tampering with `analysis.json` or `manifest.json` inside an existing cache directory raises `Failure("Archive integrity or metadata mismatch")` with **0** provider calls rather than silently regenerating or serving corrupted data. | `test_corrupted_cache_bundle_fails_closed` |
| **CR-05** | Frozen identity protection for existing engines | Adding Antigravity (`IDENTITY = "antigravity/1"`) must never alter `tests/test_identity.py` fingerprints or `tests/data/runtime_golden.json` cache keys for `codex`, `claude-plan`, or `claude-code`. | `tests/test_identity.py`, `tests/test_runtime_golden.py` |

### C. Citation Integrity & Source Coverage (`CI-01`–`CI-05`)

| ID | Scenario | Expected Behavior & Evidence Checks | Executable Test Mapping |
|---|---|---|---|
| **CI-01** | Hallucinated segment ID (`s9999`) | Rejected with `analysis.ResultRejected` (`code == "rejected"`), no note directory published, `run.json` records `state == "rejected"`. | `test_invalid_note_citations_and_spans_are_rejected[*-invalid_unknown_segment]` |
| **CI-02** | Walkthrough citation outside declared `span` | Rejected with `ResultRejected`; no partial bundle published. | `test_invalid_note_citations_and_spans_are_rejected[*-invalid_ref_outside_span]` |
| **CI-03** | Overlapping or out-of-order Walkthrough spans | Rejected with `ResultRejected`; no partial bundle published. | `test_invalid_note_citations_and_spans_are_rejected[*-invalid_overlapping_spans]` |
| **CI-04** | Duplicate segment refs in one item | Rejected with `ResultRejected`; no partial bundle published. | `test_invalid_note_citations_and_spans_are_rejected[*-invalid_duplicate_refs]` |
| **CI-05** | Invalid section/kind rules & wrong `source_id` | Invalid `Check` kind (`source_claim` instead of `open_question`), wrong `source_id`, or malformed schema is rejected (`state == "rejected"`); no partial bundle published. | `test_invalid_note_citations_and_spans_are_rejected[*-invalid_check_kind]`, `test_wrong_source_id_candidate_is_rejected` |

### D. Batch Analysis, Policy, Stop/Resume & Fresh Consent (`BA-01`–`BA-06`)

| ID | Scenario | Expected Behavior & Evidence Checks | Executable Test Mapping |
|---|---|---|---|
| **BA-01** | Review and unauthorized run send nothing | `batch.review()` inspects workspace read-only with **0** provider calls; `batch.run(..., authorized=False)` raises `Failure` with **0** calls. | `test_batch_review_and_unauthorized_run_make_zero_calls` |
| **BA-02** | Mixed batch with `Policy.MISSING` default | Batch containing `[exact cached, already noted by another engine, oversized, missing A, missing B]` classifies them `cached`, `has_note` (skipped), `excluded (too_large)`, and sends only `[missing A, missing B]` sequentially (never in parallel; `MAX_ITEMS = 20`). | `test_batch_missing_policy_mixed_items_and_sequential_execution` |
| **BA-03** | `Policy.CURRENT` runs without overwriting | Under `Policy.CURRENT`, a source already noted by engine A is sent to engine B and stored under a distinct key; engine A's bundle bytes remain intact. | `test_batch_current_policy_preserves_other_engine_note` |
| **BA-04** | Quota stop, zero retry, and fresh-consent resume | Quota exhaustion on item 2 pauses batch immediately (`BatchState.PAUSED`, `code == "quota_exhausted"`), makes **1** call for item 2 (0 retries, 0 fallback), keeps item 1's note, leaves item 3 `pending`. Resuming requires fresh `review_again()` + `authorized=True`; default resume skips failed item 2 unless `retry=True`; stale revision fails closed with **0** calls. | `test_batch_quota_stop_no_retry_and_fresh_consent_resume` |
| **BA-05** | Repeated unusable results stop (`MAX_REJECTED = 2`) | Two consecutive invalid-citation / unusable-result failures fail those two items and pause the batch (`code == "repeated"`), leaving later items untouched (`pending`). | `test_batch_stops_after_two_consecutive_unusable_results` |
| **BA-06** | Mid-run cancel & workspace lock exclusion | `Control.now()` cancels in-flight task, kills child process group, leaves no partial note, pauses batch (`code == "user"`). Active `.runtime.lock` blocks concurrent analysis with `ErrorCode.BUSY` and **0** provider calls. | `test_batch_mid_run_cancel_and_workspace_lock_exclusion` |

### E. Ask: Grounded Synthesis, Citation Validation, Injection & Freshness (`AK-01`–`AK-07`)

| ID | Scenario | Expected Behavior & Evidence Checks | Executable Test Mapping |
|---|---|---|---|
| **AK-01** | Exact approved evidence packet & single call | `answers.pack()` numbers approved passages `E1..En` in order with exact text, kind (`learning note` vs `transcript, no note`), and SHA-256 fingerprints; `answers.ask()` sends byte-identical JSON once through `adapter.call()` with zero retries. | `test_ask_grounded_synthesis_and_exact_payload` |
| **AK-02** | Grounded conflict, inference, gaps & disclosure | Valid answer preserves `status`, `summary`, `points` (`sources` / `inference` / `conflict`), two-sided `conflicts`, and `gaps`; `answers.DISCLOSURE` explicitly states reference existence does not verify semantic truth. | `test_ask_grounded_synthesis_and_exact_payload` |
| **AK-03** | Invalid/hallucinated Ask citations quarantined | Unknown cite (`E99`), uncited `sources` claim, and single-source `conflict` claim are quarantined in `answer.unverified` (never presented as verified); schema-breaking payloads raise `InvalidAnswer` and keep nothing. | `test_ask_unverified_citations_and_invalid_schema` |
| **AK-04** | Prompt injection & Markdown link flattening | Untrusted transcript containing injection text is sent strictly as stdin JSON; post-hoc tool events trigger `ErrorCode.TOOL_USE_DETECTED` (nothing kept); Markdown links in returned prose are flattened by `answers.plain()`. | `test_ask_injection_tool_rejection_and_markdown_flattening` |
| **AK-05** | Local reopen (zero calls) & freshness drift | Saved answers reopen via `answers.read()` with **0** provider calls even without an engine on `PATH`. `answers.freshness()` reports `CURRENT`, `CHANGED` (after newer note or text mutation), and `MISSING` (after source removal) without silently relinking. | `test_ask_saved_reopen_zero_calls_and_freshness_drift` |
| **AK-06** | Ask isolation from Library, batch & estimates | Saved Ask answers never appear as notes in `batch.candidates()`, and Ask run records (`task: "ask"`) are excluded from note bundles and `batch.past_usage()` (verified end-to-end after XIA-102 merge). | `test_ask_does_not_pollute_library_or_batch_candidates` |
| **AK-07** | Ask evidence/request budget boundary | Exceeding `evidence.Budget` or `runtime.REQUEST_LIMIT` / `ARGUMENT_LIMIT` fails closed before starting any subprocess, with zero shortening. | `test_ask_and_task_size_limits_fail_closed` |

### F. Provider Failures, Auth/Billing Ambiguity, Quota & Diagnostics (`PF-01`–`PF-08`)

> [!NOTE]
> **Aligned with revised XIA-110 contract (2026-12-22):**
> - Official `agy login --status` emits **plain text** (`Signed in as ... (Google OAuth).`), not structured auth JSON, and does **not** report plan tier (`Free`/`Plus`/`Pro`/`Ultra`). Exact Pro vs. Ultra identification is **not** required (and Ultra must never be inferred from login alone).
> - Non-inference billing readiness combines plain-text `agy login --status` (confirming Google OAuth, rejecting API-key mode) with `agy usage --json` (`v1.5.22+`, confirming consumer Gemini quota buckets without inferring Ultra).
> - **Ambiguous billing routes must still fail closed (`ErrorCode.AUTH_MISMATCH`, 0 model calls):** signed-out state, configured Gemini API key (`modelProvider: "gemini"`), GCP PAYG / Vertex / Enterprise / missing consumer quota buckets, unrecognized Workspace/billing ambiguity, or unparseable status/usage output.

| ID | Scenario | Expected Behavior & Evidence Checks | Executable Test Mapping |
|---|---|---|---|
| **PF-01** | Missing executable | Fails closed with `ErrorCode.EXECUTABLE_MISSING` and **0** model calls. | `test_provider_preflight_failures_send_zero_calls` |
| **PF-02** | Outdated runtime version | Fails closed with `ErrorCode.RUNTIME_OUTDATED` and **0** model calls (Antigravity minimum per XIA-110: `1.6.1`). | `test_provider_preflight_failures_send_zero_calls` |
| **PF-03** | Login & billing ambiguity (plain-text & usage checks) | Signed-out state, API-key-only auth, missing/ambiguous consumer quota or non-personal/enterprise billing route, or malformed status output fails closed with `ErrorCode.AUTH_MISMATCH` and **0** model calls. Exact Pro vs. Ultra tier is not required; ambiguous routes always fail closed. | `test_provider_preflight_failures_send_zero_calls`, `test_login_and_billing_ambiguity_blocks_dispatch` |
| **PF-04** | Quota exhaustion (`QUOTA_EXHAUSTED`) | Classified as `ErrorCode.QUOTA_EXHAUSTED`, executes **1** call (0 retries by KnowQuarry, 0 silent fallback/model switch), records private `run.json`. | `test_provider_runtime_failures_never_retry_or_fallback` |
| **PF-05** | Provider error / malformed / non-object / empty / non-success exit-0 / model mismatch | Classified as `PROVIDER_ERROR`, `PROCESS_FAILED`, or `INVALID_RESPONSE` (including Antigravity non-`SUCCESS` status or `SUCCESS` with non-empty `error` even on exit `0`, missing/mismatched `init` agent/model, flat/unwrapped event shapes, unknown events/step types, or `num_turns != 1` session-shape mismatch — noting `num_turns` counts user turns only and is NOT containment evidence), executes at most **1** call, publishes nothing, preserves prior notes. | `test_provider_runtime_failures_never_retry_or_fallback`, `tests/test_antigravity.py` |
| **PF-06** | Post-execution tool-use rejection (defense-in-depth only) | Any emitted tool-execution event (`step_type == "tool"` / `subagent` / `tool_name` / `tool_info` / `subagent_info` or an invalid `init.tools` list or an entry in the deny hook's log on Antigravity; `TOOL_ITEMS` on Codex) raises `ErrorCode.TOOL_USE_DETECTED`, rejects output even if JSON also appeared, publishes nothing, executes at most **1** call, and on Antigravity immediately pauses any active batch on `TOOL_USE_DETECTED` or `PROVIDER_ERROR`. *(Note: at `1c41a07`, `INVALID_RESPONSE` from malformed/truncated/flat `init` or empty/duplicate-result streams and `OUTPUT_LIMIT` still allow subsequent batch items to run; closing that gap is tracked in XIA-120 L2.)* **Does NOT substitute for preventive isolation (`IS-01`–`IS-05`).** | `test_provider_runtime_failures_never_retry_or_fallback`, `test_ask_injection_tool_rejection_and_markdown_flattening`, `tests/test_antigravity.py` |
| **PF-07** | Timeout & cancellation | Kills process group (`start_new_session=True`, `SIGKILL`), raises `ErrorCode.TIMEOUT` / `ErrorCode.CANCELLED`, executes at most **1** call, publishes nothing. | `test_timeout_and_cancel_terminate_cleanly_once` |
| **PF-08** | Diagnostics redaction | Emails (`person@example.com`) and account/org UUIDs printed on stderr are scrubbed to `[EMAIL]` / `[ID]` before writing `.knowquarry/<provider>/run-*/stderr.txt`. | `test_stderr_redacts_account_details_on_failure` |

### G. Preventive Isolation & Subprocess Safety Criteria (`IS-01`–`IS-06`)

> [!WARNING]
> **Post-execution tool detection (`PF-06` / `TOOL_USE_DETECTED`) MUST NOT be treated as preventive isolation.** Rejecting output after an uncovered tool, global hook, or MCP server has already executed cannot undo network exfiltration, file access, subagent spawns, or scheduled cron jobs.

| ID | Safety Criterion | What Must Be Verified (Beyond Fake Providers) | Verification Method & Current XIA-110 Gate Status |
|---|---|---|---|
| **IS-01** | **Preventive tool containment** | Official CLI must prevent execution of **all** built-in tools—including tools outside the 6 `permissions.deny` namespaces (`search_web`, `invoke_subagent`/`define_subagent`/`send_message`/`swarm`, `schedule`, `generate_image`, `run_workflow`)—before execution, and prevent multi-turn soft-denial retry loops (`--tools ""` / `--max-turns 1` or verified equivalent). | **Real CLI / Stage 0A + Stage 0B gates via standalone [`stage0_harness.py`](stage0_harness.py) in a disposable VM (not satisfiable by `FakeAgy`).** `init.tools` is no evidence (ADR 0009, 2026-12-29); this rests on the requests captured in Stage 0C, a hook that denies every tool, and the adversarial synthetic sentinel (`evals/antigravity/fixtures/stage0_adversarial_sentinel.txt`); **Partly shown on `agy 1.6.4`:** signed out, with a fake local server, the model was offered only `manage_task`, and KnowQuarry's hook blocked `run_command` (`stage0c-005`, `stage0c-006`). With a real model, two calls reported no tool step (`stage0b-004`). **Not proven:** which tools a real model is offered, and that the hook, which fails open, blocks its calls. |
| **IS-02** | **Global hooks containment** | Global hooks (`~/.gemini/config/hooks.json` and plugin hooks: `SessionStart`, `PreInvocation`, `PostInvocation`, `Stop`) must not execute during KnowQuarry headless tasks. | **Real CLI / XIA-110 + XIA-112 gate.** **Observed on `agy 1.6.4`:** in KnowQuarry's separate home, the user's test hooks stayed silent, although they had run in the control turn (`stage0b-004`). |
| **IS-03** | **MCP server startup isolation** | Global and plugin MCP servers (`~/.gemini/config/mcp_config.json`) must be prevented from launching at CLI startup, not merely denied at tool-call time. | **Real CLI / XIA-110 + XIA-112 gate.** **Observed on `agy 1.6.4`:** in KnowQuarry's separate home, the user's test MCP server didn't start, although it had started in the control turn (`stage0b-004`). |
| **IS-04** | **Global customization, rules, skills, plugins & settings precedence** | Global rules (`AGENTS.md`, `GEMINI.md`, `config/rules/*.md`), user skills, installed plugins, and user `settings.json` must not alter prompt behavior or override KnowQuarry's transient `--settings` (including verified nested-object replace vs. merge precedence for `permissions` and `useG1Credits`). | **Real CLI / XIA-110 + XIA-112 gate.** **Partly shown on `agy 1.6.4`:** in KnowQuarry's separate home, answers showed no trace of the user's test rule and skill, although the control turn did (`stage0b-004`). The home doesn't contain the user's `settings.json`. **Not proven:** the merge rules of `--settings`, and that `useG1Credits: false` overrides the account's overage setting. |
| **IS-05** | **Session persistence & disk exposure** | Untrusted transcripts and Ask packets should not be persisted into `~/.gemini/antigravity-cli/brain/<id>/`, Agent View, or `conversations list`; if no `--no-session-persistence` flag exists, persistence and any best-effort cleanup limitations must be explicitly approved and disclosed. | **Real CLI / XIA-110 + XIA-112 gate.** **Not met on `agy 1.6.4`:** conversations are saved in KnowQuarry's separate home (`stage0b-004` saw 5 new entries). The maintainer accepted this for personal use on 2026-12-25, and KnowQuarry says so before sending. |
| **IS-06** | **Subprocess-group termination & env/cwd hygiene** | Child process launches in a private `0o700` temp `work/` directory with zero unrelated/user files (empty for Codex/Claude; allowlisted private `0o600` `.agents/agents/knowquarry-no-tools.md` only for Antigravity) and minimal allowlisted env (stripping `OPENAI_API_KEY`, `CODEX_API_KEY`, `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `GEMINI_*`, `GOOGLE_*`, `AGY_ADC_AUTH`), and timeout/cancel/output-limit terminates the entire process group (`start_new_session=True`, `SIGKILL`) with **zero** surviving grandchild processes. | **Executable offline test:** `test_subprocess_group_kills_grandchild_and_keeps_isolated_env_and_cwd` (passing across Codex, Claude Code, and Antigravity `FakeAgy`) **plus** real-CLI verification in XIA-112. |

---

## 4. Telemetry, Diagnostics & Isolated-HOME Regression Gate

1. **Unavailable metrics are `None` (`null` in JSON), never `0`.** Missing token counts, reasoning tokens, zero-turn error usage, and subscription costs must stay `None`—never coerced to `0` and never converted into fake API price estimates.
2. **Wall time is measured locally** (`local_wall_ms` via `monotonic()` in `runtime.record_run`).
3. **No secret or account leakage.** Raw credentials never enter `run.json` or `stderr.txt`; emails and account IDs are redacted by `runtime.without_account_details`.
4. **CLI-internal caveats documented, not hidden.** Any unverified CLI-internal retry, background self-update, or account-level `useG1Credits` overage behavior must be documented in the ADR and pre-consent wording (and fails closed if unverified paid routing cannot be ruled out).
5. **Complete isolated-`HOME` regression gate (required during XIA-112 integration):** Run the **entire** offline test suite in **one complete, unsplit pass** under a fresh, empty temporary `HOME` directory (e.g., `HOME=$(mktemp -d) .venv/bin/pytest`), ensuring zero `stat()` attempts against the maintainer's real home or personal workspace (`~/KnowledgeBase/KnowQuarry`, `~/.config/knowquarry`) and 0 failures.

---

## 5. Handoff to XIA-109, XIA-111 & XIA-112 (Frozen XIA-110 Interface)

`tests/test_antigravity_acceptance.py` accesses providers strictly through `EngineHarness`:
- `provider`: `"codex"`, `"claude-plan"`, and (in XIA-109 / XIA-112) `"antigravity"`
- `model` / `effort`: exact pinned slug (`gemini-4-neon` + `medium` → CLI slug `gemini-4-neon-medium` per XIA-110 discovery)
- `set_answer()` / `set_failure()` / `sent_calls()` / `last_stdin()` / `last_work_empty()` / `all_call_envs()`

### XIA-110 Frozen Values & Remaining Integration Gates

| Slot | Frozen Value (XIA-110, 2026-12-22) | Remaining Gate |
|---|---|---|
| Engine key, module, identity | `"antigravity"`, `src/knowquarry/antigravity.py`, `IDENTITY = "antigravity/1"`, `UNAVAILABLE` fail-closed constant | XIA-109 |
| Binary & minimum version | `agy`, `MINIMUM_VERSION = (1, 6, 1)` | XIA-109 |
| Auth & billing check | Plain-text `agy login --status` (Google OAuth, not API key) + `agy usage --json` consumer quota buckets; Pro vs. Ultra not required; fail closed on any ambiguous/non-consumer route | XIA-109 / XIA-112 |
| Model catalog & default | Dynamically discovered first-party Gemini models from `agy models` (excluding Orchestrator & 3p); preferred `gemini-4-neon` at `medium` (`gemini-4-neon-medium`) | XIA-109 / XIA-111 |
| Preventive isolation (`IS-01`–`IS-05`) | **NO-GO for real dispatch** under `agy 1.6.1–1.6.2` | Upstream `agy` flags (Option A) or explicit maintainer risk-acceptance amendment + targeted real-CLI checks (Option B) before clearing `UNAVAILABLE` |
| Shared-test coordination | Canonical fake double is `tests/fake_antigravity.py` (`FakeAgy`, XIA-109); XIA-112 wired `"antigravity"` into `tests/test_antigravity_acceptance.py` (`ENGINES`), reconciled `tests/test_identity.py` (`"antigravity/1"`), and verified one complete isolated-`HOME` offline regression suite | Offline integration complete; real-CLI gates (`IS-01`–`IS-05`) open |
