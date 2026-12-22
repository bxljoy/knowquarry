"""Small, content-addressed, append-only local archive."""

import html
import json
import re
import stat
import tempfile
from hashlib import sha256
from pathlib import Path

# Optional per-source normalizers, recorded in metadata. Sources without one keep the
# original parsing exactly, so earlier archives regenerate byte-identical artifacts.
YOUTUBE_VTT = "youtube-vtt-1"
YOUTUBE_ASR_VTT = "youtube-asr-vtt-1"
NORMALIZERS = (None, YOUTUBE_VTT, YOUTUBE_ASR_VTT)
TAG = re.compile(r"<[^>]*>")
# What the folders hold, as named in messages about access.
TRANSCRIPTS, NOTES = "transcripts", "learning notes"


class Failure(Exception):
    """Only fixed, user-safe diagnostics belong here."""


class Unavailable(Failure):
    """Something may well be there, but it can't be read. Never treat it as missing."""

    def __init__(self, what):
        super().__init__(
            f"KnowQuarry could not read the {what}. Check access to the workspace "
            "folder, then try again."
        )


def digest(raw):
    return sha256(raw).hexdigest()


def encode(data):
    return (
        json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
        + "\n"
    ).encode()


def _mode(path):
    """The type of what is here, or None if there is nothing. Refused access raises.

    Not exists() or is_dir(): since Python 3.14 they call a refusal "nothing there".
    """
    try:
        return path.stat().st_mode
    except (FileNotFoundError, NotADirectoryError):
        return None


def is_folder(path, what):
    """Whether this is a folder. `what` names its contents if that can't be told."""
    try:
        return stat.S_ISDIR(_mode(path) or 0)
    except OSError as exc:
        raise Unavailable(what) from exc


def exists(path, what):
    """Whether anything is here, usable or not. A file on the way to it is a Failure."""
    try:
        path.stat()
        return True
    except FileNotFoundError:
        return False
    except NotADirectoryError:
        raise Failure(f"The place for the {what} is not a folder.") from None
    except OSError as exc:
        raise Unavailable(what) from exc


def entries(folder, what):
    """What is in this folder, sorted. A missing folder is empty, a refused one is not.

    Not glob(): it finds nothing in a folder it may not read.
    """
    try:
        return sorted(folder.iterdir())
    except FileNotFoundError:
        return []
    except NotADirectoryError:
        raise Failure(f"The place for the {what} is not a folder.") from None
    except OSError as exc:
        raise Unavailable(what) from exc


def bounded(path, limit=2_000_000):
    if path.is_symlink() or not stat.S_ISREG(_mode(path) or 0):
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


def checked_bundle(path, *names):
    checks = json.loads(bounded(inside(path, "checksums.json")))
    files = {name: bounded(inside(path, name)) for name in names}
    if any(checks.get(name) != digest(raw) for name, raw in files.items()):
        raise Failure("Archive integrity or metadata mismatch")
    return files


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


def youtube_vtt(body):
    """WebVTT cues split on empty lines only, as the WebVTT parser does.

    YouTube's files contain whitespace-only lines inside cues, which the general
    parser above would treat as cue boundaries. Yields (start, end, lines, index).
    """
    blocks = re.split(r"\n\n+", body)
    header = blocks.pop(0)
    if not re.fullmatch(r"WEBVTT(?:[ \t].*)?(?:\n.*)*", header) or "-->" in header:
        raise Failure("Invalid WebVTT header")
    index = 0
    for block in blocks:
        lines = block.split("\n")
        if re.match(r"^(?:NOTE|STYLE|REGION)(?:\s|$)", lines[0]):
            continue
        if "-->" not in lines[0]:
            lines.pop(0)
        if not lines or any("-->" in line for line in lines[1:]):
            raise Failure("Invalid caption block")
        match = re.fullmatch(r"(\S+)\s+-->\s+(\S+)(?:\s+.*)?", lines[0])
        if not match:
            raise Failure("Invalid timestamp")
        index += 1
        a, b = (millis(t, ".vtt") for t in match.groups())
        yield a, b, lines[1:], index


def youtube_manual(body):
    for a, b, lines, index in youtube_vtt(body):
        text = "\n".join(line for line in lines if line.strip())
        if text:  # A cue with no text carries nothing to cite.
            yield a, b, text, str(index)


def youtube_asr(body):
    """Collapse YouTube's rolling automatic captions without changing their words.

    Each cue repeats the previous line above the new one, and short transitional cues
    repeat it again. A line is kept the first time it appears, with the times of that
    cue; an identical consecutive line is a repeat. Inline word timings and styling tags
    are removed. The original file stays archived, and raw_cue_ids point into it.
    """
    last = None
    for a, b, lines, index in youtube_vtt(body):
        part = 0
        for line in lines:
            text = " ".join(html.unescape(TAG.sub("", line)).split())
            if not text or text == last:
                continue
            last = text
            part += 1
            yield a, b, text, str(index) if part == 1 else f"{index}.{part}"


def segment_id(position):
    """The archived ID of the segment at this zero-based position."""
    return f"s{position + 1:04}"


def segments(raw, ext, normalizer=None):
    body = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not body or "\0" in body:
        raise Failure("Empty or invalid text")
    if normalizer not in NORMALIZERS or (normalizer and ext != ".vtt"):
        raise Failure("Unsupported normalizer")
    if normalizer == YOUTUBE_VTT:
        cues = youtube_manual(body)
    elif normalizer == YOUTUBE_ASR_VTT:
        cues = youtube_asr(body)
    elif ext in (".txt", ".md"):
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
                "id": segment_id(i - 1),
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
    rows = segments(raw, ext, meta.get("normalizer"))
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


def store(root, raw, fields):
    """Archive raw bytes under their SHA-256 with the given descriptive fields."""
    key = digest(raw)
    folder = inside(root, "sources", "local", key)
    meta = {
        "source_id": "local:" + key,
        "raw_sha256": key,
        "normalization_version": 1,
        **fields,
    }
    publish(folder, artifacts(raw, meta))
    return {"directory": str(folder), "source_id": meta["source_id"]}


def ingest(root, args):
    raw = bounded(args.path)
    return store(
        root,
        raw,
        {
            "origin": args.origin,
            "format": args.path.suffix.lower(),
            "title": args.title or args.path.stem,
            "language": args.language,
            "caption_type": args.caption_type,
        },
    )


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
