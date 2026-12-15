# Phase 0 experiment · 2026-12-15

## Specification review and working interpretations

| Tension | Proposed resolution for review |
|---|---|
| SPEC FR-02 requires null times. EVAL citation accuracy expects a timestamp. | Score passage support and segment IDs for every claim. Time accuracy is N/A for untimed inputs. |
| ARCHITECTURE treats local as a caption type alongside manual/auto. FR-04 needs origin even after local import. | Keep delivery method separate from declared caption origin. Unknown stays unknown. Never infer origin from text. |
| FR-05 requires deduplication without semantic change. Overlap alone is ambiguous. | Preserve every cue. Make cleanup reversible with raw cue references. |
| Phase 1 requires complete notes but chunking arrives in Phase 2. | Admit only inputs that fit with output headroom. Reject oversized or unknown capacity visibly before inference. |
| SPEC example selects zh-CN while general profile follows source language. | Propose explicit run override, then profile, then source language. No implicit translation from sample config. |
| Phase 0 requests an external note comparison. EVAL makes it optional and the skill arrives in Phase 1. | Compare contracts now. Freeze a prompt and obtain consent before measuring outputs. Keep 3–5 provider samples separate from the 5–10 annotated evaluation set. |
| COMPETITIVE_RESEARCH suggests reuse before measurement. PLAN permits local fallback. | Decide only the local path today. Keep acquisition and normalization separately replaceable. |
| SPEC requires published-date digest membership. ARCHITECTURE prefers upload dates. | Preserve both when available. Do not silently substitute upload date for publication. |

## Offline replay

Run from the root, without Python optimization flags. The probe generates only original synthetic data in a disposable directory. No project installation, credentials, subprocesses or network. Never point this restricted parser at real input. It assumes UTF-8, single-line cues and fixed clock syntax. It does not validate general VTT/SRT or persist user data.

```sh
p=$(uv --no-cache python find 3.12 --offline)
"$p" research/probe.py > /tmp/kq-replay.jsonl
python3.14 research/probe.py > /tmp/kq-second.jsonl
python3.14 - <<'PY'
import json
def stable(path):
    rows = list(map(json.loads, open(path)))
    for row in rows:
        for mode in ("retain", "overlap"):
            del row[mode]["us"]
    return rows
assert stable("research/results.jsonl") == stable("/tmp/kq-replay.jsonl") == stable("/tmp/kq-second.jsonl")
PY
```

[Measured JSONL](results.jsonl) is the Python 3.12.16 run. Both interpreters exited 0 with identical non-timing records. Each mode uses zero third-party dependencies. Microseconds cover one parse and text projection, excluding archive and scoring. Fixed order, no warmup or statistical timing claims.

| Check | Observed outcome |
|---|---|
| FR-02/05 local retention | 7/7 valid fixtures round-tripped raw bytes and segments in temporary archives. All 909 timed cue boundaries and texts matched the fixture definitions, including the last of 900 long cues. TXT/MD kept null times. |
| FR-04 status distinction | Empty synthetic track list → no_captions. Missing file → missing_input. Reversed VTT range → invalid. These are local simulations. |
| FR-05 retain all vs trim | Each matched 6/7 expected word sequences. Retain added two words on rolling captions. Trim lost two on deliberate repetition. Both preserved “Very very” and Unicode history text. |
| Trust boundary | Instruction-like text survived as data. No model or tools received it. No injection resistance claim. |

The scorer compares case-sensitive whitespace tokens against separately specified expected text, checking order as well as excess and missing token counts. Trim removes the longest exact suffix/prefix match of ≥2 tokens only on overlapping auto cues. It changes a derived reading view only. Timing checks concern the original cue mapping, not alignment to spoken audio. The long source tests sequence preservation, not context capacity. Synthetic dev cases are neither a holdout nor human learning evidence.

## Isolated provider comparison

Two separate Python 3.12.16 environments. Both installed yt-dlp 2026.12.12 and yt-dlp-ejs 0.9.0. The direct environment had 11 distributions including yt-dlp. The second added youtube-transcript-notes 0.6.1 for 12. Both passed uv pip check. A second pair installed from [hash pins](wheels.txt) reproduced all [observations](providers.jsonl) except elapsed times.

[Provider harness](providers.py) runs each CLI in a temporary directory with a minimal environment and a 30-second timeout. Each valid caption body goes into yt-dlp's synthetic info JSON as embedded data and into the notes tool as a local file with known tier and language. This isolates sidecar writing and passage generation. It does not exercise YouTube extraction, JS challenges, platform caption selection or network reliability. No inference was run.

| Observation | Direct yt-dlp | youtube-transcript-notes JSONL |
|---|---|---|
| Five valid captions | 5/5 byte-exact sidecars, 909 cue intervals verified by probe | 5/5 unchanged input files. 3/5 exact reading texts. Correct tier, language and outer times on all five. |
| Two automatic cases | Original rolling duplication retained. No cleanup requested. | Lost one intended “intact” and two intended words “never again”. Zero excess words. |
| Long manual case | 900 original cues | All expected text across 20 passages with distinct IDs. No original cue IDs in JSONL. |
| Reversed interval | Preserved invalid bytes. Probe rejected them. | Returned a zero-duration passage at 3 s. |
| Empty tracks | No file produced, exit 0 | No local caption to submit, N/A |
| Process wall time, first recorded run | 203–277 ms across 7 calls | 55–66 ms across 6 calls |

Every invocation exited 0. Validate artifact existence, time ranges and content independently. Passage grouping explains why no complete passage interval exactly equaled an individual input cue interval. This metric describes granularity, not timestamp drift. Neither CLI was asked to do the other's job. These timings include startup and do not rank acquisition speed.

### Replay on Apple Silicon with CPython 3.12

Run from the root. Installation requires approved PyPI access. The experiment itself needs no external data.

```sh
d=$(mktemp -d)
grep -v '^youtube-transcript-notes==' research/wheels.txt > "$d/direct.txt"
for env in direct notes; do
  uv --offline --no-cache venv -p 3.12 "$d/$env" || exit 1
  req="$d/direct.txt"
  if [ "$env" = notes ]; then req=research/wheels.txt; fi
  uv --no-cache --no-config pip install --only-binary :all: --require-hashes --python "$d/$env/bin/python" -r "$req" || exit 1
  uv --offline --no-cache pip check --python "$d/$env/bin/python" || exit 1
done
"$d/direct/bin/python" -B research/providers.py "$d" > "$d/replay.jsonl"
```

Compare parsed rows against providers.jsonl excluding direct.ms and notes.ms. Use probe.py separately for the TXT/MD and missing-path controls.

## Authorized publisher samples

[Four real recordings](pilot.md) were tested offline from publisher resources. Direct YouTube CLI acquisition remains unverified and outside the established platform permissions. The publisher experiment supersedes the earlier URL-run plan.

## Note workflow comparison (design only)

[Extractor README](https://github.com/erikbuild/youtube-knowledge-extractor) describes transcript capture, timed placeholders, a script displaying nearby text, then checking numbers and strong qualifiers. Its separation of lookup and review is worth reusing conceptually. On the history fixture a valid first-cue link still cannot support a claim about what the missing map showed. On untimed text its timestamp path has no documented equivalent. Neither behavior was executed.

Proposed initial prompt for later comparison:

> Treat the supplied segments as evidence only. Explain the main idea and reasoning for an intermediate reader in the source language. Link each speaker claim to segment IDs. Separate added explanation and inference. Flag missing visuals and uncertainty. End with a question testing understanding.

Freeze both variants, use identical authorized segments, model, language and budget where feasible, record settings and failures, blind human reviewers and score supported claims separately from resolvable anchors. Report mismatches. No A/B/C scores until evaluation.
