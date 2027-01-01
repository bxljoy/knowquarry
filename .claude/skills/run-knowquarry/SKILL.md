---
name: run-knowquarry
description: Build, run, start and drive KnowQuarry (Textual terminal app and CLI) in a safe sandbox. Use when asked to run or start the app, try a change in the real UI, take a screenshot of a screen, try the CLI, call internal code against a sample library, or run its tests.
---

KnowQuarry is a Textual TUI plus a CLI. Drive both with
`.claude/skills/run-knowquarry/driver.py`. It starts the real `.venv/bin/knowquarry` in a
pseudo-terminal (no tmux needed), sends keys and mouse clicks, and prints the screen or
saves it as a PNG.

**Never start plain `knowquarry` to try something.** It uses the person's own library and
signed-in `codex` / `claude`, so an analysis would send data and use their plan. The driver
replaces HOME, the config, API keys and PATH, and puts the fake engines from `tests/` first.

Run everything from the repository root.

## Setup

Needs `uv`. On Ubuntu also `sudo apt-get install -y fonts-dejavu-core`, for screenshots.

```bash
uv sync --locked --python 3.12
```

The install is editable: source changes need no rebuild.

## Run (agent path)

One command per line on stdin. It stops at the first failure, prints the screen and exits 1.
This opens the Library, analyzes a transcript with the fake Codex and shows the result:

```bash
uv run --script .claude/skills/run-knowquarry/driver.py tui <<'EOF'
wait Recent notes
gone Checking this computer
key l
wait Bread and heat
click Bread and heat
click Analyze with AI
wait Transcript text and caption metadata will be sent
click Send transcript
wait Open note
screen
shot library
key q
EOF
```

The sandbox path is printed first; PNGs go to its `shots/` folder. Look at them.

| command | what it does |
|---|---|
| `wait TEXT` / `gone TEXT` | wait up to 15 s until the text is / is not on screen |
| `key l` / `key tab tab enter` / `key ctrl+f` | press keys; also `escape`, `space`, arrows, `pageup`, `f3`, `shift+f3`… |
| `type TEXT` | type into the focused field |
| `click TEXT` / `click #2 TEXT` | left-click the first / second match on screen |
| `screen` / `shot NAME` | print the screen / save a PNG |
| `resize 60x20` | change the terminal size (start size: `tui --size 110x36`) |
| `sleep 1` / `exit 0` | wait / check that the app ended with this code (any other nonzero exit fails the run) |

Options go **before** `tui` or `run`:

- `--engine codex` (default), `claude-plan`, `none`, or `fresh` (no config or samples: opens the setup wizard).
- `--sandbox DIR`: default is `knowquarry-run` in the temp folder. Use separate ones for parallel runs.
- `--keep`: reuse that sandbox. Without it, the sandbox **and its screenshots** are deleted and made again. `--engine` has no effect with `--keep`.

Each sandbox has two imported transcripts; "The library waiting list" has a note, "Bread and heat" has none.

### CLI and internal code

`run` starts any program in the same sandbox. `python` is the project's `.venv`:

```bash
uv run --script .claude/skills/run-knowquarry/driver.py --sandbox /tmp/kq run knowquarry doctor
uv run --script .claude/skills/run-knowquarry/driver.py --sandbox /tmp/kq --keep run knowquarry search "arrival rate" --in transcripts
uv run --script .claude/skills/run-knowquarry/driver.py --sandbox /tmp/kq --keep run python -c 'from knowquarry import config; print(config.load())'
```

### Engine failures and answers

The fakes are in `codex/` and `claude/` in the sandbox. Change them, then use `--keep`:

```bash
echo quota > /tmp/kq/codex/mode   # `ok` is normal; others: signed-out, tool, no-output, list, slow
```

`codex/calls.jsonl` records what would have been sent (lines with `argv`). For **Ask → Answer
with AI** the default fake answer is rejected, so plan a valid one, with the mode back at `ok`. Delete it before analyzing
transcripts, because it is used for every request:

```bash
cat > /tmp/kq/codex/answer.json <<'EOF'
{"status": "answered",
 "summary": [{"text": "Each returned copy goes to the next reader.", "support": "sources", "cites": ["E1"]}],
 "points": [], "conflicts": [], "gaps": ["How long people wait."]}
EOF
uv run --script .claude/skills/run-knowquarry/driver.py --sandbox /tmp/kq --keep tui <<'EOF'
wait Recent notes
key a
wait Ask a question
type How do readers wait for copies?
key enter
wait 1 passage
click Answer with AI
wait Generate an answer?
gone Checking Codex
click Generate answer
wait Not covered by the evidence
shot answer
EOF
```

The fake Claude is set in `claude/state.json`; see `tests/fake_claude.py`.

## Run (human path)

`uv run --no-sync python tests/demo_claude_plan.py` opens the app in your own terminal with
temporary data and a fake Claude.

## Test

```bash
uv run --no-sync python -m pytest -q -n auto   # about 4 minutes, 3004 passed, 2 skipped
```

## Gotchas

- **Radio buttons look the same in `screen`**, selected or not (`▐●▌`): only the color differs. Use `shot`. The same goes for focus and the highlighted row.
- **Wait for checks to finish.** The dashboard, the wizard and both send dialogs first show "Checking…". Use `gone Checking` (without the "…", which comes later in the text) before you click Next or Send, or the click does nothing. To send a transcript, also `wait Transcript text and caption metadata will be sent`: its details load separately.
- **`click` takes the first match from the top**, also in the screen behind a dialog. Use longer text or `#2`.
- **Letters go to the focused field.** In Search and Ask the input has focus, so `key g` types a "g". Click the button instead.
- **The wizard has 7 steps, or 8 once an engine is chosen** (Model is added). Wait for the step's question, not its number.
- **`yt-dlp` and `uv` are "not found" on purpose**, so collecting from YouTube can't be tried here. The exception is a copy in `/usr/bin` or `/bin`: the driver warns, and the app can then use the real one. `open` is replaced too: it only writes to `opened.log` in the sandbox.
- The box at the top left of a PNG is a missing font glyph, not a bug.

## Troubleshooting

- **`No .venv. Run: uv sync …`**: a new worktree has no `.venv` of its own. Run Setup there.
- **`The interactive UI needs a terminal`** or only the usage text (exit 2): `run` has no terminal. Use `tui`, for example `tui setup`.
