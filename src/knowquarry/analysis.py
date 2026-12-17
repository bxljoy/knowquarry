import json
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import claude_code, codex, resources, runtime
from .archive import (
    Failure,
    bounded,
    digest,
    encode,
    inside,
    load,
    plain,
    publish,
    stamp,
)

PACKAGE = Path(__file__).parent
# Execution limits, independent of billing. Model runs are never retried automatically.
DEFAULT_TIMEOUT = 600
MAX_TIMEOUT = 1800
RUNTIMES = {"claude-code": claude_code, "codex": codex}
KINDS = (
    "source_claim",
    "explanation",
    "background",
    "inference",
    "assumption",
    "open_question",
)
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


def mock(request, timeout):
    with tempfile.TemporaryDirectory() as task:
        try:
            proc = subprocess.run(
                [sys.executable, "-I", PACKAGE / "mock.py"],
                input=request,
                capture_output=True,
                check=False,
                cwd=task,
                env={"HOME": task},
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            raise Failure("Runtime timeout") from None
        if proc.returncode:
            raise Failure("Mock runtime failed")
        return json.loads(proc.stdout)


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
    adapter = RUNTIMES.get(args.provider) if args.candidate is None else None
    if adapter is None:
        return _analyze(root, args, None, None)
    options = adapter.Options.from_args(args)
    with runtime.exclusive_run(root, adapter.LABEL):
        return _analyze(root, args, adapter, options)


def _analyze(root, args, adapter, options):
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
        raise Failure("Analysis input too large, no truncation performed")
    response = bounded(args.candidate, 512_000) if args.candidate else None
    runtime_name = "local candidate" if response is not None else args.provider
    key = meta["raw_sha256"]
    manifest = {
        "runtime": runtime_name,
        "source_id": args.source_id,
        "profile": profile,
        "skill_sha256": digest(skill.encode()),
        "request_sha256": digest(request),
        "model": None,
        "normalization_version": 1,
        "renderer_version": 1,
        "response_sha256": digest(response) if response is not None else None,
        "worker_sha256": digest((PACKAGE / "mock.py").read_bytes())
        if response is None
        else None,
        "metadata_sha256": digest(encode(meta)),
    }
    if adapter:
        details = options.details()
        manifest.update(
            {
                "model": options.model,
                "auth_mode": details["auth_mode"],
                "max_budget_usd": details["requested_budget_usd"],
                "worker_sha256": digest(Path(adapter.__file__).read_bytes()),
            }
        )
    target = inside(root, "analyses", key, digest(encode(manifest)))
    if response is not None:
        candidate = json.loads(response)
    elif target.exists():
        candidate = json.loads(bounded(inside(target, "analysis.json")))
    elif adapter:
        with runtime.record_run(
            root,
            args.provider,
            target.name,
            args.source_id,
            options.details(),
            options.empty_telemetry(),
        ) as run:
            candidate = adapter.analyze(
                options, profile, skill, context, config.timeout, run
            )
            return _save(target, meta, rows, manifest, candidate)
    else:
        candidate = mock(request, config.timeout)
    return _save(target, meta, rows, manifest, candidate)


def _save(target, meta, rows, manifest, candidate):
    runtime_name = manifest["runtime"]
    report = validate(candidate, meta["source_id"], rows)
    note = render(
        meta, rows, candidate, report, runtime_name, manifest["profile"]["name"]
    )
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


def validate(data, source_id, rows):
    if (
        not isinstance(data, dict)
        or set(data) != {"schema_version", "source_id", "items"}
        or type(data["schema_version"]) != int
        or data["schema_version"] != 1
        or data["source_id"] != source_id
        or not isinstance(data["items"], list)
        or not data["items"]
    ):
        raise Failure("Invalid candidate schema or source")
    positions = {row["id"]: i for i, row in enumerate(rows)}
    present = set()
    covered = set()
    cited = set()
    last = -1
    for item in data["items"]:
        if not isinstance(item, dict):
            raise Failure("Invalid item")
        section = item.get("section")
        fields = {"section", "kind", "text", "refs"}
        if section == "Walkthrough":
            fields.add("span")
        if (
            set(item) != fields
            or section not in SECTIONS
            or item["kind"] not in KINDS
            or (section == "Check" and item["kind"] != "open_question")
            or (section == "Answer" and item["kind"] == "open_question")
            or not isinstance(item["text"], str)
            or not item["text"].strip()
        ):
            raise Failure("Invalid item")
        present.add(section)
        refs = item["refs"]
        if (
            not isinstance(refs, list)
            or not refs
            or any(not isinstance(s, str) or s not in positions for s in refs)
            or len(set(refs)) != len(refs)
        ):
            raise Failure("Invalid citation")
        cited.update(refs)
        if section == "Walkthrough":
            span = item["span"]
            if (
                not isinstance(span, list)
                or len(span) != 2
                or any(not isinstance(s, str) or s not in positions for s in span)
                or item["kind"] != "source_claim"
            ):
                raise Failure("Invalid span")
            a, b = map(positions.get, span)
            if not last < a <= b or any(not a <= positions[s] <= b for s in refs):
                raise Failure("Invalid span order or citation")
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


def render(meta, rows, data, report, runtime, profile):
    key = meta["raw_sha256"]
    transcript = f"../../../sources/local/{key}/transcript.md"
    times = {r["id"]: stamp(r["start_ms"]) for r in rows}

    def link(s):
        label = f"{s} {times[s]}".strip()
        return f"[{label}]({transcript}#{s})"

    lines = [
        "# " + plain(meta["title"]),
        f"**{runtime}** · {profile} · {report['coverage']} · semantics unreviewed",
        f"Source · {plain(meta['origin'] or 'Local file')}",
        f"[Transcript]({transcript}) · {meta['caption_type']} captions · {plain(meta['language'] or 'language unknown')} · visuals unavailable",
        f"Declared walkthrough coverage {report['covered']}/{report['total']} segments. {report['unique_citations']} distinct citations.",
    ]
    if runtime == "mock":
        lines.append("Extracts only. This offline mock does not explain the material.")
    if report["coverage"] == "partial":
        lines.append("Incomplete note. See [coverage gaps](validation.json).")
    for section in SECTIONS:
        items = [i for i in data["items"] if i["section"] == section]
        if items:
            lines.append("## " + section)
        for item in items:
            links = " · ".join(map(link, item["refs"]))
            kind = item["kind"].replace("_", " ").capitalize()
            lines.append(f"**{kind}** · {plain(item['text'])}  \n{links}")
    return ("\n\n".join(lines) + "\n").encode()
