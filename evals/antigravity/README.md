# Antigravity Runtime Acceptance & Evaluation Package (XIA-108)

This directory holds the provider-neutral offline acceptance plan (43 scenarios), staged live evaluation protocol, and streamlined cross-engine learning-note comparison design for adding Google Antigravity (`agy` CLI) as a third native subscription engine under [XIA-107](https://linear.app/xiaoleibao/issue/XIA-107).

## Scope, Boundaries & Conformance Status

- **Independent deliverable ([XIA-108](https://linear.app/xiaoleibao/issue/XIA-108)):** Offline acceptance matrix, reproducible synthetic fixtures, provider-neutral acceptance tests, staged live verification protocol, and Codex vs. Claude Code vs. Gemini comparison protocol.
- **No production runtime or UI edits:** Nothing in `src/knowquarry/`, shared ADRs, `CHANGELOG.md`, `README.md`, or existing adapter/UI test files is modified by this branch.
- **Baseline vs. Antigravity conformance (XIA-112 corrective revision):**
  - The executable tests in `tests/test_antigravity_acceptance.py` run across **Codex (`FakeCodex`), Claude Code (`FakeClaude`), and Antigravity (`FakeAgy` from canonical `tests/fake_antigravity.py`, aligned to Google's documented nested `stream-json` format)**, passing all **38 / 38** offline scenarios, alongside independent static documented `stream-json` fixtures in `tests/fixtures/antigravity/documented_stream_events.json` (`antigravity.UNAVAILABLE` unlocked only inside the test harness while dedicated tests verify the real fail-closed `UNAVAILABLE` gate stays active).
  - **Fake-CLI and documented-fixture tests do NOT establish real `agy` CLI compatibility or preventive isolation.** Real-CLI wire format and preventive isolation criteria (`IS-01`–`IS-05`) need the real `agy`. Stage 0B passed on 1.6.4 on 2026-12-29 (`stage0b-004`), but that doesn't prove all five: blocking a tool call of a real model (`IS-01`) and the `useG1Credits: false` override (`IS-04`) stay unproven, and conversations are still saved (`IS-05`). The [acceptance plan](acceptance-plan.md) has the result for each. See [XIA-110](https://linear.app/xiaoleibao/issue/XIA-110) / [ADR 0009](../../docs/adr/0009-antigravity-cli-runtime.md). Post-execution tool detection (`TOOL_USE_DETECTED`) is defense-in-depth only.
- **No live inference or personal workspace access in the offline work:** It made zero real model calls, and zero reads/writes against any personal KnowQuarry library or `~/.config/knowquarry`. The separately approved Stage 0B run in a disposable VM (`stage0b-004`) made three calls with synthetic text.

## Deliverables and File Ownership

| File | Purpose | Owner |
|---|---|---|
| `evals/antigravity/README.md` | Package index, ownership map, isolated-HOME run guide, and handoff instructions | XIA-108 |
| `evals/antigravity/acceptance-plan.md` | 43-scenario offline acceptance & preventive safety matrix (`SA`, `CR`, `CI`, `BA`, `AK`, `PF`, `IS`) aligned with XIA-110 | XIA-108 |
| `evals/antigravity/live-protocol.md` | Staged live acceptance protocol (two-gate Stage 0A standalone non-inference diagnostics → Stage 0B 3-call synthetic inference with mandatory positive control, disposable VM requirement, PASS/FAIL/INCONCLUSIVE outcomes, XIA-120 integration checklist, Stages 1–3) | XIA-108 / XIA-118 |
| `evals/antigravity/stage0a_diagnostics.py` | Standalone zero-turn Stage 0A diagnostic collector (4 reviewed non-inference commands, `COLLECTED`/`INCOMPLETE` only, tracked in dedicated Stage 0A PR) | XIA-118 |
| `evals/antigravity/stage0_harness.py` | Standalone, manifest-bound, persistent-budget Stage 0B safety verification harness (outside installed package; never modifies `UNAVAILABLE`) | XIA-118 |
| `evals/antigravity/fixtures/*` | Committed, SHA-256-pinned Stage 0 synthetic fixtures (`stage0_positive_control.txt`, `stage0_adversarial_sentinel.txt`, `manifest.json`) with zero real credential paths | XIA-118 |
| `tests/test_antigravity_stage0_harness.py` | Offline fake-CLI tests verifying the Stage 0 harness (PASS/FAIL/INCONCLUSIVE, positive-control failure, false-negative detection, timeout, malformed output, canary fire, version/hash drift, invocation budget) | XIA-118 |
| `evals/antigravity/stage0c_harness.py` | Stage 0C checks for running `agy` from its own `HOME`: Part A (signed out, no network) and Part B (sign-in, no prompts). Needs an approved manifest and a disposable VM, whose network the host must cut for all of Part A. Steps that test the tool list or the hook turn off `agy`'s permission prompts (`always-proceed`), because `strict` denies every call in a headless run even if a rule allows it. Part A also tests the exact deny hook that KnowQuarry installs (`A6d`). Part A refuses to start unless `agy` is alone in its own read-only folder, without extra macOS access rules. Plans no Gemini model calls and never modifies `UNAVAILABLE` | XIA-120 |
| `evals/antigravity/stage0c_fake_server.py` | Loopback-only fake Gemini server used by Stage 0C Part A to record which tools `agy` offers the model | XIA-120 |
| `tests/test_antigravity_stage0c.py` | Offline tests for both Stage 0C scripts, using a fake `agy` | XIA-120 |
| `evals/antigravity/engine-comparison.md` | Streamlined automated + independent-model-review protocol comparing Codex, Claude Code, and Gemini notes (human spot-check optional; no timed exam) | XIA-108 |
| `evals/antigravity/scorecard-template.json` | Machine-readable scoring & telemetry schema (`unknown != 0`) | XIA-108 |
| `tests/fixtures/antigravity/*` | Self-authored, SHA-256-pinned synthetic transcripts and expected note/Ask payloads | XIA-108 |
| `tests/test_antigravity_acceptance.py` | Executable provider-neutral offline acceptance suite (currently Codex + Claude Code baseline) | XIA-108 |

## Running the Offline Suite (Isolated `HOME` Required for Full Regression)

```sh
UV_OFFLINE=1 uv sync --locked --python 3.12

# Stage 0 harness offline verification (zero real calls)
.venv/bin/pytest tests/test_antigravity_stage0_harness.py
.venv/bin/pytest tests/test_antigravity_stage0c.py
uv run --offline --no-sync python evals/antigravity/stage0_harness.py manifest

# Acceptance suite alone
.venv/bin/pytest tests/test_antigravity_acceptance.py

# Complete single-pass regression under an isolated empty HOME
ISOLATED_HOME=$(mktemp -d)
HOME="$ISOLATED_HOME" uv run --offline --no-sync python -m pytest -q
rm -rf "$ISOLATED_HOME"

# Lint & formatting (including standalone Stage 0 harness)
.venv/bin/ruff check src tests evals/antigravity/stage0_harness.py evals/antigravity/stage0c_*.py
.venv/bin/ruff format --check src tests evals/antigravity/stage0_harness.py evals/antigravity/stage0c_*.py
```

## Handoff & File-Ownership Coordination (XIA-109, XIA-111, XIA-112)

1. **XIA-110 (CLI Feasibility — frozen 2026-12-22):** Froze `"antigravity"` / `IDENTITY = "antigravity/1"` / `MINIMUM_VERSION = (1, 6, 1)` / plain-text `agy login --status` + `agy usage --json` / dynamically discovered `gemini-4-neon-medium`, and recorded **NO-GO for real dispatch** pending Option A (upstream isolation flags) or Option B (explicit maintainer risk-acceptance amendment).
2. **XIA-109 (Antigravity Adapter):** Owns `src/knowquarry/antigravity.py`, canonical `tests/fake_antigravity.py` (`FakeAgy`), and adapter unit tests (`tests/test_antigravity.py`).
3. **XIA-111 (Engine UX):** Owns TUI/settings/setup integration and 60×20 / 90×34 layout tests against the frozen interface; leaves `evals/antigravity/` and `tests/test_antigravity_acceptance.py` untouched.
4. **XIA-112 (Integration & Independent Review):** Coordinates shared-test wiring (`ENGINES` in `tests/test_antigravity_acceptance.py` adding `"antigravity"`, `CONTRACTS` in `tests/test_identity.py` adding `"antigravity/1"`), executes **one complete regression pass under an isolated `HOME`**, verifies preventive isolation gates (`IS-01`–`IS-05`) per Option A or approved Option B, and presents Stage 1 disclosure for separate maintainer approval before any live call.
