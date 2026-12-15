# KnowQuarry

Local transcript study notes, Phase 1. Python 3.11+ with no runtime dependencies. The CLI preserves the source and checks notes against its segment IDs. The default mock gives an extractive preview. Substantive study guides currently require a locally prepared candidate.

## Local walkthrough

From this checkout with the installed virtual environment, or after installing the package with `python -m pip install .` in a fresh virtual environment, run the following in an activated environment.

```sh
source .venv/bin/activate
work=$(mktemp -d)
knowquarry --workspace "$work" doctor
printf 'A price rose.\n\nWhat happened to the quantity sold?\n' > "$work/demo.txt"
result=$(knowquarry --workspace "$work" import "$work/demo.txt" --title "A market puzzle")
id=$(printf '%s' "$result" | python -c 'import json,sys; print(json.load(sys.stdin)["source_id"])')
knowquarry --workspace "$work" analyze "$id" --profile general
```

The last command returns a directory containing learning-notes.md, analysis.json, manifest.json, validation.json and checksums.json. Open the Markdown links in a viewer supporting local files and HTML anchors. For ordinary use, omit `--workspace` throughout to use ~/KnowledgeBase/KnowQuarry. Keep that directory private and outside Git.

### Import and analysis boundaries

- Use local UTF-8 TXT or Markdown paragraphs, simple WebVTT or SRT cues, or JSON with a segments array of startMs, endMs, text and optional unique string id. Times are integer milliseconds. Untimed paragraphs have null bounds. Timed text retains overlaps, repeated words, multiline text and speaker labels. Raw cue references default to one-based positions. The parser supports a conservative subset of caption syntax, without rendering styles, regions or inline timing.
- Supply optional `--title`, `--origin`, `--language` and `--caption-type auto|manual|unknown`. Origin is descriptive only. Titles never determine paths. A repeat import with conflicting metadata fails. The ID is local: plus the original SHA-256. Files are read-only by convention, published by directory rename and verified on reuse. Hashes detect accidental changes, with no protection against a malicious local user replacing all files.
- Analyze with `--profile general` or `--profile ai-engineering`. Profiles are JSON-compatible YAML. The [portable skill](skills/deep-learning/SKILL.md) and [candidate contract](skills/deep-learning/contract.md) ship in the wheel. The mock reads the request on stdin and returns up to three excerpts. It never uses an external model.
- To validate an existing structured draft use `knowquarry analyze "$id" --profile general --candidate /path/to/candidate.json` in the same workspace. Change the profile to match the draft. Check items use open_question. An answer must use another kind. The profile records the intended audience. The validator cannot establish which instructions an external author actually followed.
- Import limit is 2,000,000 bytes. Serialized request and candidate limits are each 512,000 bytes. Oversized requests fail before launching the mock. Default timeout is 10 seconds, configurable up to 120 with `--timeout`. The local CLI runs without implicit chunking, online ingestion, scheduling, paid calls or background processes.
- A successful command can return partial coverage. Read validation.json for missing sections and uncovered IDs. Complete coverage requires all sections and contiguous declared spans, with valid references. Claims still need semantic review. Errors exit 2. Use a trusted workspace with a single writer.

## Local weekly workflow

Import sources, load a publication-date catalog with `discover`, and run the mock
queue with `run`. Use `status`, `retry`, and `digest` to review the results.
The [Phase 3 walkthrough](docs/PHASE_3.md) provides a self-contained synthetic example.

## Development

Run `uv sync --locked --no-editable --python 3.12` to install the test environment.
Run `uv run --no-sync python -m pytest -q`, `uv run --no-sync ruff check src tests`
and `uv run --no-sync ruff format --check src tests`. The [CI job](.github/workflows/local.yml)
uses the same lockfile and runs synthetic tests without provider credentials.
[Dependabot](.github/dependabot.yml) opens weekly PRs for Python and GitHub Actions updates.

See [review status](STATUS.md), [Phase 1 evidence](docs/PHASE_1.md) and [source policy](THIRD_PARTY_NOTICES.md).

## License

KnowQuarry is available under the [MIT License](LICENSE).
See [Third-party notices](THIRD_PARTY_NOTICES.md) for the separate terms and
attribution that apply to external materials.
