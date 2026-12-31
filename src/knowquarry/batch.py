"""Analyze several chosen transcripts, one at a time, through the existing pipeline.

A batch is a reviewed list. Nothing here chooses transcripts, retries a model call or
starts by itself: `review` and `review_again` only read, and `run` needs the caller's
explicit authorization for the exact review it was given.

Each step is saved before and after its model call in one small file per batch, so an
interrupted batch can be inspected and continued. Analyses stay the source of truth:
before any transcript is sent, an existing analysis with the same identity is reused.
"""

import copy
import json
import os
import re
import statistics
import tempfile
import threading
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from time import monotonic

from . import analysis, engines, services
from .archive import (
    NOTES,
    Failure,
    Unavailable,
    bounded,
    checked_bundle,
    digest,
    encode,
    entries,
    inside,
    load,
)
from .runtime import ErrorCode, RuntimeFailure, exclusive_run
from .transcript_view import publisher

Settings = services.AnalysisSettings  # Part of the authorization.

MAX_ITEMS = 20
MAX_REJECTED = 2  # Unusable results in a row before the batch stops.
VERSION = 1
# Who can have made a note that counts as one. Old offline previews never do.
NOTE_RUNTIMES = (*analysis.RUNTIMES, "local candidate")
LOCK = ".batch.lock"
ACTIVE = "A batch is already running in this workspace."
BATCH_ID = re.compile(r"[0-9]{8}T[0-9]{6}-[0-9a-z_]{8}")
SOURCE_ID = re.compile(r"local:[0-9a-f]{64}")
KEY = re.compile(r"[0-9a-f]{64}")
UNREADABLE = (Failure, OSError, ValueError, KeyError, TypeError, AttributeError)


class ItemState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    CACHED = "cached"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELED = "canceled"


class Policy(StrEnum):
    """Which transcripts of a batch to analyze. Not part of any analysis identity."""

    MISSING = "missing"  # Only those without any valid note, whoever made it.
    CURRENT = "current"  # Every one without a note made with exactly these settings.


class BatchState(StrEnum):
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    CANCELED = "canceled"


DONE = (ItemState.COMPLETED, ItemState.CACHED)
# Sent or started before without a note. Only sent again if the user asks for it.
UNFINISHED = (ItemState.FAILED, ItemState.CANCELED)

# The model answered, but with nothing usable. Other transcripts may still work.
RESULT_PROBLEMS = {
    ErrorCode.INVALID_RESPONSE,
    ErrorCode.OUTPUT_LIMIT,
    ErrorCode.TOOL_USE_DETECTED,
    analysis.ResultRejected.code,
}
# Raised before the transcript could be sent, so the item simply stays pending.
NOT_SENT = {
    ErrorCode.CONSENT_REQUIRED,
    ErrorCode.INVALID_OPTIONS,
    ErrorCode.ENGINE_UNAVAILABLE,
    ErrorCode.EXECUTABLE_MISSING,
    ErrorCode.CREDENTIALS_MISSING,
    ErrorCode.AUTH_MISMATCH,
    ErrorCode.RUNTIME_OUTDATED,
    ErrorCode.BUSY,
    ErrorCode.START_FAILED,
}
REASONS = {
    ErrorCode.INVALID_RESPONSE: "The model returned no usable result.",
    ErrorCode.OUTPUT_LIMIT: "The model's answer was too long.",
    ErrorCode.TOOL_USE_DETECTED: "The model tried to use a tool, so its result was rejected.",
    analysis.ResultRejected.code: "The result did not pass the evidence checks.",
    ErrorCode.INVALID_OPTIONS: "The provider settings are no longer valid.",
    ErrorCode.ENGINE_UNAVAILABLE: "KnowQuarry can't run this AI engine.",
    ErrorCode.EXECUTABLE_MISSING: "The provider's command-line tool was not found.",
    ErrorCode.CREDENTIALS_MISSING: "The provider's API key is not set.",
    ErrorCode.AUTH_MISMATCH: "The provider sign-in could not be confirmed. Check it in Settings.",
    ErrorCode.AUTH_REJECTED: "The provider refused the sign-in, API key or permissions.",
    ErrorCode.RUNTIME_OUTDATED: "The provider's command-line tool is too old or its version could not be read. Update it.",
    ErrorCode.BUSY: "Another analysis is already running.",
    ErrorCode.START_FAILED: "The provider's command-line tool could not start.",
    ErrorCode.QUOTA_EXHAUSTED: "The provider reported a usage or rate limit.",
    ErrorCode.TIMEOUT: "The provider did not finish in time.",
    ErrorCode.PROCESS_FAILED: "The provider's tool failed. Check its sign-in, limits and connection.",
    ErrorCode.PROVIDER_ERROR: "The provider reported an error.",
    ErrorCode.CANCELLED: "Stopped while running. Usage may have been counted.",
    "interrupted": "Interrupted while running. Usage may have been counted.",
    "workspace": "The workspace could not be read or written.",
    "too_large": "Too large for one analysis.",
    "unavailable": "The transcript is missing or damaged.",
    "note_damaged": "Its saved note is damaged.",
    "no_access": "It or its notes could not be read. Check access to the workspace.",
    "has_note": "It already has a note made with other settings.",
    "unprepared": "KnowQuarry could not prepare the analysis request.",
    "user": "You stopped the batch.",
    "repeated": f"{MAX_REJECTED} results in a row could not be used.",
    "changed": "The analysis settings changed after the review.",
    "closed": "KnowQuarry closed before the batch finished.",
    "discarded": "You discarded the batch.",
}


@dataclass
class Item:
    source_id: str
    state: ItemState = ItemState.PENDING
    key: str | None = None  # The analysis identity that was reviewed.
    code: str | None = None
    started_at: str | None = None
    finished_at: str | None = None

    @property
    def reason(self):
        return REASONS.get(self.code, "Unexpected problem.") if self.code else ""


@dataclass
class Batch:
    id: str
    settings: Settings
    items: list[Item]
    state: BatchState = BatchState.RUNNING
    code: str | None = None  # Why the batch is not running.
    revision: int = 0
    elapsed_s: float = 0
    confirmations: list[dict] = field(default_factory=list)

    @property
    def reason(self):
        return REASONS.get(self.code, "Unexpected problem.") if self.code else ""

    @property
    def open(self):
        return self.state in (BatchState.RUNNING, BatchState.PAUSED)

    def count(self, *states):
        return sum(item.state in states for item in self.items)

    @property
    def policy(self):
        # Saved with the confirmations, so version 0.3.0 can still read the file. It
        # wrote none, and its batches always compared the exact settings.
        rules = [Policy(c["policy"]) for c in self.confirmations if "policy" in c]
        return rules[0] if rules else Policy.CURRENT

    @property
    def authorized(self):
        """Every transcript the user ever agreed to send in this batch."""
        return {sid for c in self.confirmations for sid in c["sources"]}

    @property
    def current(self):
        return next((i for i in self.items if i.state is ItemState.RUNNING), None)


@dataclass(frozen=True)
class ReviewItem:
    source_id: str
    title: str
    outcome: str  # send, cached, has_note or excluded
    key: str | None = None
    code: str | None = None
    noted: bool = False  # Has a valid note, made with these or other settings.

    @property
    def reason(self):
        return REASONS[self.code] if self.code else ""


@dataclass(frozen=True)
class Review:
    """Exactly what a confirmation covers."""

    settings: Settings
    items: tuple[ReviewItem, ...]
    policy: Policy = Policy.MISSING
    batch_id: str | None = None
    revision: int = 0

    def _having(self, outcome):
        return tuple(item for item in self.items if item.outcome == outcome)

    @property
    def send(self):
        return self._having("send")

    @property
    def cached(self):
        return self._having("cached")

    @property
    def has_note(self):
        return self._having("has_note")

    @property
    def excluded(self):
        return self._having("excluded")


@dataclass(frozen=True)
class Candidate:
    source: services.Source
    channel: str | None
    analyzed: bool


@dataclass(frozen=True)
class Saved:
    batch: Batch | None = None
    elsewhere: bool = False  # Another KnowQuarry process is running it.
    unreadable: int = 0


@dataclass(frozen=True)
class PastUsage:
    runs: int
    seconds: float
    input_tokens: int | None


class Control:
    """Stop requests from another thread."""

    def __init__(self):
        self.stop = threading.Event()
        self.cancel = threading.Event()
        self.notice = ""  # Something to tell the user about a run, whatever its result.

    def after_current(self):
        self.stop.set()

    def now(self):
        self.stop.set()
        self.cancel.set()


def candidates(workspace):
    """Every readable transcript, with its channel and whether a model analyzed it."""
    root = services.workspace_root(workspace)
    analyzed = {
        note.path.parent.parent.name
        for note in services.recent_notes(root, limit=None)
        if note.runtime != engines.PREVIEW
    }
    found = []
    for source in services.list_sources(workspace):
        key = source.source_id.removeprefix("local:")
        try:
            meta = json.loads(
                bounded(inside(root, "sources", "local", key, "metadata.json"))
            )
            channel = publisher(meta)
        except UNREADABLE:
            continue
        found.append(Candidate(source, channel, key in analyzed))
    return found


def past_usage(workspace, provider):
    """What earlier runs in this workspace took. Never a prediction."""
    root = services.workspace_root(workspace)
    seconds, tokens = [], []
    for path in inside(root, ".knowquarry", provider).glob("run-*/run.json"):
        try:
            record = json.loads(bounded(path))
            if record["state"] != "published" or record.get("task") not in (
                None,
                "analysis",
            ):
                continue
            seconds.append(record["local_wall_ms"] / 1000)
            usage = (record.get("telemetry") or {}).get("usage") or {}
            # Claude Code reports cached input separately; Codex includes it.
            extra = ("cache_creation_input_tokens", "cache_read_input_tokens")
            if "input_tokens" in usage:
                tokens.append(
                    usage["input_tokens"] + sum(usage.get(name, 0) for name in extra)
                )
        except UNREADABLE:
            continue
    if not seconds:
        return None
    return PastUsage(
        len(seconds),
        statistics.median(seconds),
        round(statistics.median(tokens)) if tokens else None,
    )


def _adapter(settings):
    """The provider's adapter and checked options. Raises if they are not usable."""
    adapter = analysis.RUNTIMES.get(settings.provider)
    if adapter is None:
        raise Failure("Choose an AI provider in Settings to analyze transcripts.")
    analysis.Settings(settings.profile, settings.timeout)
    return adapter, adapter.Options.from_args(settings.request(""))


def _require_engine(settings):
    """Refuse an engine that can't run. Its saved batches and notes stay readable."""
    adapter = analysis.RUNTIMES.get(settings.provider)
    if adapter is not None and adapter.UNAVAILABLE:
        raise Failure(
            f"{adapter.UNAVAILABLE} Nothing was sent. Choose another engine in Settings."
        )


def _title(root, source_id):
    """The title of a transcript whose text can't be read, if its details still can."""
    try:
        folder = inside(root, "sources", "local", source_id[6:])
        files = checked_bundle(folder, "metadata.json")
        return json.loads(files["metadata.json"])["title"]
    except UNREADABLE:
        return f"Unavailable transcript ({source_id[6:18]})"


def _has_note(root, source_id, rows):
    """Whether any complete, intact note of this exact transcript exists."""
    folder = inside(root, "analyses", source_id[6:])
    refused = None
    for target in entries(folder, NOTES):
        if not KEY.fullmatch(target.name):
            continue
        try:
            files = checked_bundle(inside(folder, target.name), *analysis.BUNDLE)
            manifest = json.loads(files["manifest.json"])
            report = analysis.validate(
                json.loads(files["analysis.json"]), source_id, rows
            )
            if (
                manifest["runtime"] in NOTE_RUNTIMES
                and manifest["source_id"] == source_id
                and digest(files["manifest.json"]) == target.name
                and files["validation.json"] == encode(report)
            ):
                return True
        except OSError as exc:
            refused = exc
        except UNREADABLE:
            continue
    if refused:  # It may be the note that makes sending this again unnecessary.
        raise Unavailable(NOTES) from refused
    return False


def _inspect(root, settings, adapter, options, source_id, policy):
    try:
        meta, rows = load(root, source_id)
        title = meta["title"]
    except UNREADABLE as exc:
        title = _title(root, source_id)
        code = "no_access" if isinstance(exc, OSError) else "unavailable"
        return ReviewItem(source_id, title, "excluded", code=code)
    try:
        prepared = analysis.prepare(root, settings.request(source_id), adapter, options)
    except analysis.InputTooLarge:
        return ReviewItem(source_id, title, "excluded", code="too_large")
    except UNREADABLE:  # The transcript is fine, so every other one would fail too.
        raise Failure("KnowQuarry could not prepare the analysis request.") from None
    key = prepared.target.name
    outcome, code = "send", None
    try:
        if prepared.cached():
            return ReviewItem(source_id, title, "cached", key, noted=True)
    except (Unavailable, OSError):
        return ReviewItem(source_id, title, "excluded", key, "no_access")
    except UNREADABLE:
        outcome, code = "excluded", "note_damaged"
    try:
        noted = _has_note(root, source_id, rows)
    except Unavailable:
        return ReviewItem(source_id, title, "excluded", key, "no_access")
    except Failure:  # Something else is in the place of its notes.
        return ReviewItem(source_id, title, "excluded", key, "note_damaged")
    if noted and policy is Policy.MISSING:
        outcome = code = "has_note"
    return ReviewItem(source_id, title, outcome, key, code, noted)


def review(workspace, source_ids, settings, policy=Policy.MISSING):
    """Work out what a new batch would do. Reads the workspace and sends nothing."""
    ids = tuple(dict.fromkeys(source_ids))
    if not ids:
        raise Failure("Choose at least one transcript.")
    if len(ids) > MAX_ITEMS:
        raise Failure(f"Choose at most {MAX_ITEMS} transcripts for one batch.")
    if not all(SOURCE_ID.fullmatch(sid) for sid in ids):
        raise Failure("Invalid source ID")
    _require_engine(settings)
    root = services.workspace_root(workspace)
    adapter, options = _adapter(settings)
    return Review(
        settings,
        tuple(_inspect(root, settings, adapter, options, sid, policy) for sid in ids),
        policy,
    )


def review_again(workspace, batch, *, retry=False):
    """Check a paused batch again with its own settings before it can continue.

    Failed, stopped and interrupted transcripts are sent again only with `retry`.
    """
    root = services.workspace_root(workspace)
    adapter, options = _adapter(batch.settings)
    items = []
    policy, authorized = batch.policy, batch.authorized
    for item in batch.items:
        # What was left out of the first review stays out, whatever changed since.
        if item.state in DONE or (
            item.state is ItemState.SKIPPED and item.source_id not in authorized
        ):
            continue
        found = _inspect(root, batch.settings, adapter, options, item.source_id, policy)
        # A note may have been saved since, for example by a single analysis.
        if (
            item.state in UNFINISHED
            and not retry
            and found.outcome not in ("cached", "has_note")
        ):
            continue
        items.append(found)
    return Review(batch.settings, tuple(items), policy, batch.id, batch.revision)


def _now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def _folder(root):
    return inside(root, ".knowquarry", "batches")


def _save(root, batch):
    """Replace the batch's file in one step, on disk before anything else happens."""
    folder = _folder(root)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    batch.revision += 1
    descriptor, draft = tempfile.mkstemp(prefix="draft-", dir=folder)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(encode({"version": VERSION, **asdict(batch)}))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(draft, folder / f"{batch.id}.json")
    except BaseException:
        os.unlink(draft)
        raise


def _read(path):
    data = json.loads(bounded(path))
    if data.pop("version") != VERSION or data["id"] != path.stem:
        raise Failure("Unsupported batch file")
    items = [
        Item(**{**item, "state": ItemState(item["state"])}) for item in data["items"]
    ]
    if not all(
        SOURCE_ID.fullmatch(item.source_id)
        and (item.key is None or KEY.fullmatch(item.key))
        for item in items
    ):
        raise Failure("Invalid batch file")
    return Batch(
        **{
            **data,
            "settings": Settings(**data["settings"]),
            "state": BatchState(data["state"]),
            "items": items,
        }
    )


def _open_batch(root):
    folder = _folder(root)
    unreadable = 0
    newest = None
    for path in entries(folder, "saved batches"):
        if path.suffix != ".json" or not BATCH_ID.fullmatch(path.stem):
            continue
        try:
            batch = _read(inside(folder, path.name))
        except OSError as exc:  # It may be unfinished, so nothing new may start.
            raise Unavailable("saved batches") from exc
        except UNREADABLE:
            unreadable += 1
            continue
        if batch.open:
            newest = batch
    return newest, unreadable


def _published(root, item):
    """Whether the analysis reviewed for this item is stored and intact."""
    if item.key is None:
        return False
    try:
        checked_bundle(
            inside(root, "analyses", item.source_id[6:], item.key), *analysis.BUNDLE
        )
    except UNREADABLE:
        return False
    return True


def _pause(batch, code):
    batch.state, batch.code = BatchState.PAUSED, code


def _locked(root):
    return exclusive_run(root, "Batch", LOCK, ACTIVE)


def saved(workspace):
    """The unfinished batch, if any. Settles one that its process left running."""
    root = services.workspace_root(workspace)
    batch, unreadable = _open_batch(root)
    if batch is None or batch.state is not BatchState.RUNNING:
        return Saved(batch, unreadable=unreadable)
    try:
        with _locked(root):
            batch, unreadable = _open_batch(root)  # It may have just finished.
            if batch is not None and batch.state is BatchState.RUNNING:
                for item in batch.items:
                    if item.state is ItemState.RUNNING:
                        _settle(root, item, "interrupted")
                _pause(batch, "closed")
                _save(root, batch)
    except RuntimeFailure:
        return Saved(batch, elsewhere=True, unreadable=unreadable)
    return Saved(batch, unreadable=unreadable)


def _settle(root, item, code):
    """Close a started item: its note if one was saved, otherwise the problem."""
    item.finished_at = _now()
    if _published(root, item):
        item.state, item.code = ItemState.COMPLETED, None
    elif code in NOT_SENT:
        item.state, item.code = ItemState.PENDING, None
    else:
        stopped = code == ErrorCode.CANCELLED
        item.state = ItemState.CANCELED if stopped else ItemState.FAILED
        item.code = str(code)


def discard(workspace, batch):
    """Give up the rest of a paused batch. Notes it produced are kept."""
    root = services.workspace_root(workspace)
    try:
        with _locked(root):
            current = _continued(root, batch.id, batch.revision)
            for item in current.items:
                if item.state is ItemState.PENDING:
                    item.state, item.code = ItemState.CANCELED, "discarded"
            current.state, current.code = BatchState.CANCELED, "discarded"
            _save(root, current)
            return current
    except RuntimeFailure:
        raise Failure(ACTIVE) from None


def _continued(root, batch_id, revision):
    batch, _ = _open_batch(root)
    if (
        batch is None
        or batch.id != batch_id
        or batch.revision != revision
        or batch.state is not BatchState.PAUSED
    ):
        raise Failure("The saved batch changed. Review it again.")
    return batch


def _begin(root, reviewed):
    """Create or reopen the batch exactly as it was reviewed."""
    if reviewed.batch_id is None:
        if not reviewed.send:
            raise Failure("Nothing in this batch needs to be sent.")
        if _open_batch(root)[0] is not None:
            raise Failure("Continue or discard the unfinished batch first.")
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
        batch = Batch(
            f"{stamp}-{os.urandom(4).hex()}",
            reviewed.settings,
            [Item(item.source_id) for item in reviewed.items],
        )
    else:
        batch = _continued(root, reviewed.batch_id, reviewed.revision)
        if batch.settings != reviewed.settings:
            raise Failure("The saved batch changed. Review it again.")
    found = {item.source_id: item for item in reviewed.items}
    for item in batch.items:
        if (seen := found.get(item.source_id)) is None:
            continue
        item.key, item.code = seen.key, seen.code
        item.started_at = item.finished_at = None
        item.state = {
            "send": ItemState.PENDING,
            "cached": ItemState.CACHED,
            "has_note": ItemState.SKIPPED,
            "excluded": ItemState.SKIPPED,
        }[seen.outcome]
    batch.state, batch.code = BatchState.RUNNING, None
    if reviewed.send:  # A continued batch may only need to record existing notes.
        batch.confirmations.append(
            {
                "at": _now(),
                "sources": [item.source_id for item in reviewed.send],
                "policy": reviewed.policy,
            }
        )
    return batch


def run(workspace, reviewed, *, authorized, control=None, progress=None):
    """Analyze the reviewed transcripts in order and return the resulting batch.

    `progress` receives a copy of the batch after every saved step.
    """
    if not authorized:
        raise Failure("Review and confirm the batch before anything is sent.")
    if reviewed.send:  # Recording notes that already exist sends nothing.
        _require_engine(reviewed.settings)
    root = services.workspace_root(workspace)
    control = control or Control()
    adapter, options = _adapter(reviewed.settings)
    try:
        with _locked(root):
            batch = _begin(root, reviewed)
            before, started = batch.elapsed_s, monotonic()

            def save():
                batch.elapsed_s = round(before + monotonic() - started, 1)
                _save(root, batch)
                if progress:
                    progress(copy.deepcopy(batch))

            save()
            try:
                _work(root, batch, reviewed, adapter, options, control, save)
            except OSError:
                # Without a saved step nothing more is sent. Report it even if the
                # disk is full; `saved` settles the file once it is writable again.
                _pause(batch, "workspace")
                if item := batch.current:
                    _settle(root, item, "workspace")
            else:
                if batch.state is BatchState.RUNNING:
                    batch.state = BatchState.COMPLETED
            try:
                save()
            except OSError:
                _pause(batch, "workspace")
                if progress:
                    progress(copy.deepcopy(batch))
            return batch
    except RuntimeFailure:
        raise Failure(ACTIVE) from None


def _work(root, batch, reviewed, adapter, options, control, save):
    rejected = 0
    send = {item.source_id for item in reviewed.send}
    for item in batch.items:
        if item.source_id not in send:
            continue
        if control.stop.is_set():
            return _pause(batch, "user")
        # The workspace may have changed since the review, so look again.
        try:
            found = _inspect(
                root, batch.settings, adapter, options, item.source_id, reviewed.policy
            )
        except Failure:
            return _pause(batch, "unprepared")
        if found.code == "no_access":  # Keep it and the rest for later.
            return _pause(batch, "workspace")
        if found.outcome in ("excluded", "has_note"):
            item.state, item.code = ItemState.SKIPPED, found.code
            save()
            continue
        if found.key != item.key:
            return _pause(batch, "changed")
        if found.outcome == "cached":
            item.state = ItemState.CACHED
            save()
            continue
        item.state, item.started_at = ItemState.RUNNING, _now()
        save()  # Must be on disk before the transcript is sent.
        code = None
        try:
            outcome = analysis.analyze(
                root, batch.settings.request(item.source_id, control.cancel)
            )
            control.notice = outcome.get("notice") or control.notice
        except Failure as exc:
            control.notice = getattr(exc, "notice", "") or control.notice
            code = getattr(exc, "code", None) or "workspace"
        except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
            control.notice = getattr(exc, "notice", "") or control.notice
            code = "workspace" if isinstance(exc, OSError) else "unexpected"
        _settle(root, item, code)
        fatal_errors = getattr(adapter, "FATAL_BATCH_ERRORS", ())
        if code is None:
            rejected = 0
        elif code in RESULT_PROBLEMS and code not in fatal_errors:
            rejected += 1
            if rejected == MAX_REJECTED:
                return _pause(batch, "repeated")
        else:
            return _pause(batch, "user" if code == ErrorCode.CANCELLED else str(code))
        save()
    return None
