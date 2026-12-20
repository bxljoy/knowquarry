# Phase 3 review · Local weekly workflow

> **Retired on 2026-12-20.** These commands were removed; see [ADR 0004](adr/0004-weekly-workflow.md). This page is a record of the earlier work.

The weekly workflow uses the existing local archive and mock runtime. A local JSON catalog supplies publication dates and selects an analysis profile. Publishing a digest writes a file inside the private workspace. SQLite tracks work across CLI invocations.

## Run a local week

Install the wheel as shown in the [README](../README.md). Use one workspace for the full sequence.

```sh
work=$(mktemp -d)
printf 'The gate waits for a successful check.\n\nThat check makes failures visible.\n' > "$work/demo.txt"
entry=$(knowquarry --workspace "$work" import "$work/demo.txt" --title "Synthetic talk")
printf '%s\n' "$entry" | python -c '
import json, sys
source = json.load(sys.stdin)
print(json.dumps([{"source_id": source["source_id"], "published_on": "2024-01-03",
                   "profile": "general"}]))
' > "$work/catalog.json"
knowquarry --workspace "$work" discover "$work/catalog.json"
knowquarry --workspace "$work" run --week 2024-W01
knowquarry --workspace "$work" run --week 2024-W01
knowquarry --workspace "$work" status
knowquarry --workspace "$work" digest --week 2024-W01
```

A catalog is a complete list of discoveries for that invocation. Rerunning it or changing its row order is safe. Entries identify previously imported sources by ID. Omit the profile for general. Supply a publication date as YYYY-MM-DD or use null when unknown. Dates are maintainer-supplied civil dates. A later catalog can fill an unresolved date across profiles. A conflicting known date aborts the transaction. Omitting a previously discovered source leaves it in the queue.

`run` drains eligible dated backlog through today, including missed weeks. `run --week` filters work explicitly to an ISO publication week. `--timezone` controls today's date and the default week, with UTC as the default. `--limit` defaults to 30. Each job is a source and profile pair. A second profile creates a separate analysis. `status` shows pending and undated entries. State labels distinguish finished partial mock extracts from complete notes and failed attempts.

Timeouts retry on a subsequent eligible run after a 30- or 60-second cooldown, with three total attempts. Permanent input errors are recorded for review. `retry SOURCE_ID` resets failed or waiting attempts for that source. An explicitly requested `retry` without an ID resets all such jobs.

`run` renders its requested or current digest. To refresh an older week after a late item is processed by the backlog run, call `digest --week YYYY-Www`. An unchanged digest keeps its bytes and revision. A changed digest atomically replaces the previous current file with an incremented revision. Entries are chronological, with note links and explicit failure and coverage counts. Unknown dates remain outside all week totals and are counted separately.

## Review evidence

- The 22-test local suite includes duplicate and reordered discoveries, work limits, a late arrival, empty weeks, stable digest bytes, date conflicts, cross-profile dates, lock contention, and timeout exhaustion plus explicit retry.
- A SQLite fault-injection test aborts the job update after its note was published. The next run resumes the running row and reuses the integrity-checked note, with one artifact and one recorded attempt. The test simulates the transaction boundary without a power-loss durability claim.
- The private replay verified both earlier archive hashes. The AI Engineer recording dated August 12, 2026 produced one partial note in W33. Running W33 again processed zero jobs and kept the digest byte-identical. The MIT lecture's exact publication day was unavailable. The queue kept its date unresolved and direct mock analysis produced a standalone partial preview. The synthetic test exercised two sources in the same week and a third late arrival.
- The weekly command is manual and local. The catalog is the discovery boundary, with no network pagination or subscription service. Phase 1 remains the manual single-source interface. The digest offers a reading index without claiming synthesis from partial extracts.

## Gate

Review the CLI and the recovery behavior before introducing scheduled discovery. Live acquisition, external runtime conformance, budgeted inference, and macOS scheduler installation remain outside this local trial. No paid calls occurred and no private source data is included in the PR.
