"""Small, content-addressed, append-only local archive."""

import json
import re
import tempfile
from hashlib import sha256
from pathlib import Path


class Failure(Exception):
    """Only fixed, user-safe diagnostics belong here."""


def digest(raw):
    return sha256(raw).hexdigest()


def encode(data):
    return (
        json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
        + "\n"
    ).encode()


def bounded(path, limit=2_000_000):
    if path.is_symlink() or not path.is_file():
        raise Failure("Expected a regular local file")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise Failure("Input too large, no truncation performed")
    return raw


def inside(root, *names):
    path = root.joinpath(*names)
    if path.resolve() != path:
        raise Failure("Unsafe workspace path")
    return path


def publish(path, files):
    files = {
        **files,
        "checksums.json": encode({k: digest(v) for k, v in files.items()}),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        for name, raw in files.items():
            if bounded(inside(path, name), len(raw)) != raw:
                raise Failure("Archive integrity or metadata mismatch")
        return
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        for name, raw in files.items():
            output = Path(tmp) / name
            output.write_bytes(raw)
            output.chmod(0o400)
        Path(tmp).rename(path)


def stamp(ms):
    if ms is None:
        return ""
    return (
        f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"
    )


def plain(text):
    # Escape active Markdown and HTML in untrusted fields.
    return re.sub(r"([\\`*_<>\[\]~|&])", r"\\\1", " ".join(text.split()))


def millis(value, ext):
    sep = r"\." if ext == ".vtt" else ","
    if not re.fullmatch(
        r"(?:[0-9]{2,}:)?[0-5][0-9]:[0-5][0-9]" + sep + r"[0-9]{3}", value
    ):
        raise Failure("Invalid timestamp")
    *hours, m, s, ms = map(int, re.split("[:,.]", value))
    return (((hours or [0])[0] * 60 + m) * 60 + s) * 1000 + ms


def captions(body, ext):
    blocks = re.split(r"\n[ \t]*\n+", body)
    if ext == ".vtt":
        header = blocks.pop(0)
        if not re.fullmatch(r"WEBVTT(?:[ \t].*)?(?:\n.*)*", header) or "-->" in header:
            raise Failure("Invalid WebVTT header")
    for block in blocks:
        lines = block.splitlines()
        if ext == ".vtt" and re.match(r"^NOTE(?:\s|$)", block):
            continue
        if "-->" not in lines[0]:
            lines.pop(0)
        if len(lines) < 2 or any("-->" in line for line in lines[1:]):
            raise Failure("Invalid caption block")
        match = re.fullmatch(r"(\S+)\s+-->\s+(\S+)(?:\s+.*)?", lines[0])
        if not match:
            raise Failure("Invalid timestamp")
        a, b = (millis(t, ext) for t in match.groups())
        yield a, b, "\n".join(lines[1:]), None


def segments(raw, ext):
    body = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not body or "\0" in body:
        raise Failure("Empty or invalid text")
    if ext in (".txt", ".md"):
        cues = ((None, None, t, None) for t in re.split(r"\n[ \t]*\n+", body))
    elif ext in (".vtt", ".srt"):
        cues = captions(body, ext)
    elif ext == ".json":
        entries = json.loads(body)["segments"]
        if not isinstance(entries, list) or not all(
            isinstance(e, dict) for e in entries
        ):
            raise Failure("Invalid segment list")
        cues = ((e["startMs"], e["endMs"], e["text"], e.get("id")) for e in entries)
    else:
        raise Failure("Unsupported format")
    rows = []
    seen = set()
    for i, (a, b, t, original) in enumerate(cues, 1):
        if ext not in (".txt", ".md") and (
            type(a) != int
            or type(b) != int
            or not 0 <= a < b
            or (rows and a < rows[-1]["start_ms"])
        ):
            raise Failure("Invalid timestamp range")
        cue_id = str(i) if original is None else original
        if (
            not isinstance(t, str)
            or not t.strip()
            or not isinstance(cue_id, str)
            or not cue_id
            or cue_id in seen
        ):
            raise Failure("Invalid or duplicate cue")
        seen.add(cue_id)
        rows.append(
            {
                "id": f"s{i:04}",
                "start_ms": a,
                "end_ms": b,
                "text": t,
                "raw_cue_ids": [cue_id],
            }
        )
    if not rows:
        raise Failure("Missing captions")
    return rows


def artifacts(raw, meta):
    ext = meta["format"]
    rows = segments(raw, ext)
    lines = [f"# {plain(meta['title'])}"]
    for row in rows:
        lines.append(
            f"""<a id="{row["id"]}"></a>\n\n**{row["id"]} {stamp(row["start_ms"])}** {plain(row["text"])}"""
        )
    return {
        "original" + ext: raw,
        "metadata.json": encode(meta),
        "segments.json": encode(rows),
        "transcript.md": ("\n\n".join(lines) + "\n").encode(),
    }


def ingest(root, args):
    raw = bounded(args.path)
    key = digest(raw)
    folder = inside(root, "sources", "local", key)
    meta = {
        "origin": args.origin,
        "source_id": "local:" + key,
        "raw_sha256": key,
        "normalization_version": 1,
        "format": args.path.suffix.lower(),
        "title": args.title or args.path.stem,
        "language": args.language,
        "caption_type": args.caption_type,
    }
    publish(folder, artifacts(raw, meta))
    return {"directory": str(folder), "source_id": meta["source_id"]}


def load(root, source_id):
    if not re.fullmatch(r"local:[0-9a-f]{64}", source_id):
        raise Failure("Invalid source ID")
    key = source_id.split(":")[1]
    folder = inside(root, "sources", "local", key)
    metadata = bounded(inside(folder, "metadata.json"))
    checks = json.loads(bounded(inside(folder, "checksums.json")))
    if checks["metadata.json"] != digest(metadata):
        raise Failure("Metadata integrity mismatch")
    meta = json.loads(metadata)
    ext = meta["format"]
    if ext not in (".txt", ".md", ".srt", ".vtt", ".json"):
        raise Failure("Invalid archive format")
    raw = bounded(inside(folder, "original" + ext))
    if (
        digest(raw) != key
        or meta["raw_sha256"] != key
        or meta["source_id"] != source_id
        or meta["normalization_version"] != 1
    ):
        raise Failure("Source integrity mismatch")
    files = artifacts(raw, meta)
    publish(folder, files)
    return meta, json.loads(files["segments.json"])
