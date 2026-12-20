# ADR 0008 · Analyze reviewed batches through the single-transcript pipeline

Accepted by the maintainer on 2026-12-20

## Context

Most archived transcripts have no learning note, and analyzing them one at a time needs attention for each. A batch takes tens of minutes, so a usage limit, a closed app or a change of mind partway through are normal events. None of them may cost a finished note or cause a second call for the same transcript.

## Decision

1. **One pipeline.** `batch.py` calls the existing single-transcript analysis for each item. Lock, validation, run record, publication and cache identity are the same. There is no second output contract.
2. **A review is the unit of consent.** It lists what would be sent, what already has a matching note and what cannot be analyzed, with the provider settings. One confirmation covers exactly that list, up to 20 transcripts. Continuing a batch needs a new review and confirmation.
3. **One small JSON file per batch** in `.knowquarry/batches`, replaced atomically and flushed to disk before and after every call. It holds source IDs, settings, states and reasons, but no titles or transcript text. The weekly queue database is unchanged.
4. **Archived analyses are the source of truth.** A started item whose process died is settled by looking for its published analysis. Each item is also checked again just before it is sent.
5. **Failures are sorted by what they say about the next transcript.** An unusable result (invalid, rejected citations, oversized, tool use) fails that item, and two in a row stop the batch. Everything else stops it at once: limits, sign-in, provider or process failure, timeout, or an unwritable workspace. Nothing is retried and no other provider or model is tried.
6. **Cancellation ends the provider's process group** through the shared process code. No partial result is published. If the result was already saved, the item counts as completed.
7. **One batch at a time per workspace**, guarded by a lock. Nothing runs after the app exits, and no saved batch starts by itself.

## States

- **Batch:** running, paused (can continue), completed, canceled (discarded).
- **Item:** pending, running, completed, cached, failed, skipped, canceled.

An item returns to pending only when the problem arose before its transcript could be sent. Failed and stopped items are sent again only when the user asks.

## Alternatives

- **Rows in `weekly.sqlite3`** would need a migration that version 0.2 cannot read, to hold a list of at most 20 items.
- **Continuing after a timeout** risks several long waits, because a stalled provider looks the same as a slow transcript.
- **Telling Claude Code limits apart from its other errors** would have meant editing its adapter. Adapter files were part of the cache identity, so every existing note would have been analyzed again. Superseded after v0.3.0: adapters now declare their identity, and Claude Code limits and refused keys stop a batch with their own reason.

## Consequences

- A provider problem limited to one transcript also stops the batch. The user can continue with the rest.
- Usage for a stopped or interrupted call may already have been counted.
- If KnowQuarry is killed, a provider process that is already running may finish on its own. Its result is not saved.

## Amendment, 2026-12-20

- **Reviews and single analyses share one settings object and the same wording** for provider, sign-in, model, effort and billing. A continued batch keeps the settings it was reviewed with, and checks that its own engine is ready.
- **New stop reasons:** a refused API key, and a command-line tool that is too old. The second is found before anything is sent, so the transcript stays pending.
- **A malformed Claude Code answer** now fails only its transcript, like other unusable results. Before, it stopped the batch as a process failure.
- **Batches paused with Claude Code's API-key mode can't continue**, because that mode was removed ([ADR 0005](0005-runtime-authentication.md)). The file is read and shown as it is, never converted. Notes that already exist can still be recorded, and the rest can be discarded.

## Amendment, 2026-12-20: what a batch is for

- **A batch has a policy.** The default, *missing*, analyzes transcripts without any valid note. *Current* keeps the earlier rule: everything without a note made with exactly these settings. The default is a choice of work, not cache reuse. Analysis identities and stored notes are unchanged, and no note is attributed to another engine.
- **A valid note** belongs to this exact archived transcript, has all its files, and passes the same integrity and evidence checks as a reused one. Offline previews don't count. A note with partial coverage counts, as it does for exact reuse. So does one built from a local candidate file.
- **Engine, model and effort can be chosen on the review** of a single analysis or a new batch. The choice starts from the saved settings and is never saved. A paused batch shows its own settings and can't change them.
- **The first confirmation is the limit of a batch.** Transcripts left out of it are not looked at again when the batch continues, even if their note disappears. A note made in the meantime only reduces the work.
- **The policy is stored with each confirmation,** so version 0.3.0 can still read the file. Batches saved without one continue under *current*.
