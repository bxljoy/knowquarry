# Phase 2 comparison protocol

Use the approved AI Engineer and MIT economics transcripts in the Phase 1 archive. Both arms have access to the full normalized source in English and the same audience profile within each pair. The two sources are development cases. The skill drafts already exist from the earlier Codex session, so candidate B predates this protocol. The new plain summaries are authored by Codex in this session. Prior exposure and unmatched generation conditions are sources of bias.

## Arm A prompt

> Read the full transcript. Write a simple English summary for the supplied audience in 130–170 words. Capture the main argument and major supporting points. Use plain paragraphs. Do not add information from outside the transcript.

## Arm B prompt and inputs

Use the Phase 1 archived local candidates. They follow the packaged deep-learning skill and structured output contract, with an ordered walkthrough, claim types, references, an example and a knowledge check. No matched output budget. Use natural-budget word counts from model-facing prose only. A citation-free summary is scored against the source for coverage. Citation precision is N/A when there are no references.

## Score rules

Freeze the concept list before drafting A. A concept earns one point only when the output explicitly states every point named in its criterion. Judge paraphrases by meaning and allow content anywhere in the guide. Record one assessment with a brief reason and an output unit for each covered concept. Audit source accuracy separately through discrete source-focused units, using A sentences and B items marked source_claim. Classify them as supported, mixed or unsupported. Mixed means some details are weakly supported or imprecise. Report the exact units requiring review. The strict metric counts mixed separately. Resolve B's references mechanically, which establishes that they exist. Record semantic citation precision as unmeasured unless every occurrence is independently assessed. Compare explanation, critical analysis and profile fit qualitatively. Answer questions and reading-time tests require a human participant.

## Source reference list

| ID | Required points | Source anchors |
|---|---|---|
| A1 | Collect execution traces, mine them, test changes | s0007–s0015 |
| A2 | Autonomy and interaction between harness components make static reasoning harder | s0017–s0021 |
| A3 | Find good or bad interactions or test a concrete hypothesis such as compaction | s0023–s0026 |
| A4 | Both trace collection scale/read cost and single-trace context capacity | s0030–s0034 |
| A5 | Establish feasibility with a capable model, then evaluate cheaper alternatives using harness changes | s0035–s0043 |
| A6 | Trace-derived training examples, eval cases and human review | s0051–s0060 |
| A7 | Explain why pass/fail gives weak diagnostic feedback and how traces help | s0073–s0076 |
| A8 | Training data, harness evolution and memory as three update axes | s0082–s0089 |
| M1 | Equilibrium matches planned quantities and opposite curve slopes explain responses | s0061–s0093 |
| M2 | More expensive beef shifts pork demand and raises both price and traded quantity | s0113–s0130, s0181–s0214 |
| M3 | Higher production costs shift pork supply, raise price and reduce traded quantity | s0291–s0323 |
| M4 | Price alone cannot distinguish the two shocks in the single-shift model | s0324–s0343 |
| M5 | Binding wage floor creates excess labor supply and firms limit employment | s0433–s0460, s0505–s0515 |
| M6 | Binding gasoline price ceiling creates excess demand and available supply limits sales | s0570–s0626 |
| M7 | Explain foregone mutually beneficial trades and queuing as a costly allocation mechanism | s0689–s0738, s0770–s0849 |
| M8 | Compare uniform water limits with pricing and tradable permits | s0990–s1094 |

Known limitations include missing diagrams, the MIT lecture's spoken corrections and quantity-label slips, and the AI transcript's automated status. References are attached to the full-source archives and intentionally do not quote either transcript. No held-out cases or injection fixtures were added for this two-source comparison.
