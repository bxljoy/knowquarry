#!/usr/bin/env bash
# Attach only missing assets, or check them again after the PyPI approval wait.
set -euo pipefail
mode="$1"
bundle="$2"
case "$mode" in attach|check) ;; *) exit 2 ;; esac
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
release_id=$(jq --exit-status -r '.release.id | numbers' "$GITHUB_EVENT_PATH")
tag=$(jq --exit-status -r '.release.tag_name | strings' "$GITHUB_EVENT_PATH")
endpoint="repos/$GITHUB_REPOSITORY/releases/$release_id"

# Compare against the live release as well as the original event, in case the
# draft/prerelease status changed while CI was running or waiting for approval.
gh api "$endpoint" | jq '{action: "published", release: .}' > "$scratch/event.json"
python3 .github/scripts/release.py release-event "$GITHUB_EVENT_PATH"
python3 .github/scripts/release.py release-event "$scratch/event.json"

plan_upload() {
    gh api "$endpoint/assets" --paginate --slurp | jq 'add // []' > "$scratch/assets.json"
    python3 .github/scripts/release.py github-missing "$bundle" "$scratch/assets.json" > "$scratch/missing"
}

plan_upload
if [[ "$mode" == attach && -s "$scratch/missing" ]]; then
    mapfile -t missing < "$scratch/missing"
    gh release upload "$tag" --repo "$GITHUB_REPOSITORY" -- "${missing[@]}"
    plan_upload
fi
if [[ -s "$scratch/missing" ]]; then
    echo 'GitHub Release is missing validated assets.' >&2
    exit 1
fi
