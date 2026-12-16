# V1 Codex evaluations

Live Codex runs on the AI Engineer development source, all scored with one [common rubric](rubric.md).

| Run | Skill | Status |
|---|---|---|
| [run-001](run-001/report.md) | `52cf0ca2…` (pre-iteration) | Baseline, 2026-12-16. [Metadata and scores](run-001/baseline.json). Do not overwrite |
| [run-002](run-002/report.md) | `ce99a304…` (Iteration 001) | Completed 2026-12-16. [Scores](run-002/scores.json): 8/8 concepts, 12/12 supported claims, complete coverage, 55% longer |

Generated notes and run records stay in the private workspace and in the git-ignored `private/v1-codex/`. Only reports, scores and hashes are committed.

## Learning Quality Iteration 001

### What run-001 showed
- It missed concept A2: it listed the parts but not why they make static reasoning hard.
- One source claim added detail the speaker didn't state.
- Its Concepts definitions went beyond the source without being labelled.
- It didn't caveat the automated captions; the model never received the caption type.
- One caption fragment was left outside the walkthrough spans.

### Changes in this iteration

| Area | Change |
|---|---|
| Skill (`SKILL.md`) | Explain why: causes, motivations, mechanisms, and the step from observation to conclusion. Keep the source's reasoning chain. State learning objectives. Include at least one worked explanation where the source supports it. Be concise. All general, with nothing specific to this source |
| Attribution | New kinds `background` (outside knowledge; its refs locate the topic) and `assumption` (an unverified premise), alongside `source_claim`, `explanation`, `inference` and `open_question`. Never present an inferred detail as the speaker's |
| Coverage | Account for all meaningful content. Fold fragments into a neighbouring span without extra items or citations. The validator is unchanged and still reports any gap. Re-validating run-001 still gives partial, 93/94 |
| Context contract | The request now carries `source.language` and `source.caption_type`. With `auto` captions, the note must flag possible transcription errors without correcting them. Title and origin are not sent |
| Rubric | Codifies run-001's scoring. Separates citation validity (references resolve) from citation faithfulness (references support the text). New measures are reported separately |

These changes alter the skill hash and the request, so run-002 gets a new analysis key and cannot reuse or overwrite run-001.

### Run-002 plan

Same transcript, profile, runtime, requested model, execution settings and reference list as run-001. The only intended differences are the skill text, the contract and the caption metadata.

**Before running:**
1. Merge this PR and reinstall KnowQuarry from `main` (`uv sync --locked --no-editable --python 3.12 --reinstall-package knowquarry`).
2. Check `codex --version`. Run-001 used 0.169.0, so record any difference.
3. Check that `codex login status` reports a ChatGPT login.
4. Check that `gpt-6.2-sol` is still in `codex debug models`.

**Command** (run once; no retries):

```sh
.venv/bin/knowquarry --workspace ~/KnowledgeBase/KnowQuarry analyze \
  local:53b4edc2855a224c807e6e2cdff85aef316919ad5e99a481b3aef7257d958789 \
  --profile ai-engineering --provider codex --allow-remote \
  --model gpt-6.2-sol --timeout 600
```

**After running:**
- Copy the note and run record into `private/v1-codex/run-002/`.
- Write `run-002/report.md` and `run-002/scores.json`, scoring both runs with the common rubric. Report the additional measures separately, and also compare against the Phase 2 guide as reference.

### Interpreting the result

- **One generation per variant.** Codex output varies between runs, so a difference between run-001 and run-002 may be sampling variance rather than the change.
- **Several changes at once.** The skill, contract and request metadata all changed together, so no single change can be credited with any improvement.
- **One source**, chosen and inspected before the changes were written. It is a development case, not held-out data.
- **Evaluator bias.** The evaluator is Claude, which wrote both the changes and the rubric's additional measures, and can see which variant is which. No independent reviewer, no human learning test.
- **Length and citation counts** are reported but don't count as quality on their own.

A credible attribution would need several generations per variant, more sources (including held-out ones) and a blinded or independent reviewer. That is outside this iteration.
