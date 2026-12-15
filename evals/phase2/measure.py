"""Recompute Phase 2 measurements from private artifacts and recorded judgments."""

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
VERSIONS = {
    "protocol_sha256": "dd36577889bed015bf401761969bcae8f71d361efa57688372f63b751964abfd",
    "schema_version": 1,
}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def tally(judgments):
    counts = Counter(judgments)
    return {key: counts[key] for key in ("supported", "mixed", "unsupported")}


def measure(archive, private, name, review):
    source = review["source"]
    source_dir = archive / "sources/local" / source
    metadata = read(source_dir / "metadata.json")
    original = source_dir / ("original" + metadata["format"])
    assert digest(original.read_bytes()) == source
    segments_raw = (source_dir / "segments.json").read_bytes()
    segments = json.loads(segments_raw)
    ids = {segment["id"] for segment in segments}
    assert ids and len(ids) == len(segments)

    summary_raw = (private / (name + "-summary.md")).read_bytes()
    summary = summary_raw.decode()
    sentences = re.split(r"(?<=[.!?])\s+", summary.strip())
    assert 130 <= len(summary.split()) <= 170
    assert len(sentences) == len(review["summary_audit"])
    for _, refs in review["summary_audit"]:
        assert refs and set(refs) <= ids

    guide = archive / "analyses" / source / review["guide"]
    guide_raw = (guide / "analysis.json").read_bytes()
    data = json.loads(guide_raw)
    manifest = read(guide / "manifest.json")
    assert manifest["profile"]["name"] == review["profile"]
    assert data["source_id"] == f"local:{source}"
    items = data["items"]
    for a_units, b_units in review["concepts"].values():
        assert all(1 <= i <= len(sentences) for i in a_units)
        assert all(1 <= i <= len(items) for i in b_units)
    claims = {
        index for index, item in enumerate(items, 1) if item["kind"] == "source_claim"
    }
    assert set(review["guide_mixed"]) <= claims
    refs = [ref for item in items for ref in item["refs"]]
    rendered = (guide / "learning-notes.md").read_text()
    links = re.findall(
        r"\[(s\d+) (\d\d+:\d\d:\d\d\.\d{3})\]\(([^)]+)#(s\d+)\)", rendered
    )
    assert [ref for ref, *_ in links] == refs
    assert set(refs) <= ids
    transcript = source_dir / "transcript.md"
    anchors = set(re.findall(r'<a id="(s\d+)"></a>', transcript.read_text()))
    starts = {segment["id"]: segment["start_ms"] for segment in segments}
    for ref, timestamp, target, anchor in links:
        hours, minutes, seconds, millis = map(int, re.split("[:.]", timestamp))
        actual_ms = ((hours * 60 + minutes) * 60 + seconds) * 1000 + millis
        assert ref == anchor and ref in anchors and actual_ms == starts[ref]
        assert (guide / target).resolve() == transcript.resolve()
    return {
        "source_sha256": source,
        "segments_sha256": digest(segments_raw),
        "segment_count": len(segments),
        "profile": review["profile"],
        "profile_sha256": digest(
            json.dumps(manifest["profile"], sort_keys=True).encode()
        ),
        "skill_sha256": manifest["skill_sha256"],
        "summary": {
            "sha256": digest(summary_raw),
            "words": len(summary.split()),
            "concepts": sum(bool(a) for a, _ in review["concepts"].values()),
            "source_units": tally(kind for kind, _ in review["summary_audit"]),
            "citation_occurrences": 0,
        },
        "guide": {
            "sha256": digest(guide_raw),
            "words": sum(len(item["text"].split()) for item in items),
            "concepts": sum(bool(b) for _, b in review["concepts"].values()),
            "source_units": tally(
                "mixed" if i in review["guide_mixed"] else "supported" for i in claims
            ),
            "citation_occurrences": len(refs),
            "resolved_citations": len(links),
            "distinct_citations": len(set(refs)),
        },
        "required_concepts": len(review["concepts"]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--archive", type=Path, default=Path.home() / "KnowledgeBase/KnowQuarry"
    )
    parser.add_argument("--private", required=True, type=Path)
    args = parser.parse_args()
    assert digest((HERE / "protocol.md").read_bytes()) == VERSIONS["protocol_sha256"]
    result = {
        **VERSIONS,
        "assessment_sha256": digest((HERE / "assessments.json").read_bytes()),
        "pairs": {
            name: measure(args.archive, args.private, name, review)
            for name, review in read(HERE / "assessments.json").items()
        },
    }
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
