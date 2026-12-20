# ADR 0007 · Search the archive with an in-memory FTS5 index

Accepted by the maintainer on 2026-12-20

## Context

A library grows faster than anyone can browse it, and most transcripts have no learning note. Finding material needs full-text search over both, without weakening the rule that archived files are the source of truth and SQLite is not.

## Decision

1. **SQLite FTS5 in memory, with no stored index.** `search.py` builds it from verified archive files, per session or per command. Before each search it compares file details and rereads only the sources that changed, so collection, analysis, trash and manual restore need no hooks.
2. **Two scopes, never ranked together.** Learning notes are the default. Transcripts cover every archived transcript, analyzed or not.
3. **A passage is one note statement or one reading paragraph.** Caption segments are too short for several words to meet in one. Each match still resolves to its exact segment.
4. **Matching is plain words.** Passages with every word come first, then sources that contain the words in separate passages. Input is never read as FTS5 syntax. English stemming is on. Chinese, Japanese and Korean words are matched as text, because FTS5's standard tokenizer does not split those scripts.
5. **Damaged or missing files are counted and reported**, never silently skipped. If the newest analysis is damaged, an older one is not shown in its place.
6. **Without FTS5, search explains itself and stops.** There is no second engine. `doctor` reports availability.

## Alternatives

- **A stored index** starts faster in very large libraries, but must stay correct through every change, and needs locking, recovery and migrations.
- **A plain text scan** has no relevance ranking, stemming or phrases.
- **Embeddings, a vector database or another search engine** add a dependency or inference with no demonstrated need.

## Consequences

- The first search of a scope waits for indexing. On the maintainer's Mac, 90 real transcripts took 0.24 s and 16 MB, and searches took 10 ms or less. A synthetic library of 900 transcripts took 3.1 s and 122 MB, with searches under 80 ms.
- Notes share nine fixed section headings, so headings are shown with results but not searched.
- Words that mean the same but share no stem are not matched.
- A phrase that crosses a paragraph boundary is not found as a phrase.

## Revisit when

The first transcript search on a real library takes more than 3 seconds, or its index uses more than 150 MB.
