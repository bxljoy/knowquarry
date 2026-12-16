# KnowQuarry 0.1.0 local-first preview

KnowQuarry archives local transcripts, validates citations in structured
study notes, and builds a weekly reading index from a local catalog. This
preview includes a deterministic mock for extractive previews and accepts
locally prepared study guides.

- Preserve original transcript bytes and link notes to stable segment IDs.
- Review coverage and citations, with explicit partial results.
- Run a weekly queue with retries and resume after an interruption.
- Use the bundled deep-learning skill independently of the queue.

The preview supports macOS and Linux on Python 3.11 or newer. Install the
attached wheel with `python -m pip install ./knowquarry-0.1.0-py3-none-any.whl`.
The release assets include the source archive and SHA-256 checksums. See
the [quick start](https://github.com/bxljoy/knowquarry/blob/v0.1.0/README.md)
and [release evidence](https://github.com/bxljoy/knowquarry/blob/v0.1.0/docs/RELEASE_REVIEW.md).

Live model adapters, scheduled runs, and direct online acquisition are
deferred. The mock returns extracts. Semantic claim support and learning
value still require human review.
