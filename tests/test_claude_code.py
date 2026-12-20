"""The removed API-key mode can't start anything, and what it made stays usable."""

import json
import os
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

import pytest

from knowquarry import analysis, batch, claude_code, engines, runtime, services
from knowquarry.archive import Failure
from knowquarry.runtime import ErrorCode

FAKE_KEY = "fixture-secret-never-send"
SETTINGS = batch.Settings(
    "claude-code", "claude-test", None, "general", "source", 20, 0.1
)


@pytest.fixture
def legacy(tmp_path, monkeypatch):
    """A workspace from the API-key mode, with a key set and a `claude` that logs any start."""
    log = tmp_path / "claude-started"
    binaries = tmp_path / "bin"
    binaries.mkdir()
    fake = binaries / "claude"
    fake.write_text(
        f"#!/bin/sh\necho \"$@\" >> '{log}'\necho '2.1.353 (Claude Code)'\n"
    )
    fake.chmod(0o700)
    monkeypatch.setenv("PATH", f"{binaries}{os.pathsep}/usr/bin:/bin")
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    subprocess.run(["claude", "check"], check=True, capture_output=True)
    assert log.read_text() == "check\n"  # The log works.
    log.unlink()
    root = tmp_path / "workspace"
    root.mkdir()
    root = root.resolve()
    ids = []
    for name in ("noted", "waiting"):
        source = tmp_path / f"{name}.txt"
        source.write_text(f"Transcript {name}.")
        ids.append(services.import_file(root, services.ImportRequest(source, name)))
    prepared = prepare(root, ids[0])
    analysis._save(
        prepared.target, prepared.meta, prepared.rows, prepared.manifest, answer(ids[0])
    )
    yield root, ids, prepared.target
    # Readiness checks of the plan engine may ask for the version and sign-in.
    started = log.read_text().splitlines() if log.exists() else []
    assert set(started) <= {"--version", "auth status --json"}


def answer(source_id):
    return {
        "schema_version": 1,
        "source_id": source_id,
        "items": [
            {
                "section": "Walkthrough",
                "kind": "source_claim",
                "text": "It is a transcript.",
                "refs": ["s0001"],
                "span": ["s0001", "s0001"],
            }
        ],
    }


def prepare(root, source_id, settings=SETTINGS):
    request = settings.request(source_id)
    options = claude_code.Options.from_args(request)
    return analysis.prepare(root, request, claude_code, options)


def paused(root, ids):
    """A paused batch file exactly as the API-key mode left it."""
    old = batch.Batch(
        "20261201T120000-0a1b2c3d",
        SETTINGS,
        [batch.Item(sid, key=prepare(root, sid).target.name) for sid in ids],
        state=batch.BatchState.PAUSED,
        code="quota_exhausted",
    )
    batch._save(root, old)
    return old


def files(root):
    return {
        p.relative_to(root): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and p.name not in (".runtime.lock", batch.LOCK)
    }


def command(root, *args):
    return subprocess.run(
        [Path(sys.executable).parent / "knowquarry", "--workspace", root, *args],
        text=True,
        capture_output=True,
        check=False,
        timeout=20,
    )


# Nothing starts Claude Code


def test_there_is_no_code_that_could_start_it():
    assert not hasattr(claude_code, "analyze") and not hasattr(claude_code, "detect")
    source = Path(claude_code.__file__).read_text()
    for word in ("subprocess", "run_process", "environ", "--bare", "which("):
        assert word not in source
    # The plan engine only mentions whether a key is set. See test_claude_plan.py.
    for path in Path(claude_code.__file__).parent.glob("*.py"):
        if path.name != "claude_plan.py":
            assert "ANTHROPIC_API_KEY" not in path.read_text(), path


@pytest.mark.parametrize(
    "flags",
    [
        [],
        ["--allow-remote", "--model", "claude-test", "--max-budget-usd", "0.10"],
        ["--max-budget-usd", "0.10", "--allow-remote", "--model", "opus"],
    ],
)
def test_old_commands_are_refused_with_an_explanation(legacy, flags):
    root, ids, _ = legacy
    before = files(root)
    for source_id in ids:  # With and without a matching note.
        result = command(
            root, "analyze", source_id, "--provider", "claude-code", *flags
        )
        assert result.returncode == 2
        assert "no longer runs Claude Code with an API key" in result.stderr
        assert "claude-plan" in result.stderr and FAKE_KEY not in result.stderr
    assert files(root) == before


def test_help_does_not_offer_it(legacy):
    shown = command(legacy[0], "analyze", "--help").stdout
    assert "codex" in shown
    for word in ("claude-code", "budget"):
        assert word not in shown


def test_a_single_analysis_is_refused_before_anything_is_written(legacy):
    root, ids, _ = legacy
    before = files(root)
    with pytest.raises(Failure, match="Nothing was sent") as caught:
        services.analyze_source(root, SETTINGS.request(ids[1]))
    assert caught.value.code == ErrorCode.ENGINE_UNAVAILABLE
    assert files(root) == before


def test_a_new_batch_is_refused(legacy):
    root, ids, _ = legacy
    with pytest.raises(Failure, match="Choose another engine"):
        batch.review(root, ids, SETTINGS)
    # Also for a review that was prepared some other way.
    forged = batch.Review(SETTINGS, (batch.ReviewItem(ids[1], "x", "send", "0" * 64),))
    before = files(root)
    with pytest.raises(Failure, match="Nothing was sent"):
        batch.run(root, forged, authorized=True)
    assert files(root) == before


def test_a_paused_batch_is_readable_but_cannot_send(legacy):
    root, ids, _ = legacy
    old = paused(root, ids)
    before = files(root)
    found = batch.saved(root).batch
    assert asdict(found) == asdict(old) and found.settings == SETTINGS
    review = batch.review_again(root, found, retry=True)
    assert [item.outcome for item in review.items] == ["cached", "send"]
    with pytest.raises(Failure, match="Nothing was sent"):
        batch.run(root, review, authorized=True)
    assert files(root) == before  # Not converted, not changed.
    done = batch.discard(root, found)
    assert done.state == "canceled" and done.settings == SETTINGS
    assert batch.saved(root).batch is None


def test_a_paused_batch_with_only_finished_notes_can_be_closed(legacy):
    root, ids, target = legacy
    paused(root, ids[:1])
    note = files(target)
    review = batch.review_again(root, batch.saved(root).batch)
    done = batch.run(root, review, authorized=True)
    assert (done.state, done.items[0].state) == ("completed", "cached")
    assert files(target) == note


def test_a_later_check_also_stops_a_batch(legacy, monkeypatch):
    root, ids, _ = legacy
    paused(root, ids)
    review = batch.review_again(root, batch.saved(root).batch)
    monkeypatch.setattr(batch, "_require_engine", lambda _settings: None)
    done = batch.run(root, review, authorized=True)
    assert (done.state, done.code) == ("paused", ErrorCode.ENGINE_UNAVAILABLE)
    assert [item.state for item in done.items] == ["cached", "pending"]
    assert "can't run" in done.reason


def test_it_is_never_ready_and_not_in_doctor(legacy):
    assert not engines.detect("claude-code").ready
    result = command(legacy[0], "doctor")
    assert "claude-code" not in json.loads(result.stdout)["analysis_engines"]
    assert FAKE_KEY not in result.stdout + result.stderr


# Earlier notes and runs


def test_earlier_notes_are_listed_recognized_and_unchanged(legacy):
    root, ids, target = legacy
    before = files(target)
    (note,) = services.recent_notes(root)
    assert note.runtime == "claude-code" and note.path.parent == target
    assert prepare(root, ids[0]).cached()["directory"] == str(target)
    assert json.loads(before[Path("manifest.json")])["auth_mode"] == "api-key"
    analyzed = {c.source.source_id for c in batch.candidates(root) if c.analyzed}
    assert analyzed == {ids[0]}
    assert files(target) == before


# Request limits and result checks, used by claude_plan.py


def test_request_limits_are_kept():
    args = claude_code.request_argv("claude", "PROMPT", "claude-test", "medium")
    for flag, value in {
        "--tools": "",
        "--permission-prompts": "none",
        "--disallowedTools": "mcp__*",
        "--mcp-config": '{"mcpServers":{}}',
        "--model": "claude-test",
        "--effort": "medium",
        "--max-turns": "1",
    }.items():
        assert args[args.index(flag) + 1] == value
    assert {"--strict-mcp-config", "--no-session-persistence"} <= set(args)
    assert claude_code.CONTROLS == {
        "CLAUDE_CODE_MAX_RETRIES": "0",
        "MAX_STRUCTURED_OUTPUT_RETRIES": "1",
        "CLAUDE_CODE_DISABLE_NONSTREAMING_FALLBACK": "1",
        "CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK": "1",
        "CLAUDE_CODE_DISABLE_MODEL_ACCESS_FALLBACK": "1",
    }


@pytest.mark.parametrize(
    ("version", "enough"),
    [
        ("2.1.285 (Claude Code)", True),
        ("2.2.0", True),
        ("2.1.284 (Claude Code)", False),
        ("1.9.999", False),
        ("unknown", False),
        (None, False),
    ],
)
def test_minimum_version(version, enough):
    assert claude_code.supported(version) is enough


def result(requested="claude-test", exit_code=0, **fields):
    record = runtime.RunDiagnostics(exit_code=exit_code)
    envelope = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "structured_output": {"items": []},
        **fields,
    }
    raw = json.dumps(envelope).encode()
    return record, lambda: claude_code.read_result(raw, requested, record)


def test_a_result_keeps_only_known_usage_fields():
    record, read = result(
        total_cost_usd=0.012,
        duration_ms=173,
        usage={"input_tokens": 42, "output_tokens": 7, "debug": "text"},
        modelUsage={
            "claude-test": {"inputTokens": 42, "canonicalModel": "not a model"}
        },
    )
    assert read() == {"items": []}
    assert record.telemetry == {
        "total_cost_usd": 0.012,
        "duration_ms": 173,
        "duration_api_ms": None,
        "usage": {"input_tokens": 42, "output_tokens": 7},
        "model_usage": {
            "claude-test": {"inputTokens": 42, "costUSD": None, "canonicalModel": None}
        },
    }


API_FAILURES = [
    (429, "API Error: Request rejected (429)", "quota_exhausted"),
    (402, "API Error: 402 billing", "quota_exhausted"),
    (400, "Credit balance is too low", "quota_exhausted"),
    (400, "API Error: 400 You have reached your API usage limits.", "quota_exhausted"),
    (None, "You've hit your session limit · resets 3pm", "quota_exhausted"),
    (401, "Invalid API key · Fix external API key", "auth_rejected"),
    (403, "API Error: 403 Not permitted", "auth_rejected"),
    (None, "Not logged in · Please run /login", "auth_rejected"),
    (404, "There's an issue with the selected model", "provider_error"),
    (400, "API Error: 400 messages: bad", "provider_error"),
    (500, "API Error: 500 Internal server error", "provider_error"),
    (529, "API Error: 529 Overloaded", "provider_error"),
    # A status that says otherwise wins over words in the message.
    (500, "API Error: 500 rate limit service failed", "provider_error"),
    (None, "API Error: Connection dropped (ECONNRESET)", "provider_error"),
]


@pytest.mark.parametrize(("status", "text", "code"), API_FAILURES)
def test_provider_failures_are_told_apart(status, text, code):
    _, read = result(exit_code=1, is_error=True, api_error_status=status, result=text)
    with pytest.raises(runtime.RuntimeFailure) as caught:
        read()
    # Only the type of problem is kept, never the provider's text.
    assert caught.value.code == code and text not in str(caught.value)


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"subtype": "error_max_structured_output_retries"}, "invalid_response"),
        ({"subtype": "error_max_turns"}, "invalid_response"),
        ({"subtype": "error_max_budget_usd"}, "provider_error"),
        (
            {"is_error": True, "stop_reason": "refusal", "result": "usage limit text"},
            "provider_error",
        ),
        ({"subtype": None, "result": ["unexpected"]}, "provider_error"),
        ({"structured_output": None}, "invalid_response"),
        ({"type": "other"}, "invalid_response"),
        ({"exit_code": 3}, "process_failed"),
        ({"modelUsage": {"claude-test": {}, "claude-older": {}}}, "provider_error"),
    ],
)
def test_unusable_answers_are_refused(fields, code):
    _, read = result(**fields)
    with pytest.raises(runtime.RuntimeFailure) as caught:
        read()
    assert caught.value.code == code


@pytest.mark.parametrize(
    ("requested", "reported", "other"),
    [
        ("claude-opus-5-5", {"claude-opus-5-5": {}}, False),
        ("claude-opus-5-5", {"claude-opus-5-5[1m]": {}}, False),
        ("claude-opus-5-5", {"claude-opus-5-5-20261001[1m]": {}}, False),
        ("claude-opus-5-5", {"x": {"canonicalModel": "claude-opus-5-5"}}, False),
        ("claude-opus-5", {"claude-opus-5-5": {}}, True),
        ("claude-opus-5-5", {"claude-opus-5-5": {}, "claude-opus-4-8": {}}, True),
        ("claude-opus-5-5", {}, False),
        ("claude-opus-5-5", None, False),
        ("opus", {"claude-opus-5-5": {}}, False),
        (None, {"claude-opus-5-5": {}}, False),
    ],
)
def test_model_report(requested, reported, other):
    assert claude_code.other_model(requested, {"modelUsage": reported}) is other


# The shared process boundary


def run(code, secret=b"", timeout=10):
    record = runtime.RunDiagnostics()

    def start():
        return runtime.run_process(
            "Test", [sys.executable, "-c", code], b"", timeout, {}, "/", secret, record
        )

    return record, start


def test_error_output_is_redacted_across_the_limit():
    key = FAKE_KEY
    record, start = run(
        f"import sys; k={key!r}; p='first '+k+' '; "
        "sys.stderr.write(p + 'x'*(8188-len(p)) + k + 'y'*100_000)",
        key.encode(),
    )
    start()
    assert record.stderr.startswith(b"first [REDACTED]")
    assert key[:4].encode() not in record.stderr
    assert len(record.stderr) <= 8192 and record.stderr_truncated


def test_too_much_output_is_stopped():
    _, start = run("print('x' * 1_000_001)")
    with pytest.raises(runtime.RuntimeFailure) as caught:
        start()
    assert caught.value.code == ErrorCode.OUTPUT_LIMIT


@pytest.mark.parametrize(
    "raw, cut, kept",
    [
        ("sent to dev@example.com.", False, "sent to [EMAIL]."),
        ("login?hint=dev%40example.com", False, "login?hint=[EMAIL]"),
        ("claude-code@2.1.353 at 10:15", False, "claude-code@2.1.353 at 10:15"),
        ("user_01AbCdEfGhIj and acct_12345678", False, "[ID] and [ID]"),
        ("the organization has no credit", False, "the organization has no credit"),
        # An address or ID cut off by the size limit can't be recognized.
        ("sent to dev.one", True, "sent to "),
        ("sent to dev.one@exam", True, "sent to "),
        ("member of org-AbC", True, "member of "),
    ],
)
def test_account_detail_patterns(raw, cut, kept):
    assert runtime.without_account_details(raw.encode(), 100, cut).decode() == kept


def test_cleaned_text_stays_within_the_limit():
    raw = b"a@b.co " * 1000
    assert len(runtime.without_account_details(raw, 7000)) == 7000
