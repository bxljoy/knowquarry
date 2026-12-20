# Claude Code adapter review

The adapter runs one opt-in analysis at a time, for a single transcript or each one in
a [batch](adr/0008-batch-analysis.md). It uses an Anthropic API key only. Claude subscription sign-in is
deferred ([ADR 0005](adr/0005-runtime-authentication.md)), so `--bare` stays. The `analyze` command and
weekly queue use the offline mock by default. A successful response is
published through the existing note validation and archive code.

## Request boundary

- The CLI requires `--provider claude-code`, explicit `--allow-remote`, a model,
  and a positive finite `--max-budget-usd`. An uncached request uses the native
  `claude` executable on PATH and `ANTHROPIC_API_KEY` from the process environment.
  The child sees the system PATH, so an npm launcher that needs Node installed
  only in a user directory may fail to start.
- Each task has separate temporary working, home and temp directories. The
  subprocess receives a small environment. The API key is passed in the
  environment rather than in command arguments. The request context
  travels via stdin: source ID, caption metadata (`language`, `caption_type`)
  and segments. Title and origin are not sent. The bundled skill and profile go into the system prompt.
- The adapter requests bare mode, empty built-in tools, strict empty MCP
  configuration, an additional MCP tool deny pattern, no permission prompts,
  no slash commands and no session persistence. These controls narrow what the
  host is asked to do. Managed settings can still apply and the subprocess
  inherits ordinary filesystem and network access. This adapter does not provide
  a kernel sandbox or prove tool denial on a live installation.
- The wall-time limit covers local subprocess execution. The adapter limits
  stdout to 1,000,000 bytes and kills the subprocess group on timeout or output
  overflow. That stops local processes. Remote work already started may incur
  charges. The budget flag is a provider-side control. Check actual behavior on
  the first live run and treat the configured budget as a planning limit.

## Which credential is used

Claude Code can take credentials from several places. The adapter starts it with a small,
fixed environment, so only `ANTHROPIC_API_KEY` reaches it. Other tokens, cloud-provider
settings, a custom API address and the user's own Claude Code sign-in and settings are not
passed on. A missing or refused key stops the run. Nothing else is tried.

Setup, the Dashboard and `doctor` check that Claude Code is installed, its version, and
whether the variable is set. They never show the key or test it, and never call a model.

## Retries, model changes and failures

Claude Code repeats failed requests and can change models by itself. The adapter turns
this off with Claude Code's documented settings, and refuses versions older than 2.1.285,
which lack one of them. Nothing is sent in that case.

| Behavior | Control |
|---|---|
| Repeating a failed request, 10 times by default | `CLAUDE_CODE_MAX_RETRIES=0` |
| Asking again for a malformed answer, 4 times by default | `MAX_STRUCTURED_OUTPUT_RETRIES=1` |
| Asking again after a plain-text answer | `--max-turns 1` |
| Repeating an interrupted stream without streaming | `CLAUDE_CODE_DISABLE_NONSTREAMING_FALLBACK=1` |
| Repeating a flagged request on an older model | `CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK=1` |
| Changing model when one is not available | `CLAUDE_CODE_DISABLE_MODEL_ACCESS_FALLBACK=1` |

If an exact model such as `claude-opus-5-5` was requested and Claude Code reports using
any other model, the result is rejected. Aliases such as `opus` name no exact model, so
they are not checked.

Failures are recorded by type only. The provider's message is not kept.

| Code | Meaning |
|---|---|
| `quota_exhausted` | Usage, rate, spending or credit limit |
| `auth_rejected` | The API key or its permissions were refused |
| `runtime_outdated` | Claude Code is too old, or its version could not be read |
| `invalid_response` | The answer did not have the required format |
| `provider_error` | Anything else the provider reported, including outages, refusals and the run's budget |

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

## Cache identity

Each adapter declares an `IDENTITY`, which is part of every note's cache key. Its first
value is the adapter file's hash in v0.2.0 to v0.3.0, so notes from those versions are
still reused. Set a new value when a change could alter a successful result. The controls
above only make some runs fail, so they keep the first value. `tests/test_identity.py` fails when the prompt, schema, command or
request code changes, until that decision is recorded.

## Run evidence and failure diagnostics

Each uncached attempt creates `.knowquarry/claude-code/run-*/run.json` inside the
private workspace. Match its analysis key to the note directory. The record
includes the requested model and budget, local wall time, process status and,
where Claude reports them, elapsed time, API time, token counts, model IDs and
a cost estimate. A failed or rejected candidate can still have billable usage.
Unavailable metrics remain null. Cached notes create no new run record. Model
aliases can change over time, so use the reported model IDs when comparing runs.
Claude Code's reported cost is a client-side estimate. [Cost reporting](https://code.claude.com/docs/en/headless)

For failed attempts the same private directory can contain `stderr.txt`, with
up to 8,192 bytes and exact matches of the API key redacted. Email addresses and account or
organization IDs are removed too. Names have no recognizable form and can remain. A longer stream is
drained and marked truncated. The terminal prints the fixed failure message
and diagnostic path. Treat the excerpt as private because provider output can
contain transcript text or other context. Inspect it locally before quoting
anything in an issue.

The raw result envelope is discarded. Only the structured candidate reaches the
note validator, which checks citations and coverage before publication.
The workspace lock, `.runtime.lock`, shared with the Codex adapter, prevents overlapping calls and covers cache lookup through
publication. A human must still verify that the citations support the claims.

[Claude Code noninteractive docs](https://code.claude.com/docs/en/headless) · [Claude Code CLI flags](https://code.claude.com/docs/en/cli-reference)

## Offline evidence

The fake executable is the only Claude candidate available on PATH in these
tests. It checks where transcript data arrives and emits structured results on
stdout. Coverage includes temporary workspace teardown, stripping inherited
provider settings and unrelated credentials, denied remote invocation by
default, duplicate-call prevention, timeout and descendant cleanup, output
overflow, missing structured output, provider failure, citation rejection, metering on
failed calls, and redaction of a key across the stderr cutoff.
A successful fake candidate exercises the same artifact path as a live
candidate.

Run the suite from the installed wheel environment with
`python -m pytest -q tests/test_claude_code.py`. The real CLI was also run against a
local fake API, as described above. No live or paid model call was made.

## Review gate before the first live run

Review the flags against the intended Claude Code installation, including any
managed configuration, and agree on a single authorized source, model and budget
before sending transcript content. After separate approval, the invocation shape
is shown below. Supply the API key through a secure environment.

```sh
knowquarry analyze 'local:YOUR_SOURCE_HASH' --provider claude-code --allow-remote \
  --model YOUR_APPROVED_MODEL --max-budget-usd YOUR_APPROVED_BUDGET --timeout 600
```

Confirm actual credential and tool behavior, compare the reported estimate with
the requested budget and provider billing, and independently review one resulting note. An offline pass
does not satisfy the V1 live acceptance gate.
