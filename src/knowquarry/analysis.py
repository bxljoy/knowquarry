import json
import re
from dataclasses import dataclass
from pathlib import Path

from . import antigravity, claude_code, claude_plan, codex, resources, runtime
from .archive import (
    NOTES,
    Failure,
    bounded,
    checked_bundle,
    digest,
    encode,
    exists,
    inside,
    load,
    publish,
)
from .note_render import cleaned, learning_note

PACKAGE = Path(__file__).parent

# Execution limits, independent of billing. Model runs are never retried automatically.
DEFAULT_TIMEOUT = 600
MAX_TIMEOUT = 1800
RUNTIMES = {
    "antigravity": antigravity,
    "claude-code": claude_code,  # Earlier notes and settings only. It can't run.
    "claude-plan": claude_plan,
    "codex": codex,
}
KINDS = (
    "source_claim",
    "explanation",
    "background",
    "inference",
    "assumption",
    "open_question",
)
BUNDLE = ("analysis.json", "manifest.json", "validation.json", "learning-notes.md")
LANGUAGE_TAG = re.compile(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8}){0,3}")
SECTIONS = (
    "Overview",
    "Walkthrough",
    "Concepts",
    "Mechanism",
    "Trade-offs",
    "Application",
    "Limits",
    "Check",
    "Answer",
)


class InputTooLarge(Failure):
    """The transcript does not fit in one analysis."""


class ResultRejected(Failure):
    """The model answered, but its result does not satisfy the note contract."""

    code = "rejected"


@dataclass(frozen=True)
class Settings:
    profile: str
    timeout: float
    max_bytes: int = 512_000

    def __post_init__(self):
        if (
            self.profile not in ("general", "ai-engineering")
            or not 0 < self.timeout <= MAX_TIMEOUT
        ):
            raise Failure("Invalid profile or timeout")


def source_context(meta):
    """Caption metadata the model may use to judge transcript reliability. Nothing else."""
    language = meta.get("language")
    caption_type = meta.get("caption_type")
    return {
        "language": language
        if isinstance(language, str) and LANGUAGE_TAG.fullmatch(language)
        else None,
        "caption_type": caption_type
        if caption_type in ("manual", "auto", "unknown")
        else "unknown",
    }


def analyze(root, args):
    if args.candidate is not None:
        with runtime.exclusive_run(root, "Analysis"):
            return _analyze(root, args, None, None)
    adapter = RUNTIMES.get(args.provider)
    if adapter is None:
        raise Failure("Choose an AI engine first. Nothing was sent.")
    if adapter.UNAVAILABLE:
        raise adapter.failure(
            runtime.ErrorCode.ENGINE_UNAVAILABLE,
            f"{adapter.UNAVAILABLE} Nothing was sent.",
        )
    options = adapter.Options.from_args(args)
    with runtime.exclusive_run(root, adapter.LABEL):
        return _analyze(root, args, adapter, options)


@dataclass(frozen=True)
class Prepared:
    """One analysis request and the identity under which its result is stored."""

    meta: dict
    rows: list
    profile: dict
    skill: str
    context: dict
    request: bytes
    response: bytes | None
    manifest: dict
    target: Path

    def cached(self):
        """The stored result for exactly this request, verified, or None."""
        if not exists(self.target, NOTES):
            return None
        # Reuse immutable artifacts, including notes produced by an old renderer.
        files = checked_bundle(self.target, *BUNDLE)
        archived = json.loads(files["analysis.json"])
        report = validate(archived, self.meta["source_id"], self.rows)
        if (
            files["manifest.json"] != encode(self.manifest)
            or files["validation.json"] != encode(report)
            or (
                self.response is not None
                # Notes from version 0.4.0 and earlier were saved without cleaning.
                and cleaned(json.loads(self.response)) != cleaned(archived)
            )
        ):
            raise Failure("Archive integrity or metadata mismatch")
        return {
            "directory": str(self.target),
            "coverage": report["coverage"],
            "runtime": self.manifest["runtime"],
        }


def prepare(root, args, adapter, options):
    """Read the source and work out the request and its identity. Sends nothing."""
    config = Settings(args.profile, args.timeout)
    meta, rows = load(root, args.source_id)
    skill = "\n".join(
        (resources.skill_dir() / name).read_text()
        for name in ("SKILL.md", "contract.md")
    )
    profile = json.loads(
        (resources.profiles_dir() / (config.profile + ".yaml")).read_bytes()
    )
    output_language = getattr(args, "output_language", "source")
    if output_language != "source":
        if not LANGUAGE_TAG.fullmatch(output_language):
            raise Failure("Invalid output language")
        profile["output_language"] = output_language
    context = {
        "source_id": args.source_id,
        "source": source_context(meta),
        "segments": rows,
    }
    request = encode({**context, "profile": profile, "skill": skill})
    if len(request) > config.max_bytes:
        raise InputTooLarge("Analysis input too large, no truncation performed")
    response = bounded(args.candidate, 512_000) if args.candidate else None
    key = meta["raw_sha256"]
    manifest = {
        "runtime": "local candidate" if response is not None else args.provider,
        "source_id": args.source_id,
        "profile": profile,
        "skill_sha256": digest(skill.encode()),
        "request_sha256": digest(request),
        "model": None,
        "normalization_version": 1,
        # Historical key field: changing presentation must not invalidate inference.
        "renderer_version": 1,
        "response_sha256": digest(response) if response is not None else None,
        "worker_sha256": None,
        "metadata_sha256": digest(encode(meta)),
    }
    if adapter:
        details = options.details()
        manifest.update(
            {
                "model": options.model,
                "auth_mode": details["auth_mode"],
                "max_budget_usd": details["requested_budget_usd"],
                # Historical field name. Adapters now declare this value themselves.
                "worker_sha256": adapter.IDENTITY,
            }
        )
        if options.reasoning_effort is not None:
            manifest["requested_reasoning_effort"] = options.reasoning_effort
    target = inside(root, "analyses", key, digest(encode(manifest)))
    return Prepared(
        meta, rows, profile, skill, context, request, response, manifest, target
    )


def _analyze(root, args, adapter, options):
    prepared = prepare(root, args, adapter, options)
    parts = prepared.target, prepared.meta, prepared.rows, prepared.manifest
    if (stored := prepared.cached()) is not None:
        return stored
    if prepared.response is not None:
        return _save(*parts, json.loads(prepared.response))
    with runtime.record_run(
        root,
        args.provider,
        prepared.target.name,
        args.source_id,
        options.details(),
        options.empty_telemetry(),
        getattr(args, "cancel", None),
    ) as run:
        candidate = adapter.analyze(
            options,
            prepared.profile,
            prepared.skill,
            prepared.context,
            args.timeout,
            run,
        )
        outcome = _save(*parts, candidate)
        return outcome | ({"notice": run.notice} if run.notice else {})


def _save(target, meta, rows, manifest, candidate):
    runtime_name = manifest["runtime"]
    # Cleaned, not rejected: a stray control character must not waste a paid model call.
    candidate = cleaned(candidate)
    try:
        report = validate(candidate, meta["source_id"], rows)
    except Failure as exc:
        raise ResultRejected(str(exc)) from None
    note = learning_note(meta, candidate).encode()
    publish(
        target,
        {
            "manifest.json": encode(manifest),
            "analysis.json": encode(candidate),
            "validation.json": encode(report),
            "learning-notes.md": note,
        },
    )
    return {
        "directory": str(target),
        "coverage": report["coverage"],
        "runtime": runtime_name,
    }


# What a rejected result gets wrong. These texts reach the screen and run.json, so they
# use only fixed words, positions and counts, never anything the model wrote.
def _field_problems(data, wanted):
    missing = [name for name in wanted if name not in data]
    unexpected = len(data.keys() - set(wanted))
    if missing:
        yield f"missing {', '.join(missing)}"
    if unexpected:
        yield f"{unexpected} unexpected field{'s' if unexpected > 1 else ''}"


def _outer_problems(data, source_id):
    if not isinstance(data, dict):
        yield "not a JSON object"
        return
    yield from _field_problems(data, ("schema_version", "source_id", "items"))
    if "schema_version" in data and (
        type(data["schema_version"]) is not int or data["schema_version"] != 1
    ):
        yield "schema_version is not the number 1"
    if "source_id" in data and data["source_id"] != source_id:
        yield "source_id is not the one of this transcript"
    if "items" in data and not isinstance(data["items"], list):
        yield "items is not a list"
    elif "items" in data and not data["items"]:
        yield "items is empty"


def _item_problems(item):
    if not isinstance(item, dict):
        yield "not a JSON object"
        return
    section, kind = item.get("section"), item.get("kind")
    span = ("span",) if section == "Walkthrough" else ()
    yield from _field_problems(item, ("section", "kind", "text", "refs", *span))
    if "section" in item and section not in SECTIONS:
        yield "unknown section"
    if "kind" in item and kind not in KINDS:
        yield "unknown kind"
    elif section == "Check" and kind != "open_question":
        yield "a Check item must be an open_question"
    elif section == "Answer" and kind == "open_question":
        yield "an Answer item can't be an open_question"
    if "text" in item and not isinstance(item["text"], str):
        yield "text is not a string"
    elif "text" in item and not item["text"].strip():
        yield "text is empty"


def _citation_problems(refs, positions):
    if not isinstance(refs, list) or any(not isinstance(s, str) for s in refs):
        yield "refs is not a list of segment IDs"
        return
    if not refs:
        yield "refs is empty"
    if unknown := len({s for s in refs if s not in positions}):
        yield f"{unknown} cited segment{'s do' if unknown > 1 else ' does'} not exist"
    if len(set(refs)) != len(refs):
        yield "a segment is cited twice"


def _span_problems(item, positions, last):
    """`last` is the position where the Walkthrough item before this one ended."""
    span = item["span"]
    if item["kind"] != "source_claim":
        yield "a Walkthrough item must be a source_claim"
    if (
        not isinstance(span, list)
        or len(span) != 2
        or any(not isinstance(s, str) for s in span)
    ):
        yield "span is not a list of two segment IDs"
        return
    if any(s not in positions for s in span):
        yield "span names a segment that does not exist"
        return
    a, b = map(positions.get, span)
    if a > b:
        yield "span ends before it starts"
        return
    if a <= last:
        yield "span starts before the previous one ended"
    if outside := sum(not a <= positions[s] <= b for s in item["refs"]):
        yield f"{outside} cited segment{'s are' if outside > 1 else ' is'} outside the span"


def _require(problems, what):
    if found := "; ".join(problems):
        raise Failure(f"{what}: {found}.")


def validate(data, source_id, rows):
    _require(_outer_problems(data, source_id), "Invalid candidate schema or source")
    positions = {row["id"]: i for i, row in enumerate(rows)}
    present = set()
    covered = set()
    cited = set()
    last = -1
    for number, item in enumerate(data["items"], 1):
        _require(_item_problems(item), f"Invalid item {number}")
        where = f"in item {number}, {item['section']}"
        present.add(item["section"])
        refs = item["refs"]
        _require(_citation_problems(refs, positions), f"Invalid citation {where}")
        cited.update(refs)
        if item["section"] == "Walkthrough":
            _require(_span_problems(item, positions, last), f"Invalid span {where}")
            a, b = map(positions.get, item["span"])
            covered.update(range(a, b + 1))
            last = b
    missing = [s for s, i in positions.items() if i not in covered]
    absent = [s for s in SECTIONS if s not in present]
    return {
        "coverage": "partial" if missing or absent else "complete",
        "semantic_review": "unreviewed",
        "total": len(rows),
        "covered": len(covered),
        "unique_citations": len(cited),
        "uncovered": missing,
        "missing_sections": absent,
    }
