# V1 Codex smoke test · First live model run

One approved run of the Codex adapter (PR #13, [ADR 0005](../../../docs/adr/0005-runtime-authentication.md)) on the AI Engineer development source, compared with the Phase 2 study guide. This is a runtime smoke test and an initial quality check, not a model benchmark: one source, one generation, and scoring by the author of this report (Claude) with both variants visible.

## Run

| Field | Value |
|---|---|
| Date | 2026-12-16, started 16:11:48 UTC |
| Source | "Improving Agents Is a Data Mining Problem", 94 segments, automated captions, `local:53b4edc2…` |
| Profile | ai-engineering |
| Runtime | Codex CLI 0.169.0, official Homebrew install, through `knowquarry analyze --provider codex` |
| Login | ChatGPT (`auth_mode: chatgpt`, `billing: chatgpt_plan`). No API key in the environment |
| Model | `gpt-6.2-sol`, requested. The event stream does not report the model that actually ran |
| Limits | 600 s timeout, one attempt, no retries |
| Outcome | Published on the first attempt, exit code 0, 1 turn |
| Wall time | 56.0 s (local) |
| Tokens | 30,852 input (0 cached), 2,551 output, 0 reported reasoning tokens |
| Cost | `null`. A subscription run, so no API price is estimated |

### Preflight and controls

| Check | Result |
|---|---|
| CLI location and version | `/opt/homebrew/bin/codex` → Homebrew cask 0.169.0 |
| `codex login status` (run by hand and by the adapter) | Reports a ChatGPT login |
| Model catalog (`codex debug models`) | `gpt-6.2-sol` listed and visible |
| Adapter flags on 0.169.0 | All present in `codex exec --help` |
| `-c forced_login_method="chatgpt"` | Accepted. This was not a test of whether a mismatch is enforced |
| Strict schema with nullable `span` | Accepted. Null spans were removed before validation |
| Tool use | None detected. Any command, file change, web search or MCP call would have rejected the run |
| `OPENAI_API_KEY` / `CODEX_API_KEY` | Not set in the shell, and stripped by the adapter in any case |

Not exercised: a usage-limit error (its wording is still unknown), API-key mode, and a timeout against the real CLI.

## Validation

| Measure | Codex note | Phase 2 guide |
|---|---:|---:|
| Coverage | partial: 93/94 | complete: 94/94 |
| Missing sections | none | none |
| Items: source claims / explanations / inferences / questions | 8 / 5 / 2 / 1 | 8 / 6 / 1 / 1 |
| Prose words | 1,035 | 626 |
| Citations: occurrences / distinct | 121 / 67 | 66 / 42 |
| Citations that resolve to a segment | 121/121 | 66/66 |

The only uncovered segment is `s0027`, a one-word caption fragment between two walkthrough spans. The skill tells the model to leave unexamined ranges out of the walkthrough, and the validator rightly reports any gap. So "partial" here reflects a skipped fragment, not missing content.

## Quality assessment

These use the Phase 2 rules: the frozen [reference list](../../phase2/protocol.md) A1–A8, strict all-points scoring, and a source audit of every `source_claim` item. Semantic citation precision was spot-checked, not measured item by item.

**Concept coverage: 7/8 (Phase 2 guide: 8/8)**

| ID | Codex | Note |
|---|:-:|---|
| A1 Collect traces, mine them, test changes | ✓ | Walkthrough 1 |
| A2 Autonomy and interacting harness parts make static reasoning harder | ✗ | Lists the interacting components and the autonomy trade-off (s0018–s0021), but never states the consequence: their combined effect cannot be predicted by reading them, as you could read code (s0017–s0019) |
| A3 Good or bad interactions, or a concrete hypothesis such as compaction | ✓ | Walkthrough 2 |
| A4 Trace read cost at scale and single-trace context limit | ✓ | Walkthrough 3, including the cost formula |
| A5 Feasibility with a capable model, then a cheaper one with harness changes | ✓ | Walkthrough 4 |
| A6 Training examples, eval cases and human review from traces | ✓ | Walkthrough 5 |
| A7 Why pass/fail is weak feedback and how traces help | ✓ | Walkthrough 6 and Mechanism |
| A8 Training data, harness evolution and memory as three axes | ✓ | Walkthrough 7 |

**Source grounding: 7 supported, 1 mixed, 0 unsupported (Phase 2 guide: 8/8 supported)**

- Walkthrough 5 is mixed. It says the human-review output consists of summaries and selected evidence. The source (s0058–s0060) only says that content is prepared so reviewers can handle the volume. The form is the model's addition.
- The other walkthrough items match the source closely, including names, numbers and the hedges the speaker used (s0036–s0050, s0072–s0076, s0084–s0089).
- No item states something the source contradicts.

**Citation accuracy (spot check of every item)**
- Walkthrough citations point to the segments that state the claims.
- In Concepts, the definitions of compaction and distillation go beyond the source. They're correctly labelled `explanation`, but they cite segments where the terms are only mentioned (s0024–s0025, s0054–s0055). The citation marks where the term appears, not where it's defined.
- Trade-offs and Application are labelled `inference` and cite the segments their reasoning starts from. No misattributed citations were found.

**Explanation quality and usefulness for learning**
- **Stronger than Phase 2:**
  - more source detail per section: the cost formula, the order of feasibility, then a cheaper model, then fine-tuning, and the economics of running your own hardware;
  - a Mechanism item showing why rewarding a checker can reinforce shortcuts, linking s0057 and s0071;
  - a Limits item that names the specific evidence missing for the Harvey comparison and the slide visuals;
  - a scenario-based Check question with an answer.
- **Weaker than Phase 2:**
  - Phase 2 builds one deeper diagnostic idea: separating information lost in compaction from information present but unused. Codex covers more ground more shallowly;
  - its Overview states what to learn, but not what you should be able to do afterwards;
  - it is 65% longer.
- **Not flagged:** the note doesn't mention that the captions are automated. Names such as model versions and method acronyms (s0025–s0026, s0068) could be transcription errors. The rendered header shows "auto captions", but the model never sees that: the adapter sends only the source ID and segments.

**Overall:** a usable, well-grounded study note on the first live attempt. It is roughly as good as the Phase 2 guide but differs in emphasis: broader coverage and better critical analysis, with less depth on one mechanism. Learning usefulness is the author's judgement only. No human learner was tested.

## What worked

- The full path worked with ChatGPT login and no API key: preflight, isolated run, strict schema, validation, publication and a private run record.
- Every adapter flag and the strict output schema worked on Codex CLI 0.169.0, even though the adapter was developed against 0.172.0 help text.
- 56 s of 600 s, one turn, no tool use, and a valid result on the first attempt.

## What failed or stays open

- One-segment coverage gap (`s0027`), so the note is labelled partial.
- One concept missed (A2) and one mixed source claim (Walkthrough 5).
- Not exercised: limit-error wording, API-key mode, timeout against the real CLI, and whether `forced_login_method` is actually enforced.
- The model that actually ran is not recorded, only the requested one.

## Does the skill need changes?

Small ones. The current skill is fit for use. Suggested changes, none made yet:

1. **Contract:** walkthrough spans should be contiguous across the whole transcript, with fragments and filler folded into the neighbouring span. Gaps should mean content that really wasn't examined. This alone would have made this note complete.
2. **Skill:** when an item defines a term the source doesn't define, cite only where it's used and say the definition is background. Or add a `background` kind to the contract.
3. **Adapter, not skill:** send `caption_type` and `language` with the segments, so the model can flag possible transcription errors in Limits. The skill already says to treat metadata as evidence, but the adapter doesn't send it.
4. **Skill (optional):** ask the Overview to state what the reader should be able to do afterwards, and the Mechanism to build out at least one causal argument fully. This would recover the depth the Phase 2 guide had.

A matched comparison remains the next evaluation step: the same prompt and output budget, more than one generation, and an independent reviewer.

## Private artifacts

These stay in the private workspace and are not in Git:
- the note: `~/KnowledgeBase/KnowQuarry/analyses/53b4edc2…/e10af944…/` (learning-notes.md, analysis.json, validation.json, manifest.json);
- the run record: `~/KnowledgeBase/KnowQuarry/.knowquarry/codex/run-dc2ndusq/run.json`.
