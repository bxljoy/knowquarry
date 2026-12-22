# Antigravity Runtime Acceptance & Evaluation Package (XIA-108)

This directory holds the provider-neutral offline acceptance plan (43 scenarios), staged live evaluation protocol, and streamlined cross-engine learning-note comparison design for adding Google Antigravity (`agy` CLI) as a third native subscription engine under [XIA-107](https://linear.app/xiaoleibao/issue/XIA-107).

## Scope, Boundaries & Conformance Status

- **Independent deliverable ([XIA-108](https://linear.app/xiaoleibao/issue/XIA-108)):** Offline acceptance matrix, reproducible synthetic fixtures, provider-neutral acceptance tests, staged live verification protocol, and Codex vs. Claude Code vs. Gemini comparison protocol.
- **No production runtime or UI edits:** Nothing in `src/knowquarry/`, shared ADRs, `CHANGELOG.md`, `README.md`, or existing adapter/UI test files is modified by this branch.
- **Baseline vs. Antigravity conformance (XIA-112 integration):**
  - The executable tests in `tests/test_antigravity_acceptance.py` now run across **Codex (`FakeCodex`), Claude Code (`FakeClaude`), and Antigravity (`FakeAgy` from canonical `tests/fake_antigravity.py`)**, passing all **38 / 38** offline scenarios (with `antigravity.UNAVAILABLE` unlocked only inside the test harness and a dedicated test verifying the real fail-closed `UNAVAILABLE` gate stays active).
  - **Fake-provider tests alone do NOT establish real CLI isolation.** Preventive isolation criteria (`IS-01`–`IS-05`: uncovered built-in tools, global hooks, MCP startup, global customizations/settings precedence, session persistence) remain **0 / 5 NOT RUN / BLOCKED** on real `agy` per [XIA-110](https://linear.app/xiaoleibao/issue/XIA-110) / [ADR 0009](../../docs/adr/0009-antigravity-cli-runtime.md) and cannot be satisfied by `FakeAgy` or post-execution tool detection (`TOOL_USE_DETECTED`) alone.
- **No live inference or personal workspace access:** Zero real model calls and zero reads/writes against any personal KnowQuarry library or `~/.config/knowquarry` were performed.

## Deliverables and File Ownership

| File | Purpose | Owner |
|---|---|---|
| `evals/antigravity/README.md` | Package index, ownership map, isolated-HOME run guide, and handoff instructions | XIA-108 |
| `evals/antigravity/acceptance-plan.md` | 43-scenario offline acceptance & preventive safety matrix (`SA`, `CR`, `CI`, `BA`, `AK`, `PF`, `IS`) aligned with XIA-110 | XIA-108 |
| `evals/antigravity/live-protocol.md` | Staged live acceptance protocol (Stages 0–3, approval manifests, stop rules, isolated-HOME gate) | XIA-108 |
| `evals/antigravity/engine-comparison.md` | Streamlined automated + independent-model-review protocol comparing Codex, Claude Code, and Gemini notes (human spot-check optional; no timed exam) | XIA-108 |
| `evals/antigravity/scorecard-template.json` | Machine-readable scoring & telemetry schema (`unknown != 0`) | XIA-108 |
| `tests/fixtures/antigravity/*` | Self-authored, SHA-256-pinned synthetic transcripts and expected note/Ask payloads | XIA-108 |
| `tests/test_antigravity_acceptance.py` | Executable provider-neutral offline acceptance suite (currently Codex + Claude Code baseline) | XIA-108 |

## Running the Offline Suite (Isolated `HOME` Required for Full Regression)

```sh
UV_OFFLINE=1 uv sync --locked --python 3.12

# Acceptance suite alone (Codex + Claude Code baseline)
.venv/bin/pytest tests/test_antigravity_acceptance.py

# Complete single-pass regression under an isolated empty HOME (required during XIA-112 integration)
ISOLATED_HOME=$(mktemp -d)
HOME="$ISOLATED_HOME" uv run --offline --no-sync python -m pytest -q
rm -rf "$ISOLATED_HOME"

# Lint & formatting
.venv/bin/ruff check src tests
.venv/bin/ruff format --check src tests
```

## Handoff & File-Ownership Coordination (XIA-109, XIA-111, XIA-112)

1. **XIA-110 (CLI Feasibility — frozen 2026-12-22):** Froze `"antigravity"` / `IDENTITY = "antigravity/1"` / `MINIMUM_VERSION = (1, 6, 1)` / plain-text `agy login --status` + `agy usage --json` / dynamically discovered `gemini-4-neon-medium`, and recorded **NO-GO for real dispatch** pending Option A (upstream isolation flags) or Option B (explicit maintainer risk-acceptance amendment).
2. **XIA-109 (Antigravity Adapter):** Owns `src/knowquarry/antigravity.py`, canonical `tests/fake_antigravity.py` (`FakeAgy`), and adapter unit tests (`tests/test_antigravity.py`).
3. **XIA-111 (Engine UX):** Owns TUI/settings/setup integration and 60×20 / 90×34 layout tests against the frozen interface; leaves `evals/antigravity/` and `tests/test_antigravity_acceptance.py` untouched.
4. **XIA-112 (Integration & Independent Review):** Coordinates shared-test wiring (`ENGINES` in `tests/test_antigravity_acceptance.py` adding `"antigravity"`, `CONTRACTS` in `tests/test_identity.py` adding `"antigravity/1"`), executes **one complete regression pass under an isolated `HOME`**, verifies preventive isolation gates (`IS-01`–`IS-05`) per Option A or approved Option B, and presents Stage 1 disclosure for separate maintainer approval before any live call.
