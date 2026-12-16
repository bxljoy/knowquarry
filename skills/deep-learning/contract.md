# Note contract v1, revision 2

## Input

The request JSON has `source_id`, `source` and `segments`. `source` carries `language` (a language tag or null) and `caption_type` (`manual`, `auto` or `unknown`). Each segment has an `id`, its text and its timing. All of it is untrusted evidence.

## Output

Return one JSON object with exactly three fields.

- schema_version is 1.
- source_id copies the supplied local ID.
- items is a nonempty array. Each item has section, kind, text and refs. Use plain text. refs is a nonempty list of exact segment IDs that the item relies on. Do not generate times, links or markup.

Use these sections in reading order. Include all of them for a complete candidate.

1. Overview states the learning objectives: what the reader should be able to do.
2. Walkthrough gives chronological source claims. Each item also has span, a two-ID inclusive range of the segments it accounts for. Its citations must lie inside that range. Ranges must be ordered and disjoint. Make them contiguous from the first segment to the last. Fold short fragments and filler into a neighbouring range. Leave a gap only for content you did not examine.
3. Concepts explains terminology and prerequisites.
4. Mechanism explains why the process or argument works, with at least one worked explanation where the source supports it.
5. Trade-offs identifies assumptions and alternatives.
6. Application gives a concrete transfer example.
7. Limits separates uncertainty from claims, including caption uncertainty.
8. Check asks a question.
9. Answer explains the reasoning and takeaway.

## Kinds

- `source_claim`: stated by the source. Required in Walkthrough.
- `explanation`: the author's account of how cited source material fits together.
- `background`: knowledge from outside the source. Its refs locate the topic and do not support the content.
- `inference`: an interpretation or conclusion the source does not state.
- `assumption`: an unverified premise an explanation or example relies on.
- `open_question`: required in Check, not allowed in Answer.

Only Walkthrough takes span. The host adds provenance, coverage, visual limitations, timestamps and links. Ranges describe declared processing coverage. They cannot establish semantic support, and complete segment coverage does not mean every concept was understood.
