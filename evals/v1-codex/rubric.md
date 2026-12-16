# V1 Codex evaluation rubric

This rubric applies to every Codex run on the AI Engineer development source. It codifies the rules used for [run-001](run-001/report.md), which follow the [Phase 2 protocol](../phase2/protocol.md). Later runs are scored with the same common rubric. New measures are reported separately and never mixed into the common scores.

## Fixed inputs

The same transcript (`segments_sha256 fc0fb121…`), profile (`ai-engineering`, `profile_sha256 67a41365…`), runtime (Codex CLI with ChatGPT login), requested model, execution settings and the eight-concept reference list A1–A8 from the Phase 2 protocol. Record anything that differs, such as the CLI version.

## Common rubric (scored for every run)

| Measure | Rule |
|---|---|
| Core concept coverage | A1–A8. A concept scores only when the note explicitly states every required point. Paraphrase is judged by meaning, anywhere in the note. Record the unit that covers it or the reason it fails. |
| Source faithfulness | Every `source_claim` item is rated supported, mixed (some detail weak, imprecise or added) or unsupported against the transcript. List each mixed or unsupported unit with segment IDs. |
| Citation validity | Mechanical: every reference resolves to an existing segment and lies inside its walkthrough span. Reported as occurrences resolved / total and distinct IDs. Validity does **not** mean the citation supports the text. |
| Citation faithfulness | Semantic, judged per item: do the cited segments support the item (`source_claim`), or locate the source material it builds on (other kinds)? Rated supported, partial or unsupported. This is item-level, not per occurrence. |
| Explanation depth | Qualitative. Does the note explain why something happens or matters, follow a reasoning chain from observation to conclusion, and work through at least one mechanism? Cite the units. |
| Learning usefulness | Qualitative judgement by the evaluator. Would a reader at the profile's level understand and be able to apply the material? This is not a measured learning outcome. |
| Segment coverage | Diagnostic only: the validator's covered/total and uncovered IDs. It measures declared walkthrough spans. It is **not** semantic or concept coverage. |
| Output length | Whitespace-delimited words in item text, excluding generated labels and links. |
| Token consumption | Input, cached input, output and reasoning tokens, as reported by the CLI. |
| Execution duration | Local wall time from the run record. |

Longer output or more citations do not count as higher quality on their own.

## Additional measures (Iteration 001 and later, reported separately)

- **Attribution:** are definitions and explanations that go beyond the transcript labelled `background`? Are untested premises labelled `assumption`? Count mislabelled units.
- **Caption caveat:** when `caption_type` is `auto`, does the note acknowledge possible transcription errors in names and specialised terms, without inventing corrections?
- **Learning objectives:** does the Overview state what the reader should be able to do afterwards?
- **Worked explanation:** is at least one present, where the source supports it? Check off its elements: problem or observation, mechanism, reasoning chain, concrete example, limitations, practical implications.

## Disclosure required in every report

- The evaluator, and whether variant identities were visible.
- That model output varies between runs, and a single generation cannot separate a prompt change from sampling variance.
- That this is a single-source comparison.
- That no change may be credited with a specific improvement without a controlled, repeated comparison.
