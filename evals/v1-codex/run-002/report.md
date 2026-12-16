# V1 Codex run-002 · Learning Quality Iteration 001

The second live Codex run on the AI Engineer development source, after [Iteration 001](../README.md). It is scored with the [common rubric](../rubric.md) against the [run-001 baseline](../run-001/report.md). This is one generation per variant on one source, scored by the author of the changes. Read it as a direction check, not as evidence that any single change caused a difference.

## Run

| Field | run-001 | run-002 |
|---|---|---|
| Date (UTC) | 2026-12-16 16:11 | 2026-12-16 16:55 |
| KnowQuarry | `15f1192` | `5451d72` (Iteration 001) |
| Skill | `52cf0ca2…` | `ce99a304…`, contract v1 revision 2 |
| Request context | source ID, segments | adds `source.language: en` and `source.caption_type: auto` |
| Runtime and login | Codex CLI 0.169.0, ChatGPT | Same |
| Requested model | `gpt-6.2-sol` | Same. The model that actually ran is not reported |
| Settings | 600 s timeout, 1 attempt, no retries | Same |
| Transcript and profile | `segments_sha256 fc0fb121…`, ai-engineering v1 | Same |
| Outcome | Published, exit 0, 1 turn | Published, exit 0, 1 turn |

Preflight for run-002 repeated every run-001 check, with the same results: CLI 0.169.0, a ChatGPT login, `gpt-6.2-sol` listed, no API keys set. No tool use was detected.

## Common rubric

| Measure | run-001 | run-002 | Phase 2 guide (reference) |
|---|---|---|---|
| Core concepts A1–A8 | 7/8 (A2 missed) | **8/8** | 8/8 |
| Source claims supported / mixed / unsupported | 7 / 1 / 0 | **12 / 0 / 0** | 8 / 0 / 0 |
| Citation validity (resolved / occurrences; distinct) | 121/121; 67 | 170/170; 86 | 66/66; 42 |
| Citation faithfulness (items supported / partial / unsupported) | 14 / 2 / 0 | 23 / 1 / 0 | not assessed |
| Explanation depth | Good. One mechanism. Several reasons left implicit | Better. Explicit causal links, two mechanisms, a confounder named in Application | One deep diagnostic mechanism |
| Learning usefulness (evaluator judgement) | Good | Better for study, harder to skim | Good, concise |
| Segment coverage (diagnostic) | partial, 93/94 | complete, 94/94 | complete, 94/94 |
| Output words | 1,035 | **1,604 (+55%)** | 626 |
| Tokens in / out | 30,852 / 2,551 | 31,494 / 3,791 (+49% output) | not metered |
| Wall time | 56.0 s | 83.7 s (+49%) | not metered |

**Concepts.** A2 is now covered. Walkthrough 3 contrasts reading a code example's structure with predicting how prompts, tools, hooks and other agents interact at scale, and ties this to trading determinism for autonomy (s0017–s0021). The other seven concepts are covered again, in Walkthroughs 2, 4, 5, 6, 8, 10 and 11 and Mechanism 1.

**Faithfulness.** All 12 walkthrough source claims are supported. Run-001's mixed unit, the review output, now stays within what s0058–s0060 say. One partial item remains. Concepts 1 gives a reason for treating model, harness and task as one unit that the speaker doesn't give (s0065 states only the framing), yet it is labelled `explanation` rather than `inference`.

**Citations.** Validity is mechanical and says nothing about support. Every walkthrough citation I checked points to a segment that states the claim. Non-walkthrough items cite where their topic appears, as the contract asks.

**Segment coverage.** The fragment `s0027` is now folded into the span s0022–s0027, as revision 2 asks. No item or citation was added for it. Complete segment coverage still says nothing about whether the concepts were understood.

## Additional measures (Iteration 001, reported separately)

| Measure | run-001 | run-002 |
|---|---|---|
| Attribution | Definitions beyond the source labelled `explanation`; `background` did not yet exist | Definitions labelled `background` (Concepts 2). One borderline label: Concepts 1 |
| Caption caveat for automatic captions | Absent; the model didn't receive the caption type | Present (Limits 2). Names the uncertain names and terms with their segments, and corrects none |
| Learning objectives | Partial: says what to learn | Present: what the reader should be able to do |
| Worked explanation | Partial: mechanism and reasoning in Mechanism, example only in Application | Present across Mechanism 1, Trade-offs 1 and Application. The example is hypothetical and labelled as such, because the source gives no run-level detail. Limitations are only partly inside Mechanism 1, and stated in Trade-offs and Limits |

## What improved, and what didn't

**Improved in this run:**
- The missing concept and the mixed source claim are gone.
- Background knowledge is labelled.
- The automated captions are acknowledged without invented corrections.
- Learning objectives are explicit.
- The Application item names a confounder (long tasks may both compact more and fail more) and uses paired reruns and held-out tasks.
- Segment coverage is complete.

**Got worse:**
- **Length.** 1,604 words is 55% more than run-001 and 2.6× the Phase 2 guide, even though the skill says to be concise.
- **Walkthrough items:** grew from 8 to 12.
- **Citation occurrences:** grew from 121 to 170.
- **Output tokens and wall time:** each rose about 49%.

More citations and words are not quality gains on their own. Some of the added material helps, such as the explicit causal links, but a reader pays for it in time.

**Unchanged:**
- One turn, no tool use and a valid first attempt.
- The run record still shows only the model requested.

## What this comparison can and cannot show

- **Nondeterminism.** One generation per variant. Codex output varies between runs, so part or all of each difference may be sampling variance.
- **Several changes at once.** Skill text, contract revision and caption metadata changed together. The caption caveat most plausibly needs the metadata, because the model could not otherwise know the caption type. Even that is not proven by a single run, and no other improvement can be credited to a particular change.
- **Single development source.** The source was inspected before the changes were written. The reference concepts are not held out.
- **Evaluator bias.** Claude wrote the Iteration 001 changes and the rubric's additional measures, and scored both runs knowing which was which. No independent reviewer, no human learning test.

## Next steps (not started)

1. **Length.** Make conciseness concrete without losing the causal links, for example by capping walkthrough items or setting a target length for the profile. Then check whether concepts and faithfulness hold.
2. **Attribution.** Remind the model that a reason the speaker doesn't give is `inference`, even inside Concepts.
3. **Repetition before more changes.** Several generations per variant, at least one more source (including a held-out one), and a blinded or independent reviewer, so that changes can be attributed.

## Private artifacts

These stay private and are not in Git:
- the note: `~/KnowledgeBase/KnowQuarry/analyses/53b4edc2…/c1b3861c…/`;
- the run record: `.knowquarry/codex/run-x4ripayv/run.json`;
- a git-ignored copy of both in `private/v1-codex/run-002/`.

Run-001's folder `e10af944…` is unchanged. Scores and hashes are in [scores.json](scores.json).
