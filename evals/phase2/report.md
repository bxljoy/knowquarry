# Phase 2 review · Two-source offline comparison

We compared new 130–170-word plain summaries with the two archived deep-learning guides. Each pair used the same complete archived source and audience profile. Both summaries were written by Codex in the Phase 2 interactive session. Both guides were written by Codex in Phase 1 and replayed from the saved evidence. The guides had more drafting space and were authored in a separate session. The source checklist was fixed before writing the summaries, after the guides already existed. Codex scored both arms with variant identities visible. These are development observations with no paid runtime, independent judge, repeated generation or learning outcome measurement.

| Source | Summary words | Guide words | Summary concepts | Guide concepts | Guide links resolved |
|---|---:|---:|---:|---:|---:|
| AI Engineer | 141 | 626 | 6/8 | 8/8 | 66/66 |
| MIT economics | 143 | 776 | 6/8 | 8/8 | 134/134 |
| Total | 284 | 1,402 | 12/16 | 16/16 | 200/200 |

Words are whitespace-delimited prose. Guide titles, generated labels and links are excluded. The summary contained no inline source citations by design. Semantic citation precision is unmeasured. The run verifies that guide anchors resolve and displayed times match source intervals. It does not penalize summary prose for missing guide sections. Duration, token usage and model cost for either drafting session were not metered.

## Where the guides added detail

- The AI summary gives the trace-to-experiment loop and the economics of trace review. It skips why static reasoning is difficult when prompts, hooks and tools interact, and omits a specific diagnostic hypothesis. The guide supplies a compaction example with a testable distinction. Check whether a constraint disappeared during compaction or remained visible when the agent chose its action.
- The economics summary captures the direction of both market shocks and the wage floor and price ceiling. It omits the curve slopes and does not explain the definition of efficiency as mutually beneficial trades that occur. The guide works through how an initial 12-million-kilogram shortage becomes an 8-million increase in sales. It also distinguishes a posted price from who can afford to queue.
- The AI guide separates one reported legal trace-judging result from its suggested application. The economics guide acknowledges missing diagrams and distinguishes the competitive model from the empirical employment question. The cheaper reading format retains the central argument of each source. The guides offer more explanation for someone studying the mechanism and introduce more detail for a reviewer to verify.

## Source-unit spot check

Codex assigned supported, mixed or unsupported to every summary sentence and every guide item labeled source_claim. The summary had 14 supported and 2 mixed out of 16. The guides had 19 supported out of 19. The units vary in size, include different material and were judged by the author. These are audit counts, distinct from precision on individual claims or references.

- AI summary sentence 6 says a binary score tells you where to look. It identifies a failing case. The talk emphasizes that the score alone does not localize the failure within a trace. Review s0073–s0076.
- Economics summary sentence 5 describes excess labor as more people willing to work. The example measures offered and hired labor hours. Headcount need not track hours. Review s0421 and s0505–s0515. The guide uses hours and follows the lecturer's later clarification.
- No assessed source unit was rated wholly unsupported. The review did not establish the provisional human-reviewed citation or concept thresholds, and did not verify individual implications or claims independently of the transcript.

## Replay

The summary drafts are in the ignored private/phase2 directory. The guides and source archives are under ~/KnowledgeBase/KnowQuarry. See [protocol and source reference list](protocol.md), [recorded judgments](assessments.json) and [machine-readable results](results.json).

```sh
.venv/bin/python evals/phase2/measure.py --private private/phase2 | diff -u evals/phase2/results.json -
```

The replay checks raw hashes, normalized source hashes, artifact identity, profile, source anchors and displayed times. It recomputes counts from saved judgments. It does not regenerate outputs or make a fresh semantic assessment.

## Gate

Keep the skill for cited study guides and use the summary as the quick-reading baseline. Both complete transcripts fit the existing Phase 1 input boundary. No chunking or evidence-first stage was needed for this comparison. An independently reviewed comparison with fixed output budgets could isolate whether the skill improves explanation when both arms have equal space. Human learning outcomes, provider-runtime behavior and held-out gates remain open.
