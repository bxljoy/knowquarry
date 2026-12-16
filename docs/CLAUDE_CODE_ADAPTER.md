# Claude Code adapter review

The V1 adapter adds an opt-in single-source analysis path. The default CLI and
weekly queue continue to use the offline mock. A successful response is
published through the existing note validation and archive code.

## Request boundary

- The CLI requires `--provider claude-code`, explicit `--allow-remote`, a model,
  and a positive finite `--max-budget-usd`. An uncached request uses the native
  `claude` executable on PATH and `ANTHROPIC_API_KEY` from the process environment.
- Each task has separate temporary working, home and temp directories. The
  subprocess receives a small environment. The API key is passed in the
  environment rather than in command arguments. Archived source ID and segments
  travel via stdin. The bundled skill and profile go into the system prompt.
- The adapter requests bare mode, empty built-in tools, strict empty MCP
  configuration, an additional MCP tool deny pattern, no permission prompts,
  no slash commands and no session persistence. These controls narrow what the
  host is asked to do. Managed settings can still apply and the subprocess
  inherits ordinary filesystem and network access. This adapter does not provide
  a kernel sandbox or prove tool denial on a live installation.
- The wall-time limit covers local subprocess execution. The adapter limits
  stdout to 1,000,000 bytes and kills the subprocess group on timeout or output
  overflow. That stops local processes. Remote work already started may incur
  charges. The budget is passed to the CLI and its actual enforcement is part of
  live review.
- Provider stderr and the raw result envelope are discarded. Typed failure
  codes cover consent, options, executable and credential checks, runtime
  errors, timeouts and malformed responses. Only `structured_output` is
  submitted to the note validator. Citation existence and coverage are checked
  before publishing. A human must still verify that the citations support the
  claims.
- The analysis manifest records the requested model, budget and adapter hash.
  Identical requests reuse the validated local result. A workspace lock covers
  lookup, invocation and publication so overlapping commands cannot both start
  a paid call for the same workspace. Model aliases and provider settings can
  change independently. The adapter does not currently record usage or cost.

[Claude Code noninteractive docs](https://code.claude.com/docs/en/headless) · [Claude Code CLI flags](https://code.claude.com/docs/en/cli-reference)

## Offline evidence

The fake executable is the only Claude candidate available on PATH in these
tests. It checks where transcript data arrives and emits structured results on
stdout. Coverage includes temporary workspace teardown, stripping inherited
provider settings and unrelated credentials, denied remote invocation by
default, duplicate-call prevention, timeout and descendant cleanup, output
overflow, missing structured output, provider failure, and citation rejection.
A successful fake candidate exercises the same artifact path as a live
candidate.

Run the suite from the installed wheel environment with
`python -m pytest -q tests/test_claude_code.py`. The real CLI was inspected
with `--help` and `--version` only. No live or paid model call was made.

## Review gate before the first live run

Review the flags against the intended Claude Code installation, including any
managed configuration, and agree on a single authorized source, model and budget
before sending transcript content. After separate approval, the invocation shape
is shown below. Supply the API key through a secure environment.

```sh
knowquarry analyze 'local:YOUR_SOURCE_HASH' --provider claude-code --allow-remote \
  --model YOUR_APPROVED_MODEL --max-budget-usd YOUR_APPROVED_BUDGET --timeout 120
```

Confirm actual credential and tool behavior, record usage and elapsed time where
available, and independently review one resulting note. A fake-executable pass
does not satisfy the V1 live acceptance gate.
