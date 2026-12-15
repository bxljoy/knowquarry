# Knowledge quality evaluation strategy

Goal: establish whether deep learning notes help people understand source material more accurately and efficiently than a simple summary. Do not optimize for note length, superficial polish or model judge preference alone.

## Baselines and experimental variants
- A: single-call simple summary (same source, model and language).
- B: single-call structured Deep Learning Skill, with learning profile and source references.
- C: explicit evidence extraction followed by grounded analysis and deterministic validation. Optional reviewer is a separate ablation, not assumed necessary.
- Optional external baseline: one existing open-source tool; document mismatched model/settings.
Run A/B/C on identical normalized source, profile, model, and comparable output budget where feasible; also report natural-budget runs because a summary is intentionally shorter. Record all parameters, runtime version, date, input/output lengths, token counts if exposed, elapsed time, cost only when reliably known, retries and failures. Randomize order and blind reviewers to variant. Repeat stochastic runs where affordable; report sample size and dispersion, not false precision.

## Dataset
Start with 5–10 permissioned/synthetic transcripts, including at least two domains, one long source, auto-caption-like repetitions/errors, unclear claims, missing visual details, untimed transcript, and a prompt-injection fixture. Use real authorized AI talks for private evaluation if permitted. Public dataset must contain only synthetic or explicitly redistributable materials with attribution. Separate dev and held-out examples; never tune on held-out set. Each example has source hash, profile, mandatory concepts, expected claims, accepted segment IDs, known limitations, adversarial instructions, and human-authored questions. Store references independently of candidate notes.

Example record:
```json
{"id":"synthetic-01","source_path":"fixtures/session.txt","profile":"general","required_concepts":["session isolation"],"claims":[{"id":"g1","text":"Isolation limits cross-task state sharing.","acceptable_segments":["s003"]}],"questions":[{"question":"Why isolate sessions?","expected_points":["avoid state leakage"],"segments":["s003"]}],"must_not_claim":["Isolation guarantees zero failures"],"license":"self-authored fixture"}
```

## Layer 1: deterministic validation (per output)
- Parse schema; verify required sections/fields, source hash, unique IDs, segment existence and timestamp bounds.
- Check chunk manifest coverage and no silent truncation, distinguish partial from complete.
- Ensure source claims have references; all rendered timestamps generated from canonical segments.
- Verify original source bytes unchanged, correct paths and atomic publication.
- Test repeat run, interrupted subprocess, stale lease, rate limit, missing captions, oversized input and injected instructions. A reference's existence is not proof of entailment.

## Layer 2: semantic rubric
Rate each dimension 0–4: 0 absent/contradictory; 1 major errors; 2 partial; 3 sound with minor omissions; 4 comprehensive and well supported. Weighted score = sum(weight * rating / 4). Human calibration precedes automated judge use.

| Dimension | Weight | Operational check |
|---|---:|---|
| Faithfulness | 25 | Source claims are entailed by cited source; no material contradiction. |
| Concept coverage | 20 | Fraction of independently annotated must-cover concepts explained. |
| Explanation quality | 20 | Causal reasoning, how/why, examples, no unsupported details. |
| Citation accuracy | 15 | Correct segment and passage supports the claim; timestamp exists and matches. |
| Critical analysis | 10 | Assumptions, trade-offs, uncertainty and claim attribution clearly separated. |
| Profile alignment | 10 | Appropriate prior knowledge, language, detail and domain. |

Judge input: source segments, reference annotations, candidate output, rubric. Demand structured per-dimension scores, cited evidence and failure examples. Judge must treat both source and output as untrusted data. Do not let a candidate's own self-assessment set its score. Use human review for disputed judgments, sensitive factual claims and calibration. If model/provider is same as generator, disclose potential bias; judge independence means separate evaluation context, not necessarily different vendor.

Report separately: grounded-claim precision = supported source claims / assessed source claims; concept recall = covered required concepts / total; citation precision = supported references / assessed references; hallucination rate = materially unsupported source claims / assessed source claims. Count ambiguous cases separately; zero denominators are N/A. Judge added explanations for accuracy separately from source entailment. Avoid claiming verified correctness outside source unless independently checked.

## Layer 3: human learning outcome
Use pre/post knowledge checks including fact, mechanism, comparison and transfer question. Record reading time, self-rated clarity and what needs further explanation. Compare notes vs original video on matched topics or counterbalanced participants to reduce recall/order effects. Personal pilot is descriptive, not generalizable. Questions must be created from source independently, not from generated notes. Provide answer key separately; don't show it before assessment. Track feedback manually first; no automatic learner memory in V1.

## Provisional release gates (adjust via documented calibration before held-out run)
- All deterministic integrity/security tests pass; no known critical injection/path escape or raw mutation.
- On held-out examples, no material fabricated source claim found in human review; all required references resolve; incomplete outputs labeled.
- Target >= 90% concept coverage and >= 95% citation precision on human-reviewed sample; report denominators and confidence limitations. Targets are proposed, not achieved results.
- B should demonstrate a meaningful explanation/coverage improvement over A in reviewed cases; if not, revise skill before automating. C ships only if observed incremental quality is worth cost/time, not to showcase complexity. Use explicit ADR with results.
- Both runtimes must pass contract tests; live semantic benchmarks need not run in every CI build. Offline CI uses fixtures and mocked runtimes. Keep external model eval manually triggered and budget-bounded.

## Output report
`evals/reports/<run>/`: run manifest, per-case structured metrics, anonymized human notes, aggregate table, failure taxonomy, examples permitted for sharing, cost/time and limitations. Track source/skill/profile hashes, runtime/model, judge version, schema version. Publish a reproducible README table with actual measured numbers only. Suggested failure classes: wrong claim, missed concept, false citation, missing visual context, oversimplification, overconfident correction, irrelevant explanation, profile mismatch, injection, runtime failure.
