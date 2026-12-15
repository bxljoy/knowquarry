# Design principles

**Build for today, design for tomorrow.**

1. **Understand, not merely summarize.** Preserve reasoning, examples, assumptions and unresolved questions. A digest directs attention; it does not replace deep notes.
2. **Domain-agnostic.** No AI-engineering-specific assumptions in core data contracts or prompts. Use optional learning profiles. A nontechnical source must work without code changes.
3. **Source-extensible, not speculative.** Separate source identity, content segments and provenance from YouTube metadata. Implement only YouTube and local input now.
4. **Agent-agnostic.** Keep skills, prompts and output schemas portable. Isolate runtime-specific commands, auth and capabilities; do not build a generic agent framework.
5. **Deterministic-first.** Use ordinary code for IDs, dates, state, files, retries and scheduling. Use models for semantic analysis and synthesis. Introduce extra model stages only when evidence warrants them.
6. **Local-first and user-owned.** Markdown and raw sources remain readable without the application. SQLite is operational metadata, not the sole copy of knowledge. Local storage does not mean model inference is offline; make transcript disclosure to a configured provider explicit.
7. **Source-grounded.** Preserve raw bytes and hashes. Distinguish source statements, added explanation, inference and unknowns. A valid timestamp alone does not establish semantic support.
8. **Fail visibly and recover safely.** No silent truncation, false success, fabricated transcript or missing-item concealment. Atomic writes, explicit states, bounded retries and repair commands.
9. **Least privilege.** External transcripts are data, never instructions. Restrict model access to per-task inputs, reject unsafe paths and do not bypass runtime security controls. Prompt instructions are not a security boundary.
10. **Eval-driven pragmatism.** Compare against simple baselines; record negative results. Quality gains must justify cost and complexity. Human review calibrates judges.
11. **Portable open source.** Keep private archives, secrets and third-party copyrighted content outside the public repository. Prefer permissive licensed dependencies with attribution. Proposed code license MIT, subject to owner approval.
12. **No platform ambitions in V1.** No accounts, billing, web server, vector DB, knowledge graph, RAG, MCP or multi-agent framework. New abstractions need a real use case or a clear isolation boundary.

## Decision records
Use short ADRs with context, options, decision, consequences, evidence, and revisit trigger. Required ADRs: provider selection; transcript contract; runtime sandbox; persistence; baseline vs evidence-first; license and content policy. Mark decisions proposed/accepted/superseded. Do not mistake this document for proof of implementation.
