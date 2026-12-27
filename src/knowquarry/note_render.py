"""Note text made safe to show, and deterministic views of a validated candidate."""

import re
from urllib.parse import urlsplit

from .archive import plain, stamp

# A terminal acts on control characters instead of showing them. Line breaks and tabs stay.
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
# These show text in another order than it is stored. Unlike `answers.CONTROL`, this leaves
# joiners and direction marks (U+200B to U+200F): Persian words and emoji need them.
BIDI = re.compile(r"[\u202a-\u202e\u2066-\u2069]")
# For a statement from an earlier version with nothing left to read once cleaned.
UNREADABLE = "(This statement has no readable text.)"

HEADINGS = {
    "Overview": "What you’ll learn",
    "Walkthrough": "The argument",
    "Concepts": "Core concepts",
    "Mechanism": "How it works",
    "Trade-offs": "Design trade-offs",
    "Application": "Try it in practice",
    "Limits": "Limitations and uncertainty",
    "Check": "Review questions",
    "Answer": "Takeaways and worked answers",
}


def clean(text):
    """The text without characters that act on the display. Every visible one is kept."""
    return CONTROL.sub(" ", BIDI.sub("", text.replace("\r\n", "\n")))


def cleaned(candidate):
    """A candidate with clean item text. Anything malformed is left for validation."""
    if not isinstance(candidate, dict) or not isinstance(candidate.get("items"), list):
        return candidate
    return candidate | {
        "items": [
            item | {"text": clean(item["text"])}
            if isinstance(item, dict) and isinstance(item.get("text"), str)
            else item
            for item in candidate["items"]
        ]
    }


def paragraph(text):
    # Candidates are plain text. Don't let their text create Markdown blocks or links.
    return re.sub(
        r"^(#{1,6}|[-+]|[0-9]+[.)])(?= )",
        lambda match: match[0][:-1] + "\\" + match[0][-1],
        plain(clean(text)),
    )


def source_url(origin):
    if (
        not isinstance(origin, str)
        or re.search(r"[\s<>\\]", origin)
        or clean(origin) != origin
    ):
        return None
    try:
        url = urlsplit(origin)
        if (
            url.scheme in ("http", "https")
            and url.hostname
            and not url.username
            and not url.password
        ):
            return origin
    except ValueError:
        pass
    return None


def learning_note(meta, candidate, *, preview=False):
    origin = meta.get("origin")
    url = source_url(origin)
    attribution = (
        "[Original source](<" + url + ">)"
        if url
        else paragraph(origin or "Local transcript")
    )
    lines = ["# " + paragraph(meta["title"]), "Based on: " + attribution + "."]
    if preview:
        lines.append("Extracts only. This preview does not explain the material.")
    elif meta.get("caption_type") == "auto":
        lines.append(
            "This note is based on automatic captions, which may mishear names or technical terms."
        )
    for section, heading in HEADINGS.items():
        items = [item for item in candidate["items"] if item["section"] == section]
        if not items:
            continue
        lines.append("## " + heading)
        for item in items:
            # Citations count paragraphs, and Markdown drops an empty one.
            text = paragraph(item["text"]) or UNREADABLE
            if item["kind"] == "background":
                text = "For context, outside the source: " + text
            elif item["kind"] == "assumption":
                text = "This reasoning rests on an unverified premise: " + text
            # Keep explicit qualifications already in the prose. Distinguish an
            # unattributed inference without making every paragraph a labeled unit.
            elif item["kind"] == "inference" and section not in (
                "Application",
                "Limits",
                "Answer",
            ):
                text = "One interpretation: " + text
            lines.append(text)
    return "\n\n".join(lines) + "\n"


def evidence_text(candidate, rows):
    by_id = {row["id"]: row for row in rows}
    lines = []
    cited = set()
    for index, item in enumerate(candidate["items"], 1):
        lines.append(f"{index}. {item['section']} · {item['kind']}")
        lines.append(item["text"])
        if "span" in item:
            lines.append("Declared span: " + "–".join(item["span"]))
        lines.append("Evidence: " + ", ".join(item["refs"]))
        lines.append("")
        cited.update(item["refs"])
    lines.append("Referenced transcript segments")
    for sid, row in by_id.items():
        if sid in cited:
            times = (
                f" · {stamp(row['start_ms'])}–{stamp(row['end_ms'])}"
                if row["start_ms"] is not None
                else " · untimed"
            )
            lines.append(f"{sid}{times}\n{row['text']}\n")
    return "\n".join(lines)
