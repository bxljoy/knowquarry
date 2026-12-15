# Note contract v1

Return one JSON object with exactly three fields.

- schema_version is 1.
- source_id copies the supplied local ID.
- items is a nonempty array. Each item has section, kind, text and refs. Use plain text. refs is a nonempty list of exact segment IDs supporting the item. Do not generate times, links or markup.

Use these sections in reading order. Include all for a complete candidate.

1. Overview introduces the learning objective.
2. Walkthrough gives chronological source claims. Each item also has span, a two-ID inclusive range of segments considered. Its citations must lie inside that range. Ranges must be ordered and disjoint. Never claim a range you did not examine.
3. Concepts explains terminology and prerequisites.
4. Mechanism explains why the process or argument works.
5. Trade-offs identifies assumptions and alternatives.
6. Application gives a concrete transfer example.
7. Limits separates uncertainty from claims.
8. Check asks a question.
9. Answer explains the reasoning and takeaway.

Use kind source_claim, explanation, inference or open_question. Only Walkthrough takes span. The host adds provenance, coverage, visual limitations, timestamps and links. Ranges describe declared processing coverage. They cannot establish semantic support.
