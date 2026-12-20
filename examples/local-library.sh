#!/bin/sh
# A synthetic demonstration of the installed CLI: no external inputs, no AI and no network.
set -eu
umask 077

workspace=$(mktemp -d)
printf '%s\n\n' \
  'The library has more readers than available copies.' \
  'A waiting list gives each returned copy to the next reader.' \
  'The supply of copies stays fixed at first.' \
  'The arrival rate determines how quickly demand grows.' > "$workspace/demo.txt"

knowquarry --workspace "$workspace" doctor
source=$(knowquarry --workspace "$workspace" import "$workspace/demo.txt" --title "The library waiting list")
printf '%s\n' "$source"

# A hand-written note. It is checked against the transcript before it is stored.
source_id=$(printf '%s\n' "$source" | python -c 'import json, sys; print(json.load(sys.stdin)["source_id"])')
cat > "$workspace/note.json" <<JSON
{"schema_version": 1, "source_id": "$source_id", "items": [
  {"section": "Walkthrough", "kind": "source_claim", "refs": ["s0002"],
   "span": ["s0001", "s0004"], "text": "Returned copies go to the next reader on a waiting list."}
]}
JSON
knowquarry --workspace "$workspace" analyze "$source_id" --candidate "$workspace/note.json"

knowquarry --workspace "$workspace" search "waiting list"
knowquarry --workspace "$workspace" search "arrival rate" --in transcripts
printf '\nWorkspace: %s\n' "$workspace"
