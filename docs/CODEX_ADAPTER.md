# Codex adapter review

The V1 Codex adapter adds an opt-in single-source analysis path through the official Codex CLI. It is used only when chosen. A successful result is published through the existing note validation and archive code. See [ADR 0005](adr/0005-runtime-authentication.md) for the authentication decision.

## Login modes

- **ChatGPT (default).** Sign in once yourself with `codex login` and choose ChatGPT. The run uses your plan's usage limits and takes no USD budget.
  - KnowQuarry passes only the `CODEX_HOME` path (your `CODEX_HOME`, or `~/.codex`) and never opens anything inside it.
  - Before any transcript is sent, it runs `codex login status` and fails closed with `auth_mismatch` unless the CLI reports a ChatGPT login. The status output is never stored.
  - `OPENAI_API_KEY` and `CODEX_API_KEY` are removed from the child environment, and `forced_login_method="chatgpt"` is set, so the run cannot switch to API billing.
  - On Plus and Pro, OpenAI may let eligible requests use ChatGPT credits you already hold after the plan limit. KnowQuarry cannot see or turn this off.
- **API key (optional).** Add `--auth api-key --allow-paid-api` and set `CODEX_API_KEY`.
  - The run uses a throwaway `CODEX_HOME` and `forced_login_method="api"`.
  - Usage is billed at API rates. Codex has no budget flag, so set a spend limit in your OpenAI project.

The app offers ChatGPT mode only. API-key mode is available from the command line.

ChatGPT mode is for runs you start yourself. OpenAI recommends API keys for programmatic and CI/CD workflows, so a future scheduler must not use ChatGPT mode by default.

## Request boundary

- The CLI requires `--provider codex`, explicit `--allow-remote` and `--model`. `--max-budget-usd` is rejected.
- Each task gets its own temporary working, home and temp directories. The child sees a minimal environment: the system PATH plus the executable's own directory, so an npm-installed launcher can find Node.
- The prompt argument carries the trusted instructions, skill and profile. The request context travels on stdin, which Codex appends as a `<stdin>` block. It holds the source ID, the caption metadata (`language`, `caption_type`) and the segments. Title and origin are not sent.
- Flags: `exec --json --ephemeral --skip-git-repo-check --ignore-user-config --ignore-rules --sandbox read-only --cd <tmp> --output-schema <tmp> --output-last-message <tmp>`. `--ignore-user-config` keeps your own `config.toml`, MCP servers and profiles out of the run.
- **Tool use.** Codex has no flag that disables tools. The read-only sandbox is designed to block writes and network access for commands, but the model could still read local files. The adapter rejects any run whose event stream shows a command execution, file change, web search or MCP call (`tool_use_detected`), and publishes nothing. This guard runs after the fact. It is weaker than Claude Code's `--tools ""`.
- **Schema.** The output schema lists every field as required, as strict structured output expects. Walkthrough `span` is nullable, and a null span is removed before the note validator runs.
- **Limits.** The wall-time timeout defaults to 600 s, maximum 1,800 s. On timeout the whole process group is killed. stdout is capped at 1,000,000 bytes. Failed runs are never retried automatically.

## Run records

Each uncached attempt writes `.knowquarry/codex/run-*/run.json` in the workspace, readable only by you. It records:
- source, analysis key, provider, login mode and billing class (`chatgpt_plan` or `api`);
- requested model and CLI version (`codex --version`);
- final state, exit code and local wall time;
- for an answer that KnowQuarry rejected (state `rejected`), the check that failed, in `reason`. It holds only fixed words, positions and counts. The rejected answer itself isn't kept;
- the token usage the event stream reports, summed over `turn.completed` events, and the number of turns.

`cost_usd` is always `null`: the CLI reports no cost, and KnowQuarry never estimates one. A provider error message is kept, capped at 500 characters with any API key, email address and account or organization ID removed. Names have no recognizable form and can remain. A usage or rate limit fails with `quota_exhausted`. The exact wording of OpenAI's limit errors is not documented, so other errors are reported as `process_failed` or `provider_error` with that message. Failed runs keep up to 8 KiB of redacted stderr in `stderr.txt`.

## Offline evidence

`tests/test_codex.py` puts a fake `codex` first on PATH and points `CODEX_HOME` at a temporary directory, so no test can reach your real login or log you out. The tests cover:
- ChatGPT mode: login check before exec, removal of `OPENAI_API_KEY` and `CODEX_API_KEY`, the exact command line, stdin delivery and temporary-directory cleanup;
- refusing to run when the login is an API key or missing;
- API-key mode: an explicit opt-in and a throwaway home;
- budget and consent rules, the workspace lock and a missing executable;
- quota exhaustion without retry, tool-use rejection, timeout with process-group cleanup, process failure, missing output and key redaction.

Run the suite from the installed package with `python -m pytest -q tests/test_codex.py`. No live model call was made.

## Review gate before the first live run

Install the official Codex CLI, sign in with `codex login` using ChatGPT, and confirm `codex login status`. Choose the model from the installed CLI. Approve the source before any transcript is sent. The invocation shape is:

```sh
knowquarry analyze 'local:YOUR_SOURCE_HASH' --profile ai-engineering \
  --provider codex --allow-remote --model YOUR_APPROVED_MODEL --timeout 600
```

The first live run should check that the CLI accepts the flags and schema, the exact `login status` wording, whether `forced_login_method` is honoured from `-c`, and what a limit error looks like.

[Codex authentication](https://developers.openai.com/codex/auth) · [Non-interactive mode](https://developers.openai.com/codex/noninteractive)
