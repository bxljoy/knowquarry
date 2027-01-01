"""Shared boundary for remote model runtimes: process, lock and private run records."""

import fcntl
import json
import math
import os
import re
import selectors
import signal
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from time import monotonic

from .archive import Failure, encode, inside

OUTPUT_LIMIT = 1_000_000
STDERR_LIMIT = 8192
VERSION_TIMEOUT = 30
CANCEL_POLL = 0.2
MODEL_IDENTIFIER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}")
# Account details that a provider's CLI may print. Names have no recognizable form.
EMAIL = re.compile(
    r"[\w.+%-]{1,64}(?:@|%40)[\w-]{1,63}(?:\.[\w-]{1,63})*\.[a-zA-Z]{2,63}"
)
ACCOUNT_ID = re.compile(
    r"\b(?:org|user|acct|account|proj)[-_][A-Za-z0-9_-]{8,}"
    r"|\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)
CUT_WORD = re.compile(r"[\w.+%@-]{1,254}\Z")
VERSION_TEXT = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._()+-]{0,79}")

EFFORT_LEVELS = ("minimal", "low", "medium", "high", "xhigh", "max", "ultra")


class ErrorCode(StrEnum):
    CONSENT_REQUIRED = "consent_required"
    INVALID_OPTIONS = "invalid_options"
    ENGINE_UNAVAILABLE = "engine_unavailable"
    EXECUTABLE_MISSING = "executable_missing"
    CREDENTIALS_MISSING = "credentials_missing"
    AUTH_MISMATCH = "auth_mismatch"
    AUTH_REJECTED = "auth_rejected"
    RUNTIME_OUTDATED = "runtime_outdated"
    BUSY = "busy"
    START_FAILED = "start_failed"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    OUTPUT_LIMIT = "output_limit"
    PROCESS_FAILED = "process_failed"
    INVALID_RESPONSE = "invalid_response"
    PROVIDER_ERROR = "provider_error"
    QUOTA_EXHAUSTED = "quota_exhausted"
    TOOL_USE_DETECTED = "tool_use_detected"
    INPUT_TOO_LARGE = "input_too_large"


class RuntimeFailure(Failure):
    def __init__(self, label: str, code: ErrorCode, message: str):
        self.code = code
        super().__init__(f"{label} [{code}] {message}")


REQUEST_LIMIT = 512_000  # A whole serialized request, as for a note.
# Instructions, and for Claude Code the schema, travel as one command-line argument.
# Linux accepts at most 131,072 bytes in one; this leaves room.
ARGUMENT_LIMIT = 120_000


@dataclass(frozen=True)
class Task:
    """One structured request to an engine, for any purpose.

    `instructions` say what to do and follow the adapter's own safety rules. `schema`
    describes the JSON object to return. `payload` is the untrusted input, sent on stdin.
    The caller validates the result against its own contract.

    `limit` bounds the whole serialized request: prompt, schema and stdin, in bytes.
    None leaves it to a caller that has already bounded its request in its own terms,
    as note analysis does (`analysis.Settings.max_bytes`). The argument limit always applies.
    """

    instructions: str
    schema: dict
    payload: dict
    limit: int | None = REQUEST_LIMIT

    def prepared(self, label, rules):
        """The prompt and stdin bytes, or a refusal before anything starts."""
        if not isinstance(self.instructions, str) or not self.instructions.strip():
            raise RuntimeFailure(
                label, ErrorCode.INVALID_OPTIONS, "A task needs instructions."
            )
        if not isinstance(self.schema, dict) or self.schema.get("type") != "object":
            raise RuntimeFailure(
                label, ErrorCode.INVALID_OPTIONS, "A task must ask for a JSON object."
            )
        if not isinstance(self.payload, dict):
            raise RuntimeFailure(
                label,
                ErrorCode.INVALID_OPTIONS,
                "A task's input must be a JSON object.",
            )
        try:
            prompt = (rules + self.instructions).encode()
            schema = json.dumps(self.schema, separators=(",", ":")).encode()
            payload = encode(self.payload)
        except (TypeError, ValueError, UnicodeError):
            raise RuntimeFailure(
                label, ErrorCode.INVALID_OPTIONS, "A task must be plain JSON and text."
            ) from None
        if max(len(prompt), len(schema)) > ARGUMENT_LIMIT or (
            self.limit is not None
            and len(prompt) + len(schema) + len(payload) > self.limit
        ):
            raise RuntimeFailure(
                label,
                ErrorCode.INPUT_TOO_LARGE,
                "The request is too large. Nothing was sent, and nothing was shortened.",
            )
        return prompt.decode(), payload


@dataclass(frozen=True)
class Prepared:
    """One request, ready to send. Each adapter's `prepare` builds it from a Task."""

    prompt: str  # Exactly as sent, the adapter's rules first.
    payload: bytes  # Exactly as sent on stdin, or inside the adapter's own framing.
    size: int  # The whole request in bytes: prompt, schema and payload.


def prepare(task, label, rules):
    """A request for an engine that takes the schema separately from the prompt."""
    prompt, payload = task.prepared(label, rules)
    schema = json.dumps(task.schema, separators=(",", ":")).encode()
    return Prepared(prompt, payload, len(prompt.encode()) + len(schema) + len(payload))


def number(value):
    if type(value) is int and value >= 0:
        return value
    if type(value) is float and math.isfinite(value) and value >= 0:
        return value
    return None


def counts(data, fields):
    if not isinstance(data, dict):
        return None
    return {
        name: data[name]
        for name in fields
        if type(data.get(name)) is int and data[name] >= 0
    }


def model_identifier(value, secret=""):
    return (
        isinstance(value, str)
        and MODEL_IDENTIFIER.fullmatch(value) is not None
        and not (secret and secret in value)
    )


def redact(raw: bytes, secret: bytes, limit: int) -> tuple[bytes, bool]:
    """Keep at most `limit` bytes, replacing exact secret matches, even across the cutoff."""
    end = min(len(raw), limit)
    if not secret:
        return bytes(raw[:end]), len(raw) > limit
    offset = 0
    redacted = bytearray()
    while (match := raw.find(secret, offset)) != -1 and match < end:
        redacted.extend(raw[offset:match])
        redacted.extend(b"[REDACTED]")
        offset = match + len(secret)
    redacted.extend(raw[offset:end])
    return bytes(redacted[:limit]), len(raw) > limit or len(redacted) > limit


def without_account_details(raw: bytes, limit: int, cut=False) -> bytes:
    """Remove email addresses and account IDs from text that already has no secret.

    If the text was cut, its last word may be part of one, so that word is dropped.
    """
    text = raw.decode(errors="replace")
    if cut:
        text = CUT_WORD.sub("", text)
    text = ACCOUNT_ID.sub("[ID]", EMAIL.sub("[EMAIL]", text))
    return text.encode()[:limit]


@dataclass
class RunDiagnostics:
    telemetry: dict | None = None
    stderr: bytes = b""
    stderr_truncated: bool = False
    exit_code: int | None = None
    runtime_version: str | None = None
    stderr_limit: int = STDERR_LIMIT
    cancel: object | None = None  # An optional threading.Event that stops the task.
    notice: str = ""  # Something the user must know, whether the task worked or not.

    def capture_stderr(self, raw, secret, total):
        self.stderr, truncated = redact(raw, secret, self.stderr_limit)
        self.stderr_truncated = truncated or total > self.stderr_limit


@contextmanager
def exclusive_run(
    root,
    label,
    name=".runtime.lock",
    message="Another remote task is active in this workspace.",
):
    # Keep cache lookup, the remote invocation and publication under one workspace lock,
    # so at most one remote task runs per workspace.
    with inside(root, name).open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeFailure(label, ErrorCode.BUSY, message) from None
        yield


@contextmanager
def task_directory(prefix):
    """A private per-task root with empty work, home and tmp directories."""
    with tempfile.TemporaryDirectory(prefix=prefix) as task:
        root = Path(task).resolve()
        for directory in ("work", "home", "tmp"):
            (root / directory).mkdir(mode=0o700)
        yield root


def _descendant_pids(root_pid: int) -> tuple[set[int], set[int]]:
    """Best-effort snapshot of live descendant PIDs and own-session PGIDs.

    Captures children/grandchildren still attached to `root_pid` (including those
    that called `setsid()` while `root_pid` is still alive). Already-reparented
    orphans in their own session cannot be reliably attributed in POSIX user space.
    """
    try:
        result = subprocess.run(
            ["ps", "-eo", "pid=,ppid=,pgid="],
            capture_output=True,
            text=True,
            check=False,
            stdin=subprocess.DEVNULL,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return set(), set()
    if result.returncode != 0:
        return set(), set()
    children: dict[int, list[int]] = {}
    pgid_of: dict[int, int] = {}
    same_group: set[int] = set()
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) != 3:
            continue
        try:
            pid, ppid, pgid = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            continue
        if pid <= 1:
            continue
        children.setdefault(ppid, []).append(pid)
        pgid_of[pid] = pgid
        if pgid == root_pid and pid != root_pid:
            same_group.add(pid)
    descendants: set[int] = set(same_group)
    stack = [root_pid, *same_group]
    seen = {root_pid, *same_group}
    while stack:
        current = stack.pop()
        for child in children.get(current, ()):
            if child not in seen:
                seen.add(child)
                descendants.add(child)
                stack.append(child)
    descendants.discard(os.getpid())
    own_groups = {pid for pid in descendants if pgid_of.get(pid) == pid}
    return descendants, own_groups


def terminate_process_group(process: subprocess.Popen) -> None:
    """Best-effort SIGKILL of an unreaped `process`, its group, and live descendants.

    Returns immediately if `process` was already reaped (`returncode is not None`),
    so KnowQuarry never signals a PID/PGID that the OS could have reassigned to an
    unrelated program. Never raises ProcessLookupError or PermissionError (which
    macOS can return from `killpg` on an exited session leader), so callers preserve
    `CANCELLED` or `TIMEOUT` errors cleanly.
    """
    if process.returncode is not None:
        return
    descendants, own_groups = _descendant_pids(process.pid)
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    for pgid in own_groups:
        try:
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    for pid in descendants:
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    try:
        os.kill(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _remaining(deadline: float) -> float:
    return max(0.0, deadline - monotonic())


def _read(process, timeout, secret, record, label, limit, cancel):
    deadline = monotonic() + timeout
    output = bytearray()
    stderr = bytearray()
    stderr_total = 0
    # Retain enough lookahead to recognize a secret cut off by the stderr limit.
    stderr_buffer_limit = record.stderr_limit + max(len(secret) - 1, 0)
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            selector.register(process.stderr, selectors.EVENT_READ)
            while selector.get_map():
                if cancel is not None and cancel.is_set():
                    raise RuntimeFailure(label, ErrorCode.CANCELLED, "Canceled.")
                remaining = _remaining(deadline)
                if not remaining:
                    raise subprocess.TimeoutExpired(process.args, timeout)
                # Without a cancel event, an empty select means the deadline passed.
                wait = remaining if cancel is None else min(remaining, CANCEL_POLL)
                ready = selector.select(wait)
                for descriptor, _ in ready:
                    chunk = os.read(descriptor.fd, 65_536)
                    if not chunk:
                        selector.unregister(descriptor.fd)
                    elif descriptor.fileobj is process.stderr:
                        stderr_total += len(chunk)
                        room = stderr_buffer_limit - len(stderr)
                        stderr.extend(chunk[:room])
                    else:
                        output.extend(chunk)
                        if len(output) > limit:
                            raise RuntimeFailure(
                                label,
                                ErrorCode.OUTPUT_LIMIT,
                                "Response exceeded the local byte limit.",
                            )
        record.exit_code = process.wait(timeout=_remaining(deadline))
        return bytes(output)
    finally:
        record.capture_stderr(stderr, secret, stderr_total)


def run_process(
    label: str,
    argv: list[str],
    payload: bytes,
    timeout: float,
    environment: dict,
    cwd: Path,
    secret: bytes,
    record: RunDiagnostics,
    limit: int = OUTPUT_LIMIT,
    cancel=None,
) -> bytes:
    """Run one bounded task: stdin payload, capped stdout, redacted stderr, group kill.

    `cancel` is an optional threading.Event; setting it stops the task like a timeout.
    Without one, the record's own event applies.
    """
    if cancel is None:
        cancel = record.cancel
    if cancel is not None and cancel.is_set():
        raise RuntimeFailure(label, ErrorCode.CANCELLED, "Canceled.")
    with tempfile.TemporaryFile() as stdin:
        stdin.write(payload)
        stdin.seek(0)
        try:
            process = subprocess.Popen(
                argv,
                stdin=stdin,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=cwd,
                env=environment,
                start_new_session=True,
            )
        except OSError:
            raise RuntimeFailure(
                label, ErrorCode.START_FAILED, "Could not start the executable."
            ) from None
        with process:
            finished = False
            try:
                result = _read(process, timeout, secret, record, label, limit, cancel)
                finished = True
                return result
            except subprocess.TimeoutExpired:
                raise RuntimeFailure(
                    label, ErrorCode.TIMEOUT, "Runtime timeout."
                ) from None
            finally:
                # Only signal while `process` is still unreaped (`returncode is None`),
                # so we never signal a PID/PGID that the OS could have reassigned after
                # normal exit. Background children that closed stdout/stderr and outlived
                # a completed process are intentionally left alone (POSIX safety limit).
                if not finished and process.returncode is None:
                    terminate_process_group(process)


def runtime_version(argv, environment, cwd):
    """Best-effort `--version` text; None when unavailable or unexpected."""
    try:
        result = subprocess.run(
            argv,
            capture_output=True,
            check=False,
            cwd=cwd,
            env=environment,
            stdin=subprocess.DEVNULL,
            timeout=VERSION_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    line = result.stdout[:200].decode(errors="replace").strip().splitlines()
    if result.returncode or not line or not VERSION_TEXT.fullmatch(line[0].strip()):
        return None
    return line[0].strip()


@contextmanager
def record_run(
    root, provider, analysis_key, source_id, details, empty_telemetry, cancel=None
):
    """Write a private run.json for every uncached remote attempt, whatever its outcome."""
    parent = inside(root, ".knowquarry", provider)
    parent.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="run-", dir=parent))

    def write_record(state, **extra):
        draft = directory / "run.tmp"
        draft.write_bytes(
            encode(
                {
                    "provider": provider,
                    "source_id": source_id,
                    "analysis_key": analysis_key,
                    "started_at": started_at,
                    "state": state,
                    **details,
                    **extra,
                }
            )
        )
        os.replace(draft, directory / "run.json")

    started_at = datetime.now(UTC).isoformat()
    started = monotonic()
    record = RunDiagnostics(cancel=cancel)
    write_record("started")
    state = "interrupted"
    reason = ""
    try:
        yield record
        state = "published"
    except Failure as exc:
        state = getattr(exc, "code", "rejected")
        if state == "rejected":
            # A batch shows only a general text, and the answer itself isn't kept.
            reason = str(exc)
        text = f"{exc} {record.notice}".rstrip()
        error = Failure(f"{text} Private diagnostics: {directory.relative_to(root)}")
        error.notice = record.notice
        # Callers may need to tell causes apart.
        error.code = getattr(exc, "code", None)
        raise error from None
    except Exception as exc:
        exc.notice = record.notice
        raise
    finally:
        if state != "published" and record.stderr:
            (directory / "stderr.txt").write_bytes(
                without_account_details(
                    record.stderr, record.stderr_limit, record.stderr_truncated
                )
            )
        write_record(
            state,
            local_wall_ms=round((monotonic() - started) * 1000),
            exit_code=record.exit_code,
            runtime_version=record.runtime_version,
            telemetry=record.telemetry
            if record.telemetry is not None
            else empty_telemetry,
            stderr_truncated=record.stderr_truncated,
            **({"reason": reason} if reason else {}),
            **({"notice": record.notice} if record.notice else {}),
        )
