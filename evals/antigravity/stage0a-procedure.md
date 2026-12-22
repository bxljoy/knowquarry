# Antigravity Stage 0A — Non-Inference Diagnostic Procedure & Disclosure Manifest (XIA-118)

> [!WARNING]
> **Nothing in this document authorizes running real diagnostics or inference.**
> The Stage 0A / Stage 0B split is approved as a design. Running Stage 0A requires independent review GO on [`stage0a_diagnostics.py`](stage0a_diagnostics.py), all `PENDING` fields filled in from the disposable VM, and separate maintainer approval of the completed manifest. Stage 0B remains separately blocked.

## 1. Purpose

Observe what the unmodified official `agy` CLI actually reports for version, sign-in, quota/usage structure, and models inside an isolated disposable VM — with **0 model calls** — to answer one billing-route question for XIA-120: **does `agy usage --json` contain an active-plan field at a fixed path?**

Stage 0A says **nothing** about tool isolation, hooks, MCP servers, or Stage 0B eligibility.

## 2. Allowed Commands (Fixed Allowlist — No Turn Execution Path)

[`stage0a_diagnostics.py`](stage0a_diagnostics.py) enforces a fixed 4-command allowlist, at most **5 process starts** (`30 s` timeout each, `0` retries, `stdin=subprocess.DEVNULL` hardcoded), and contains **no code path** that can submit a prompt or start a model turn:

| # | Command | Runs | Purpose |
|---|---|---:|---|
| 1 | `agy --version` | 2 (first & last) | Exact version and mid-run update check |
| 2 | `agy --no-server login --status` | 1 | Sign-in type (`google_oauth`, `api_or_cloud`, `signed_out`, `unknown`) |
| 3 | `agy --no-server --settings <file> usage --json` | 1 | Redacted field paths/types, quota groups/buckets, fixed-list plan values |
| 4 | `agy --no-server --settings <file> models` | 1 | First-party Gemini model families (+ count of other lines) |

**Explicitly forbidden:** bare `agy`, `-p` in any form (including `-p "/usage"` or `-p "/credits"`), `--input-format`, `control_request`, prompts, `conversations`, `/credits`, canaries, hooks, MCP servers, or modifying account/credit settings.

## 3. Environment & Manifest Preconditions

- **Machine:** Clean disposable macOS VM with **no host shared folders**, clipboard sharing off, no personal files, and **no canaries, hooks, MCP servers, or pre-existing skills**. (A second macOS account on the host Mac is insufficient.) Note: `--i-confirm-disposable-vm` is an **operator attestation**, not automatic proof of VM or shared-folder isolation.
- **Manifest binding (`--manifest`):** `status` MUST be `"APPROVED"` (draft/unapproved manifests are refused). Every field (`approval_id`, `approver`, `approved_date`, `expected_git_sha`, `expected_tool_sha256`, `expected_adapter_sha256`, `expected_agy_version`, `expected_agy_path`, `expected_agy_sha256`, `expected_agy_target_sha256` whenever `agy` is a simple shell wrapper targeting a native binary — non-shell script launchers, PATH-dependent `exec`, and ambiguous/chained launchers are refused fail-closed, `expected_settings_bytes`, `expected_settings_sha256`, `model_calls_allowed: 0`, `process_starts_allowed: 5`) is checked before any process starts. Dirty git trees, missing/`PENDING` values, or hash mismatches stop with `INCOMPLETE` and `0` commands run.
- **Single-use approval (fixed path per `HOME` from `approval_id`):** `approval_id` is claimed atomically (`O_CREAT | O_EXCL`) at `~/.knowquarry-stage0a-approvals/<sha256(approval_id)>.json` before the first command starts so the same approval cannot be reused in that `$HOME` or bypassed by passing a different ledger path (per-`$HOME` scope: a different `$HOME` or second VM requires operator tracking).
- **Settings file:** Generated from `antigravity.transient_settings(None)` (`505 B`, SHA-256 `b2e1279c84cfee1b1253d25bc572e65cc66c62333c8b67e4f417aa3584d456f3` on `main` at `68c0da7`; `src/knowquarry/antigravity.py` SHA-256 `32279f281c38f68411fc7311fb16088e15383468080474e759e257f1563e9d4f`).
- **Gate:** `antigravity.UNAVAILABLE` stays active before and after execution.

## 4. Stop Conditions (`INCOMPLETE`, Zero Retries)

Stop immediately and write a redacted `INCOMPLETE` report if:
- Any manifest value, version, or binary/target SHA-256 differs (before or after any command).
- `agy` is signed out or configured for an API key / cloud project.
- Any command fails, times out (`> 30 s`), or returns unreadable/duplicate-key JSON.
- `usage --json` reports any non-zero OR missing `num_turns` / token counts.
- Any new entry appears in `~/.gemini/antigravity-cli/brain/` (only entry count is read).
- Any surviving direct or detached process started by the tool is detected.
- Operator cancels (`KeyboardInterrupt`).

## 5. Redaction & Honest Reporting

- **Never stored:** raw CLI output, email addresses, display names, account IDs, company domains, VM `$HOME` account paths (redacted to `~`), or arbitrary free-text values.
- **Usage keys & context:** structural context (`offer`, `quota_group`, `unknown_path`, `account_info`) is classified from original keys *before* redaction; any key not on the reviewed safe-name allowlist (including person names, company names, emails, UUIDs, numeric IDs) is replaced deterministically with `[name-1]`, `[name-2]`, …, and paths containing a replaced name are marked `unknown_path`.
- **Quota amounts/resets/credits:** JSON type only.
- **Quota groups & buckets:** known public names only (`Gemini Models`, `Claude and GPT models`; `gemini-5h`, `gemini-weekly`, `3p-5h`, `3p-weekly`), else `unrecognised`.
- **Candidate subscription fields (evidence collection only — NO billing verdict):** reports scalar AND object-valued candidate plan-like fields with redacted path, JSON type, value restricted to the fixed public list (`Free`, `Google AI Plus`, `Google AI Pro`, `Google AI Ultra`, `Team Standard`, `Team Premium`, `Gemini Enterprise`), `"object"` (with any nested fixed-list public values), or `"unrecognised"`, structural context (`account_info`, `quota_group`, `offer`, or `unknown_path`), `active_status: "not_established"`, and privacy-safe sibling/ancestor `status_indicators` (paths & types only, plus boolean value for boolean flags — never raw strings or timestamps). Stage 0A NEVER declares a candidate active or automatically proclaims an architectural limitation.
- **Outcomes:** Strictly `COLLECTED` (`exit 0`) or `INCOMPLETE` (`exit 2`) — **never `PASS`**. `COLLECTED` means only that the four approved diagnostics collected redacted evidence; it does **not** establish personal-plan eligibility, subscription tier, safe billing, or activation readiness. `login --status` exit 0 without literal `"Google OAuth"` records `unknown` and continues (only signed-out or API/cloud stops); failed, malformed, or incomplete `usage --json` (including nonzero/missing turn or token counts or non-empty `error`) returns `INCOMPLETE` with zero billing/evidence summary. Adapter billing classification is recorded for information only and does not affect `COLLECTED`.

## 6. Exact Commands (Run Only After Independent Review & Maintainer Approval)

```sh
# 1. Full clone in clean disposable VM (no host shared folders)
git clone <repo-url> /tmp/kq-stage0a-repo
cd /tmp/kq-stage0a-repo
git checkout <approved-commit-sha>
uv sync --locked --python 3.12

# 2. Generate DRAFT manifest template (0 CLI calls; fill in PENDING VM fields)
uv run --no-sync python evals/antigravity/stage0a_diagnostics.py draft-manifest

# 3. After maintainer sets status="APPROVED" and approves the completed manifest:
uv run --no-sync python evals/antigravity/stage0a_diagnostics.py run \
  --manifest /tmp/stage0a-approved-manifest.json \
  --report-dir /tmp/stage0a-report \
  --i-confirm-disposable-vm
```

Review `/tmp/stage0a-report/stage0a-report.md` and `stage0a-report.json` inside the VM before deciding whether to share them, then sign out (`agy logout`) and delete the VM.
