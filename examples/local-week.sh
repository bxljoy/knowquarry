#!/bin/sh
# A synthetic demonstration of the installed CLI, with no external inputs.
set -eu
umask 077

workspace=$(mktemp -d)
printf '%s\n\n' \
  'The library has more readers than available copies.' \
  'A queue gives each returned copy to the next reader.' \
  'The supply of copies stays fixed at first.' \
  'The arrival rate determines how quickly demand grows.' > "$workspace/demo.txt"

source=$(knowquarry --workspace "$workspace" import "$workspace/demo.txt" --title "The library queue")
printf '%s\n' "$source" | python -c '
import json
import sys
entry = json.load(sys.stdin)
print(json.dumps([{"source_id": entry["source_id"], "published_on": "2024-01-03"}]))
' > "$workspace/catalog.json"

knowquarry --workspace "$workspace" doctor
knowquarry --workspace "$workspace" discover "$workspace/catalog.json"
knowquarry --workspace "$workspace" run --week 2024-W01
knowquarry --workspace "$workspace" run --week 2024-W01
knowquarry --workspace "$workspace" status
printf '\nLocal digest: %s/digests/2024-W01.md\n' "$workspace"
