"""Private, bounded run records for the Claude Code adapter."""

import math
import os
import re
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

from .archive import Failure, encode, inside

STDERR_LIMIT = 8192
MODEL_IDENTIFIER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}")
TOKEN_FIELDS = (
    "input_tokens",
    "output_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
)
MODEL_TOKEN_FIELDS = (
    "inputTokens",
    "outputTokens",
    "cacheReadInputTokens",
    "cacheCreationInputTokens",
)


def _number(value):
    if type(value) is int and value >= 0:
        return value
    if type(value) is float and math.isfinite(value) and value >= 0:
        return value
    return None


def _counts(data, fields):
    if not isinstance(data, dict):
        return None
    return {
        name: data[name]
        for name in fields
        if type(data.get(name)) is int and data[name] >= 0
    }


def _model_identifier(value, key):
    return (
        isinstance(value, str)
        and MODEL_IDENTIFIER.fullmatch(value) is not None
        and key not in value
    )


def telemetry(envelope, key):
    model_usage = envelope.get("modelUsage")
    models = None
    if isinstance(model_usage, dict):
        models = {}
        for model, detail in model_usage.items():
            counts = _counts(detail, MODEL_TOKEN_FIELDS)
            if not _model_identifier(model, key) or counts is None:
                continue
            canonical = detail.get("canonicalModel")
            models[model] = {
                **counts,
                "costUSD": _number(detail.get("costUSD")),
                "canonicalModel": canonical
                if _model_identifier(canonical, key)
                else None,
            }
    return {
        "total_cost_usd": _number(envelope.get("total_cost_usd")),
        "duration_ms": _number(envelope.get("duration_ms")),
        "duration_api_ms": _number(envelope.get("duration_api_ms")),
        "usage": _counts(envelope.get("usage"), TOKEN_FIELDS),
        "model_usage": models,
    }


@dataclass
class RunDiagnostics:
    telemetry: dict | None = None
    stderr: bytes = b""
    stderr_truncated: bool = False
    exit_code: int | None = None

    def capture_stderr(self, raw, key, total):
        # Look beyond the cutoff so an API key crossing that boundary is redacted.
        end = min(len(raw), STDERR_LIMIT)
        offset = 0
        redacted = bytearray()
        while (match := raw.find(key, offset)) != -1 and match < end:
            redacted.extend(raw[offset:match])
            redacted.extend(b"[REDACTED]")
            offset = match + len(key)
        redacted.extend(raw[offset:end])
        self.stderr = bytes(redacted[:STDERR_LIMIT])
        self.stderr_truncated = total > STDERR_LIMIT or len(redacted) > STDERR_LIMIT


@contextmanager
def record_run(root, analysis_key, source_id, model, budget_usd):
    parent = inside(root, ".knowquarry", "claude-code")
    parent.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="run-", dir=parent))

    def write_record(state, **details):
        draft = directory / "run.tmp"
        draft.write_bytes(
            encode(
                {
                    "source_id": source_id,
                    "analysis_key": analysis_key,
                    "requested_model": model,
                    "requested_budget_usd": budget_usd,
                    "started_at": started_at,
                    "state": state,
                    **details,
                }
            )
        )
        os.replace(draft, directory / "run.json")

    started_at = datetime.now(UTC).isoformat()
    started = monotonic()
    record = RunDiagnostics()
    write_record("started")
    state = "interrupted"
    try:
        yield record
        state = "published"
    except Failure as exc:
        state = getattr(exc, "code", "rejected")
        raise Failure(
            f"{exc} Private diagnostics: {directory.relative_to(root)}"
        ) from None
    finally:
        if state != "published" and record.stderr:
            (directory / "stderr.txt").write_bytes(record.stderr)
        write_record(
            state,
            local_wall_ms=round((monotonic() - started) * 1000),
            exit_code=record.exit_code,
            telemetry=record.telemetry
            if record.telemetry is not None
            else telemetry({}, ""),
            stderr_truncated=record.stderr_truncated,
        )
