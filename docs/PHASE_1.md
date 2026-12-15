# Local-first review · 2026-12-15

## Measured results

The two [Phase 0 publisher resources](../research/pilot.md) were already local. We imported AI Engineer's original short.json and MIT's original mit.vtt without a lossy intermediate conversion. Both matched Phase 0 hashes. Only the private workspace holds the inputs, notes and reports.

| Recording | Profile | Mock walkthrough | Candidate declared spans | Distinct cited IDs | Verified citation occurrences |
|---|---|---:|---:|---:|---:|
| Improving Agents Is a Data Mining Problem | ai-engineering | 3/94 | 94/94 | 42 | 66 |
| Applying Supply and Demand | general | 3/1,177 | 1,177/1,177 | 96 | 134 |

Codex prepared the two substantive drafts in the interactive session after reading the sources. The CLI accepted those as local JSON candidates. The mock previews are separate, partial and extractive. No paid inference or external runtime was invoked. No comparison of model performance is possible.

A separate verification checked each stored checksum, original bytes against the Phase 0 files, JSON cue IDs/text/times, VTT cue text, the targets of every Markdown reference and displayed start times against segments.json. All 200 guide references and six preview references resolved. Coverage is declared by each walkthrough's inclusive spans. A range can still omit important concepts. No human approval, faithfulness score or learning gain is inferred.

## Reproduction on the private workspace

From the repository root with .venv active. These commands reuse the archived drafts and verify the rendering. They do not regenerate the prose. The commands locate the original guides by prefix. Replaying a reformatted candidate creates a new run directory.

```sh
root="$HOME/KnowledgeBase/KnowQuarry"
a=53b4edc2855a224c807e6e2cdff85aef316919ad5e99a481b3aef7257d958789
m=29d9d904dee8a47841f6f0c11757c7aeb75b9ef6ae615b646b52406f0e716ac9
knowquarry analyze "local:$a" --profile ai-engineering
knowquarry analyze "local:$m"
knowquarry analyze "local:$a" --profile ai-engineering --candidate "$root/analyses/$a"/74e2bc8*/analysis.json
knowquarry analyze "local:$m" --candidate "$root/analyses/$m"/f25ec65*/analysis.json
```

Candidate keys include the submitted bytes. Reformatting otherwise identical JSON can produce another key. For a content replay use the canonical analysis.json file and compare rendered Markdown and validation reports. Imported source metadata must match. The original clean-install check reused the exact submitted JSON and reproduced all four result directories byte for byte, including manifests. Mock prefixes were dd18b12 and 39dd803.

## Checks and boundaries

- macOS arm64, CPython 3.12.16, Hatchling 1.33.0, pytest 9.2.0 and Ruff 0.17.7 from the local cache. Built with `python -m hatchling build -t wheel`. Installed the wheel into a second empty venv using offline uv and ran the CLI outside the checkout. All 16 tests passed against the wheel. Remote CI has not run.
- FR-02/05 tests cover timed and untimed files, Unicode, missing metadata, overlapping cues, reversed and malformed intervals, conflicting data and archive mutation. FR-06/11 checks include missing spans, false references, invalid schema, Markdown escaping and rendered anchors. FR-01/07/08 cover local readiness, timeout, size limits, path safety, repeat runs and disabled remote invocation.
- A whole-file hash is the source identity. The bounded JSON input is generic. Keep the two original files outside the project. Updating normalizers, editing metadata, live URLs, full WebVTT support and concurrent writers are outside this slice.
- The mock has an empty temporary working directory, isolated Python imports and a minimal environment. This tests the process boundary only. It cannot prove that a live provider would resist instruction injection. No remote tool permission or credential behavior was exercised.

## Human review still required

1. Read the AI guide through the check, then answer before reading the solution. Can you distinguish a lost instruction from a poor decision using the actual context at the failing step? Inspect s0024–s0026 and s0073–s0075. The compaction diagnosis is an illustrative application of the talk.
2. In the economics guide, work out why a 12-million-kilogram initial gap produces an 8-million increase in sales. Check s0135–s0166 and s0212–s0214. Consider whether the graph correction and model assumptions are clear.
3. For each note, flag an unsupported statement or missing explanation if found. Verify whether the distinction between source, explanation and inference helps you learn. Keep this review independent of the structural report.
