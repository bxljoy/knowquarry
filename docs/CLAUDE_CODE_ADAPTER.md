# Claude Code adapter

KnowQuarry runs the user's installed, unmodified Claude Code with their own Claude Pro or
Max plan. Anthropic has not reviewed or endorsed this use. [ADR 0005](adr/0005-runtime-authentication.md)
records the decision and the open question about its terms.

| Engine | Module | State |
|---|---|---|
| `claude-plan` | [`claude_plan.py`](../src/knowquarry/claude_plan.py) | The Claude plan mode |
| `claude-code` | [`claude_code.py`](../src/knowquarry/claude_code.py) | The API-key mode of v0.2.0 to v0.3.0. Removed. Holds the parts both modes share |

Setup, the Dashboard and `doctor` ask Claude Code for its version and sign-in, which makes
no model call. From the command line:

```sh
knowquarry analyze SOURCE_ID --provider claude-plan --model claude-opus-5-5 --allow-remote
```

## Check it with your own plan

This sends one short, made-up transcript. It shows the sign-in, model, effort and possible
usage credits first, and sends nothing until you type `send`.

```sh
uv run python tests/live_claude_plan.py
```

## Try it offline

This opens the real app with a fake `claude`, temporary settings and two sample transcripts.
It uses no account, network or model, and deletes everything when you quit.

```sh
uv run python tests/demo_claude_plan.py
```

Claude Code starts signed out, and the second analysis reaches a usage limit once. Codex
appears as not installed, because only the fake is on PATH.

## Before every run

1. The version must be 2.1.285 or later, so that automatic retries and model changes can be turned off.
2. `claude auth status --json` must report a claude.ai sign-in, Anthropic as the provider,
   and the plan `pro` or `max`. Everything else stops with `auth_mismatch` before sending.
   The report also contains an email address and organization. Only one word, such as `pro`,
   is kept.
3. The model must be an exact name such as `claude-opus-5-5`. The provider default, aliases
   and Fable models are refused.

The environment is built from nothing: the home folder and user name that Claude Code needs
to find its own sign-in, `CLAUDE_CONFIG_DIR` if set, a temporary folder and the controls
below. API keys, tokens, other addresses and cloud providers are never passed. KnowQuarry
doesn't open Claude Code's files or the keychain.

## Isolation

Bare mode, used before, ignores a plan sign-in. These options replace it:

| Option | Effect |
|---|---|
| `--restricted`, `--setting-sources ""` | Ignore user, project and local settings files |
| `--safe-mode` | No hooks, memory files, skills, plugins or custom agents |
| `--tools ""`, `--strict-mcp-config`, empty `--mcp-config` | No tools or MCP servers |
| `--no-session-persistence`, empty working folder | No saved conversation, nothing to read |
| `--max-turns 1` | A plain-text answer is not asked for again |

| Behavior | Control |
|---|---|
| Repeating a failed request, 10 times by default | `CLAUDE_CODE_MAX_RETRIES=0` |
| Asking again for a malformed answer, 4 times by default | `MAX_STRUCTURED_OUTPUT_RETRIES=1` |
| Repeating an interrupted stream without streaming | `CLAUDE_CODE_DISABLE_NONSTREAMING_FALLBACK=1` |
| Repeating a flagged request on an older model | `CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK=1` |
| Changing model when one is not available | `CLAUDE_CODE_DISABLE_MODEL_ACCESS_FALLBACK=1` |

## What was measured

On 2026-12-20, with the real Claude Code 2.1.353, a local fake API and a fake key. Other
network access was blocked, and no real sign-in was used.

- A home folder with hooks, a memory file, a skill, an MCP server, another model and another
  API address had no effect. Claude Code sent one request, to the intended address, with the
  requested model and effort. The transcript was not written to the home folder.
- `--safe-mode` alone was not enough: it still followed the address in the settings file.
- Limits (429), overload (529), refused sign-in (401, 403), a lost connection and a
  plain-text answer each led to one request.
- `claude auth status` reported an API key in the environment, in a settings file or from a
  key helper as such, not as a plan.

## Limits that remain

- **The measurements used a fake API key,** because a plan sign-in must not be sent to a fake
  server. The maintainer's check with a
  real plan passed on 2026-12-20.
- **Some rejected requests are repeated on the same model,** and no documented setting
  prevents it: HTTP 400 four times, 404 twice, and a safety refusal twice.
- **Usage credits** may be used after the plan limit if they are turned on in the Claude account.
- The sign-in is checked just before the run, by a separate command. A change in between is not noticed.
- Claude Code adds its own context to a request, such as the operating system, the temporary
  folder and the date. It also keeps its usual housekeeping files in its own folder.
- An organization's managed settings still apply and can change Claude Code's behavior.
- Anthropic plans to make bare mode the default for `claude -p`. That would make plan
  sign-in fail, without falling back to an API key.
- The model check relies on Claude Code's own report. Limits without a distinct HTTP status
  are recognized by their wording; an unfamiliar one counts as `provider_error`, which also
  stops a batch.

## The removed API-key mode

| Where | Result |
|---|---|
| Setup | Listed only if it was saved. It stays selected, with an explanation, until the user changes it |
| Dashboard, **Analyze with AI**, new batches | Explain it. Nothing can be sent |
| A paused batch | Can be read and discarded. Notes that already exist can be recorded |
| `analyze --provider claude-code` | Exits with status 2 and an explanation |

Its notes, caches and run records in `.knowquarry/claude-code/` stay readable. `IDENTITY` in
`claude_code.py` is part of those notes' cache keys and must not change. It is the adapter
file's hash in v0.2.0 to v0.3.0. Notes made with a plan use their own identity,
`claude-plan/1`, so neither mode reuses the other's notes.

[Claude Code noninteractive docs](https://code.claude.com/docs/en/headless) · [Claude Code CLI flags](https://code.claude.com/docs/en/cli-reference) · [Authentication](https://code.claude.com/docs/en/authentication)
