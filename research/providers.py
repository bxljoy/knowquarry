"""Offline-only Phase 0 experiment. Pass a directory containing direct/ and notes/ venvs."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
import json
import subprocess
import sys

from probe import cases, fixture, parse, score, sha256


def run(argv, folder):
    start = perf_counter()
    result = subprocess.run(argv, cwd=folder, capture_output=True, timeout=30,
                            env={"HOME": str(folder), "PATH": "/usr/bin:/bin",
                                 "LANG": "en_US.UTF-8", "PYTHONNOUSERSITE": "1"})
    return result, dict(rc=result.returncode, ms=round(1000*(perf_counter()-start)))


def compare(envs, folder, name, source, gold):
    return compare_body(envs, folder, name, source, gold, fixture(name, source))


def compare_body(envs, folder, name, source, gold, body, publisher=False):
    auto = ".auto." in name
    ext = name.split(".")[-1]
    empty = name == "no-tracks.json"
    # No remote caption URLs. The media placeholder is never downloaded.
    info = dict(id="sample", title="fixture", url="https://invalid.invalid/media.mp4",
                ext="mp4", extractor="fixture", extractor_key="fixture")
    if not empty:
        info["automatic_captions" if auto else "subtitles"] = {
            "en": [dict(ext=ext, data=body)]}
    (folder/"input.json").write_text(json.dumps(info))
    result, direct = run([envs/"direct/bin/yt-dlp", "--ignore-config", "--no-plugin-dirs",
                          "--skip-download", "--write-subs", "--write-auto-subs",
                          "--sub-langs", "en", "--load-info-json", "input.json",
                          "-o", "out.%(ext)s"], folder)
    assert result.returncode == 0, result.stderr
    record = dict(case=name, sha256=sha256(body.encode()).hexdigest(), direct=direct)
    if empty:
        assert not list(folder.glob("out.*"))
        direct["status"] = "no_sidecar"
        record["notes"] = None
        return record
    sidecar = folder/f"out.en.{ext}"
    assert sidecar.read_bytes() == body.encode()
    direct["byte_exact"] = True
    if publisher:
        direct["input_intervals"] = len(source)
    else:
        status, cues = parse(sidecar)
        direct["probe_status"] = status
    if gold and not publisher:
        assert cues == source
        direct["aligned"] = len(cues)
    # Restore known origin in the filename as required by the notes tool.
    local = folder/name
    local.write_bytes(body.encode())
    result, notes = run([envs/"notes/bin/youtube-transcript-notes", local,
                         "--no-cache", "--format", "jsonl"], folder)
    assert result.returncode == 0, result.stderr
    assert local.read_bytes() == body.encode()
    rows = [json.loads(line) for line in result.stdout.splitlines()]
    bounds = [(round(r["start"]*1000), round(r["end"]*1000)) for r in rows]
    notes.update(input_unchanged=True, passages=len(rows), tier=rows[0]["tier"],
                 language=rows[0]["language"], unique_ids=len({r["id"] for r in rows}),
                 first_ms=bounds[0][0], last_ms=bounds[-1][1])
    if gold:
        notes.update(score(" ".join(r["text"] for r in rows).split(), gold))
        notes["matching_cue_intervals"] = len(set(bounds) & {(a,b) for a,b,_ in source})
    if publisher:
        # Post-hoc diagnostic only. The strict score above remains primary.
        def lexical(tokens):
            return [t.replace("[INAUDIBLE]", "(inaudible)") for t in tokens
                    if t not in {"PROFESSOR:", "AUDIENCE:", "[coughing]"}]
        observed = " ".join(r["text"] for r in rows).split()
        notes["lexical_exact"] = lexical(gold.split()) == lexical(observed)
        notes["speaker_passages"] = sum(bool(r.get("speaker")) for r in rows)
    record["notes"] = notes
    return record


if __name__ == "__main__":
    for name, source, gold in cases():
        if name.endswith((".vtt", ".srt", ".json")) and source is not None:
            with TemporaryDirectory() as tmp:
                print(json.dumps(compare(Path(sys.argv[1]).resolve(), Path(tmp), name, source, gold)))
