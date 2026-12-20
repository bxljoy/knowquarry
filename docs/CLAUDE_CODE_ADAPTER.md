# Claude Code

**KnowQuarry can't run Claude Code at the moment.** v0.2.0 to v0.3.0 could run it with an
Anthropic API key. That mode was removed after v0.3.0. It is planned to return for use with
the user's own Claude plan, which needs a written answer from Anthropic and the
maintainer's approval first. See [ADR 0005](adr/0005-runtime-authentication.md).

## What happens with earlier settings

Nothing starts Claude Code, not even to read its version, and no Anthropic credential is
read. KnowQuarry doesn't change the user's Claude Code, its sign-in or any environment variable.

| Where | Result |
|---|---|
| Setup | Shown as not available. A saved choice stays selected until the user changes it |
| Dashboard and `doctor` | Explain why the engine isn't ready |
| **Analyze with AI** and new batches | Explain it. Nothing can be sent |
| A paused batch | Can be read and discarded. Notes that already exist can be recorded |
| `analyze --provider claude-code` | Exits with status 2 and an explanation |

## Existing notes and runs

Notes, caches and the run records in `.knowquarry/claude-code/` are kept and stay readable.
`IDENTITY` in [`claude_code.py`](../src/knowquarry/claude_code.py) is part of those notes' cache keys. It is the adapter file's
hash in v0.2.0 to v0.3.0 and must not change. It stands for the API-key mode only, so
another sign-in mode needs its own value.

Recorded costs are Claude Code's own client-side estimates. A failed run can contain
`stderr.txt` with provider output. Treat it as private.

## Kept for a later sign-in mode

`claude_code.py` still holds the parts that don't depend on the sign-in: the request limits
(no tools, MCP servers, saved session or second turn), the checks of an answer, and these
controls, which need Claude Code 2.1.285 or later.

| Behavior | Control |
|---|---|
| Repeating a failed request, 10 times by default | `CLAUDE_CODE_MAX_RETRIES=0` |
| Asking again for a malformed answer, 4 times by default | `MAX_STRUCTURED_OUTPUT_RETRIES=1` |
| Asking again after a plain-text answer | `--max-turns 1` |
| Repeating an interrupted stream without streaming | `CLAUDE_CODE_DISABLE_NONSTREAMING_FALLBACK=1` |
| Repeating a flagged request on an older model | `CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK=1` |
| Changing model when one is not available | `CLAUDE_CODE_DISABLE_MODEL_ACCESS_FALLBACK=1` |

A later mode must add its own sign-in check, isolation from the user's settings, and a rule
that stops before sending if API billing is possible.

If an exact model was requested and Claude Code reports another one, the answer is refused.
Aliases such as `opus` name no exact model, so they are not checked.

Measured on 2026-12-20 with Claude Code 2.1.353, a local fake API and a fake key, with
other network access blocked. Limits that remain:

- **Some rejected requests are still repeated on the same model,** and no documented
  setting prevents it. Claude Code sent a request refused with HTTP 400 four times, one
  refused with 404 twice, and one stopped by a safety check twice.
- **The model check relies on Claude Code's own report.** When the fake API answered as a
  different model, Claude Code still reported the requested one. A successful result
  without a model report is accepted, and its model is recorded as unknown.
- Limits reported without a distinct HTTP status are recognized by their wording. An
  unfamiliar wording counts as `provider_error`, which also stops a batch.
- An organization's managed settings can still change Claude Code's behavior.

[Claude Code noninteractive docs](https://code.claude.com/docs/en/headless) · [Claude Code CLI flags](https://code.claude.com/docs/en/cli-reference)
