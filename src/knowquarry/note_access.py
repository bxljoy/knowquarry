"""Read an existing analysis and its evidence. No inference and no workspace writes."""

import json
from dataclasses import dataclass
from pathlib import Path

from . import engines, resources
from .archive import Failure, bounded, checked_bundle, digest, inside
from .note_render import clean, cleaned, evidence_text, learning_note, source_url
from .services import note_path, workspace_root


@dataclass(frozen=True)
class Reading:
    markdown: str
    original: Path
    url: str | None


def note_assets(workspace, path):
    note = note_path(workspace, path)
    root = workspace_root(workspace)
    files = checked_bundle(
        note.parent, "analysis.json", "manifest.json", "validation.json", note.name
    )
    # Saved files never change, and earlier versions did not clean the text.
    candidate = cleaned(json.loads(files["analysis.json"]))
    manifest = json.loads(files["manifest.json"])
    key = note.parent.parent.name
    if (
        candidate["source_id"] != f"local:{key}"
        or manifest["source_id"] != candidate["source_id"]
    ):
        raise Failure("The note does not match its archived source")
    source = inside(root, "sources", "local", key)
    meta = json.loads(checked_bundle(source, "metadata.json")["metadata.json"])
    return root, key, source, meta, manifest, candidate, files


def reading(workspace, path):
    _, key, source, meta, manifest, candidate, _ = note_assets(workspace, path)
    if meta["format"] not in (".txt", ".md", ".vtt", ".srt", ".json"):
        raise Failure("Invalid archived transcript format")
    original = inside(source, "original" + meta["format"])
    if digest(bounded(original)) != key:
        raise Failure("Original transcript integrity check failed")
    return Reading(
        learning_note(meta, candidate, preview=manifest["runtime"] == engines.PREVIEW),
        original,
        source_url(meta.get("origin")),
    )


def _runs(root, provider, source_id, analysis_key):
    if provider not in ("codex", "claude-plan", "claude-code", "antigravity"):
        return []
    directory = inside(root, ".knowquarry", provider)
    if not directory.is_dir():
        return []
    records = []
    for child in sorted(directory.glob("run-*")):
        try:
            record = json.loads(bounded(inside(directory, child.name, "run.json")))
            if (
                record.get("analysis_key") == analysis_key
                and record.get("source_id") == source_id
            ):
                records.append(record)
        except (Failure, OSError, ValueError, AttributeError):
            continue
    return records


def _evaluations(analysis_key, analysis_hash):
    for location in sorted(resources.evals_dir().glob("run-*/*.json")):
        record = json.loads(bounded(location))
        artifacts = record.get("artifacts", {})
        if (
            artifacts.get("analysis_key") == analysis_key
            and artifacts.get("analysis_sha256") == analysis_hash
        ):
            yield record


def evidence(workspace, path):
    root, _, source, meta, manifest, candidate, files = note_assets(workspace, path)
    rows = json.loads(checked_bundle(source, "segments.json")["segments.json"])
    key = path.parent.name
    blocks = [
        evidence_text(candidate, rows),
        "Validation",
        files["validation.json"].decode(),
        "Source metadata",
        json.dumps(meta, indent=2, ensure_ascii=False),
        "Analysis manifest",
        files["manifest.json"].decode(),
    ]
    for record in _runs(root, manifest["runtime"], candidate["source_id"], key):
        blocks.extend(
            (
                "Runtime record (provider messages omitted)",
                json.dumps(_safe_record(record), indent=2, ensure_ascii=False),
            )
        )
    for record in _evaluations(key, digest(files["analysis.json"])):
        blocks.extend(
            ("Evaluation record", json.dumps(record, indent=2, ensure_ascii=False))
        )
    # The cited transcript and its title are shown here too, and are as untrusted.
    return clean("\n\n".join(blocks))


def _safe_record(record):
    telemetry = record.get("telemetry")
    if isinstance(telemetry, dict):
        return record | {
            "telemetry": {
                key: value
                for key, value in telemetry.items()
                if key != "provider_message"
            }
        }
    return record
