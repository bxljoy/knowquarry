"""Offline tests for the Antigravity CLI (`agy`) runtime adapter (XIA-109, ADR 0009).

Fake `agy` CLI only (`tests/fake_antigravity.py`): zero live inference, zero network,
zero reads or writes against any personal workspace or Antigravity config.
"""

import copy
import fcntl
import json
import time
from argparse import Namespace
from dataclasses import replace
from pathlib import Path

import pytest
from fake_antigravity import (
    ALLOWLISTED_WORK_FILES,
    DEFAULT_USAGE,
    DELETE,
    FakeAgy,
    on_path,
)

from knowquarry import (
    analysis,
    answers,
    antigravity,
    batch,
    engines,
    evidence,
    note_access,
    resources,
    search,
    services,
)
from knowquarry.archive import Failure, encode
from knowquarry.batch import BatchState, ItemState, Policy
from knowquarry.runtime import (
    ARGUMENT_LIMIT,
    OUTPUT_LIMIT,
    REQUEST_LIMIT,
    ErrorCode,
    RunDiagnostics,
    Task,
)

MODEL = "gemini-4-neon"
EFFORT = "medium"
SLUG = f"{MODEL}-{EFFORT}"
SECRET = "fixture-secret-never-send"
ACCOUNT = (
    "for dev.one+x@example.co.uk in org-AbCdEf123456 "
    "(0f8fad5b-d9cb-469f-a165-70867728950e), request req_011abc"
)
SETTINGS = batch.Settings("antigravity", MODEL, EFFORT, "general", "source", 20)
ASK_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["answer", "keys"],
    "properties": {
        "answer": {"type": "string"},
        "keys": {"type": "array", "items": {"type": "string"}},
    },
}
ASK_TASK = Task(
    "Answer the question from the passages only.",
    ASK_SCHEMA,
    {"question": "What is BM25?", "passages": [{"id": "E1", "text": "BM25 ranks."}]},
)


@pytest.fixture
def fake(tmp_path, monkeypatch):
    agy = FakeAgy(tmp_path / "agy-bin")
    monkeypatch.setenv("PATH", on_path(agy))
    for name in (
        *antigravity.KEYS,
        "OPENAI_API_KEY",
        "CODEX_API_KEY",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)
    return agy


@pytest.fixture
def unlocked(monkeypatch):
    """Clear the fail-closed UNAVAILABLE gate inside offline adapter execution tests."""
    monkeypatch.setattr(antigravity, "UNAVAILABLE", None)


@pytest.fixture
def library(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    ids = []
    for name, body in (
        ("one", "Transcript one about evaluation and grounding."),
        ("two", "Transcript two about bounded offline runtimes."),
        ("three", "Transcript three about citation checks."),
    ):
        source = tmp_path / f"{name}.txt"
        source.write_text(body)
        ids.append(services.import_file(root, services.ImportRequest(source, name)))
    return root.resolve(), ids


def run_note(root, source_id, **changes):
    return services.analyze_source(
        root, replace(SETTINGS, **changes).request(source_id)
    )


def run_records(root):
    folder = root / ".knowquarry" / "antigravity"
    if not folder.is_dir():
        return []
    found = [
        (path.parent, json.loads(path.read_text()))
        for path in folder.glob("run-*/run.json")
    ]
    return sorted(found, key=lambda pair: pair[1]["started_at"])


def flag(args, name):
    return args[args.index(name) + 1]


def usage_with(groups, **extra):
    payload = copy.deepcopy(DEFAULT_USAGE)
    payload["command"]["data"]["groups"] = groups
    payload |= extra
    return payload


# ---------------------------------------------------------------------------
# 1. Fail-closed UNAVAILABLE gate (must stay active by default in XIA-109)
# ---------------------------------------------------------------------------


def test_default_unavailable_gate_blocks_every_entry_point(fake, library):
    root, ids = library
    assert isinstance(antigravity.UNAVAILABLE, str) and antigravity.UNAVAILABLE.strip()
    options = antigravity.Options(MODEL, EFFORT)
    context = {
        "source_id": ids[0],
        "source": {"language": "en", "caption_type": "manual"},
        "segments": [{"id": "s0001", "start_ms": 0, "end_ms": 1000, "text": "Hi."}],
    }
    for invoke in (
        lambda: antigravity.analyze(
            options, {}, "skill", context, 10, RunDiagnostics()
        ),
        lambda: antigravity.call(options, ASK_TASK, 10, RunDiagnostics()),
        lambda: antigravity.run_task(
            options, "Prompt", ASK_SCHEMA, b"{}", 10, RunDiagnostics()
        ),
        lambda: run_note(root, ids[0]),
    ):
        with pytest.raises(Failure) as caught:
            invoke()
        assert caught.value.code == ErrorCode.ENGINE_UNAVAILABLE
    with pytest.raises(Failure, match="disabled"):
        batch.review(root, ids[:1], SETTINGS)
    assert fake.calls == []
    assert not (root / "analyses").exists()


def test_honesty_documentation_boundaries():
    doc = (antigravity.__doc__ or "").lower()
    parse_doc = (antigravity.parse_stream.__doc__ or "").lower()
    assert "not preventive containment" in doc
    assert "not provide preventive" in parse_doc
    assert "never claims ephemeral" in doc


# ---------------------------------------------------------------------------
# 2. Success paths: single note analyze(), Ask/call(), cache hit & isolation
# ---------------------------------------------------------------------------


def test_single_note_analysis_isolation_telemetry_and_cache_reuse(
    fake, unlocked, library, monkeypatch
):
    root, ids = library
    for name in (
        *antigravity.KEYS,
        "OPENAI_API_KEY",
        "CODEX_API_KEY",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "HTTP_PROXY",
        "HTTPS_PROXY",
    ):
        monkeypatch.setenv(name, SECRET)

    prepared = analysis.prepare(
        root,
        SETTINGS.request(ids[0]),
        antigravity,
        antigravity.Options(MODEL, EFFORT),
    )
    published = run_note(root, ids[0])
    assert published.runtime == "antigravity"
    assert published.coverage == "partial"

    kinds = [call["kind"] for call in fake.calls]
    assert kinds == ["version", "login_status", "usage", "models", "stream"]
    login_call = fake.calls[1]
    assert login_call["has_settings"] is False  # Catches on-disk modelProvider.
    assert fake.calls[2]["settings"]["useG1Credits"] is False
    assert fake.calls[3]["settings"]["sharedServer"] == "off"

    (sent,) = fake.sent
    args = sent["args"]
    assert "--no-server" in args
    assert "--sandbox" in args
    assert "--disable-slash-commands" in args
    assert flag(args, "--agent") == antigravity.AGENT_NAME
    assert flag(args, "--input-format") == "stream-json"
    assert flag(args, "--output-format") == "stream-json"
    assert flag(args, "--model") == SLUG
    assert flag(args, "--print-timeout") == "20s"

    # Settings and schema are transient, private 0o600 files cleaned up on exit.
    assert sent["settings_mode"] == 0o600
    assert sent["schema_mode"] == 0o600
    assert sent["agent_mode"] == 0o600
    assert sent["settings"] == antigravity.transient_settings(Path(sent["cwd"]))
    assert sent["settings"]["permissions"]["deny"] == [
        "command(*)",
        "read_file(*)",
        "write_file(*)",
        "read_url(*)",
        "execute_url(*)",
        "mcp(*)",
    ]
    assert "excludeDefaultComponents: true" in sent["agent_file"]
    assert "tools: []" in sent["agent_file"]
    assert "mainAgent: true" in sent["agent_file"]
    assert "subagent: false" in sent["agent_file"]
    assert sent["schema"] == antigravity.RESPONSE_SCHEMA

    # IS-06: private work dir holds only the allowlisted agent config, zero user files,
    # and the temp root is deleted after execution.
    assert fake.last_work_isolated()
    assert set(sent["work_files"]) == ALLOWLISTED_WORK_FILES
    assert sent["work_user_files"] == []
    assert not Path(sent["cwd"]).parent.exists()

    # Exact reviewed JSON payload delivered in delimited untrusted block on stdin.
    assert sent["stdin_event"]["event"] == "user"
    blocks = sent["stdin_event"]["message"]["content"]
    assert len(blocks) == 2 and all(b["type"] == "text" for b in blocks)
    assert blocks[0]["text"].startswith(antigravity.RULES)
    assert fake.last_payload == encode(prepared.context).decode()

    # Zero secrets, forbidden env vars, or private workspace paths leak into any call.
    for call in fake.calls:
        assert SECRET not in json.dumps(call)
        assert str(root) not in json.dumps(call)
        env = call["env"]
        assert env["NO_COLOR"] == "1"
        assert env["AGY_CLI_GRAPHICS"] == "off"
        assert env["AGY_CLI_OSC94"] == "off"
        assert env["HOME"] == str(Path.home())
        assert not (
            {
                *antigravity.KEYS,
                "OPENAI_API_KEY",
                "CODEX_API_KEY",
                "ANTHROPIC_API_KEY",
                "ANTHROPIC_AUTH_TOKEN",
                "HTTP_PROXY",
                "HTTPS_PROXY",
            }
            & set(env)
        )

    # Published manifest & null span stripping.
    bundle = published.path.parent
    manifest = json.loads((bundle / "manifest.json").read_text())
    assert manifest["runtime"] == "antigravity"
    assert manifest["worker_sha256"] == "antigravity/1"
    assert manifest["auth_mode"] == "google-plan"
    assert manifest["model"] == MODEL
    assert manifest["requested_reasoning_effort"] == EFFORT
    assert manifest["max_budget_usd"] is None
    saved_note = json.loads((bundle / "analysis.json").read_text())
    assert "span" not in saved_note["items"][1]

    # Run record captures truthful subscription telemetry.
    ((run_dir, record),) = run_records(root)
    assert record["state"] == "published"
    assert record["provider"] == "antigravity"
    assert record["auth_mode"] == "google-plan"
    assert record["billing"] == "google_ai_plan"
    assert record["requested_model"] == MODEL
    assert record["effective_model_slug"] == SLUG
    assert record["requested_reasoning_effort"] == EFFORT
    assert record["effective_reasoning_effort"] == EFFORT
    assert record["runtime_version"] == "1.6.2"
    assert record["local_wall_ms"] >= 0
    assert record["telemetry"] == {
        "billing": "google_ai_plan",
        "cost_usd": None,
        "duration_ms": 420,
        "turns": 1,
        "usage": {
            "input_tokens": 120,
            "output_tokens": 30,
            "thinking_tokens": 15,
            "cache_read_tokens": 20,
            "total_tokens": 185,
        },
        "provider_message": None,
    }
    assert SECRET not in (run_dir / "run.json").read_text()
    assert "person@example.com" not in (run_dir / "run.json").read_text()

    # Exact cache hit makes zero subprocess calls even after removing `agy` from PATH.
    calls_before = len(fake.calls)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    again = run_note(root, ids[0])
    assert again == published
    assert len(fake.calls) == calls_before


def test_task_neutral_call_and_ask_contract(fake, unlocked, library):
    root, _ = library
    index = search.Index(root)
    found = evidence.gather(index, ("evaluation",))
    index.close()
    packet = answers.pack(root, "What does transcript one discuss?", found.passages)
    cite = packet.items[0].id
    planned = {
        "status": "answered",
        "summary": [
            {
                "text": "Transcript one discusses evaluation and grounding.",
                "support": "sources",
                "cites": [cite],
            }
        ],
        "points": [],
        "conflicts": [],
        "gaps": [],
    }
    fake.set(answer=planned)
    record = RunDiagnostics()
    answer = answers.ask(
        antigravity, antigravity.Options(MODEL, EFFORT), packet, 20, record
    )
    assert answer.status is answers.Status.ANSWERED
    assert answer.unverified == ()
    assert len(fake.sent) == 1
    assert fake.last_payload == encode(packet.payload()).decode()
    assert fake.sent[0]["prompt"] == antigravity.TASK_RULES + answers.INSTRUCTIONS
    assert fake.sent[0]["schema"] == answers.SCHEMA
    assert record.telemetry["cost_usd"] is None
    assert record.telemetry["turns"] == 1


# ---------------------------------------------------------------------------
# 3. Tool containment, init verification & post-execution rejection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "step",
    [
        {
            "event": "step_update",
            "step_update": {"step_type": "tool", "tool_name": "run_command"},
        },
        {
            "event": "step_update",
            "step_update": {"step_type": "tool", "tool_name": "read_file"},
        },
        {
            "event": "step_update",
            "step_update": {"step_type": "tool", "tool_name": "search_web"},
        },
        {
            "event": "step_update",
            "step_update": {"step_type": "tool", "tool_name": "schedule"},
        },
        {
            "event": "step_update",
            "step_update": {"step_type": "tool", "tool_name": "generate_image"},
        },
        {
            "event": "step_update",
            "step_update": {"step_type": "tool", "tool_name": "run_workflow"},
        },
        {
            "event": "step_update",
            "step_update": {
                "step_type": "subagent",
                "subagent_info": {"role": "helper"},
            },
        },
        {
            "event": "step_update",
            "step_update": {
                "step_type": "agent_response",
                "tool_name": "read_url",
            },
        },
        {
            "event": "step_update",
            "step_update": {
                "step_type": "agent_response",
                "tool_info": {"name": "mcp"},
            },
        },
        {
            "event": "step_update",
            "step_update": {
                "step_type": "agent_response",
                "subagent_info": {"id": "1"},
            },
        },
    ],
)
def test_tool_and_subagent_activity_rejected_even_on_success_exit_0(
    fake, unlocked, library, step
):
    root, ids = library
    fake.set(step_events=[step], exit_code=0)
    with pytest.raises(Failure) as caught:
        run_note(root, ids[0])
    assert caught.value.code == ErrorCode.TOOL_USE_DETECTED
    assert len(fake.sent) == 1
    assert not (root / "analyses").exists()
    ((_, record),) = run_records(root)
    assert record["state"] == ErrorCode.TOOL_USE_DETECTED


@pytest.mark.parametrize(
    "tools", [["run_command"], ["search_web"], {"a": 1}, None, DELETE]
)
def test_non_empty_or_missing_init_tools_rejected(fake, unlocked, library, tools):
    root, ids = library
    fake.set(init_event={"tools": tools}, exit_code=0)
    with pytest.raises(Failure) as caught:
        run_note(root, ids[0])
    assert caught.value.code == ErrorCode.TOOL_USE_DETECTED
    assert len(fake.sent) == 1
    assert not (root / "analyses").exists()


@pytest.mark.parametrize(
    "init_override",
    [
        {"agent": "default"},
        {"agent": ""},
        {"agent": None},
        {"agent": DELETE},
        {"model": "gemini-4-carbon-medium"},
        {"model": "gemini-4-neon-high"},
        {"model": None},
        {"model": DELETE},
    ],
)
def test_init_agent_or_model_mismatch_or_missing_rejected(
    fake, unlocked, library, init_override
):
    root, ids = library
    fake.set(init_event=init_override, exit_code=0)
    with pytest.raises(Failure) as caught:
        run_note(root, ids[0])
    assert caught.value.code == ErrorCode.PROVIDER_ERROR
    assert len(fake.sent) == 1
    assert not (root / "analyses").exists()


# ---------------------------------------------------------------------------
# 4. Stream parsing: malformed/truncated JSON, non-SUCCESS exit 0, zero-turn usage
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "changes",
    [
        {"raw_stdout": '{"event": "result", "result": {"status": "SUCCESS"}\n'},
        {"raw_stdout": "not json at all\n"},
        {"raw_stdout": "[1, 2, 3]\n"},
        {"omit_result": True},
        {
            "extra_result_events": [
                {
                    "event": "result",
                    "result": {
                        "status": "SUCCESS",
                        "num_turns": 1,
                        "structured_output": {},
                    },
                }
            ]
        },
        {"result_overrides": {"num_turns": 0}},
        {"result_overrides": {"num_turns": 2}},
        {"result_overrides": {"num_turns": True}},
        {"answer": None},
        {"answer": ["not", "an", "object"]},
        {"answer": "plain text"},
    ],
)
def test_malformed_truncated_or_invalid_stream_fails_closed(
    fake, unlocked, library, changes
):
    root, ids = library
    fake.set(**changes)
    with pytest.raises(Failure) as caught:
        run_note(root, ids[0])
    assert caught.value.code == ErrorCode.INVALID_RESPONSE
    assert len(fake.sent) == 1
    assert not (root / "analyses").exists()


@pytest.mark.parametrize(
    "changes",
    [
        {"omit_init": True},
        {
            "pre_init_events": [
                {
                    "event": "step_update",
                    "step_update": {"step_type": "user_input", "state": "DONE"},
                }
            ]
        },
        {
            "extra_init_events": [
                {
                    "event": "init",
                    "init": {
                        "agent": antigravity.AGENT_NAME,
                        "model": SLUG,
                        "tools": [],
                    },
                }
            ]
        },
        {
            "step_events": [
                {"event": "hook_started", "hook_started": {"name": "SessionStart"}}
            ]
        },
        {
            "step_events": [
                {
                    "event": "step_update",
                    "step_update": {"step_type": "search_web", "state": "DONE"},
                }
            ]
        },
    ],
)
def test_missing_or_invalid_init_and_unknown_events_fail_closed(
    fake, unlocked, library, changes
):
    root, ids = library
    fake.set(**changes)
    with pytest.raises(Failure) as caught:
        run_note(root, ids[0])
    assert caught.value.code == ErrorCode.PROVIDER_ERROR
    assert len(fake.sent) == 1
    assert not (root / "analyses").exists()


@pytest.mark.parametrize(
    ("status", "extra", "exit_code", "expected"),
    [
        ("CANCELED", {}, 0, ErrorCode.CANCELLED),
        ("INTERRUPTED", {}, 0, ErrorCode.CANCELLED),
        (
            "ERROR",
            {"error": "RESOURCE_EXHAUSTED: 429 quota limit reached"},
            0,
            ErrorCode.QUOTA_EXHAUSTED,
        ),
        (
            "ERROR",
            {"error": "AI credits balance exhausted"},
            1,
            ErrorCode.QUOTA_EXHAUSTED,
        ),
        (
            "ERROR",
            {"error": {"code": 429, "message": "Too many requests"}},
            1,
            ErrorCode.QUOTA_EXHAUSTED,
        ),
        (
            "ERROR",
            {"error": "401 Unauthenticated: login expired"},
            0,
            ErrorCode.AUTH_REJECTED,
        ),
        ("ERROR", {"error": "403 Access disabled"}, 1, ErrorCode.AUTH_REJECTED),
        ("ERROR", {"error": "Deadline exceeded / print-timeout"}, 0, ErrorCode.TIMEOUT),
        ("ERROR", {"error": "stopped"}, 3, ErrorCode.TIMEOUT),
        ("ERROR", {"error": "Internal backend failure"}, 0, ErrorCode.PROVIDER_ERROR),
        ("INVALID", {}, 0, ErrorCode.PROVIDER_ERROR),
        ("WAITING", {}, 0, ErrorCode.PROVIDER_ERROR),
        ("RUNNING", {}, 0, ErrorCode.PROVIDER_ERROR),
    ],
)
def test_non_success_status_fails_closed_and_normalizes_zero_turn_usage(
    fake, unlocked, library, status, extra, exit_code, expected
):
    root, ids = library
    fake.set(
        result_overrides={
            "status": status,
            "num_turns": 0,
            "usage": {
                "input_tokens": 0,
                "output_tokens": 0,
                "thinking_tokens": 0,
                "cache_read_tokens": 0,
                "total_tokens": 0,
            },
            **extra,
        },
        exit_code=exit_code,
    )
    with pytest.raises(Failure) as caught:
        run_note(root, ids[0])
    assert caught.value.code == expected
    assert len(fake.sent) == 1
    assert not (root / "analyses").exists()
    ((_, record),) = run_records(root)
    assert record["state"] == expected
    assert record["telemetry"]["cost_usd"] is None
    assert record["telemetry"]["turns"] == 0
    # Zero-turn error telemetry must normalize to None (`unknown != 0`).
    assert record["telemetry"]["usage"] is None


@pytest.mark.parametrize(
    ("exit_code", "expected"),
    [(3, ErrorCode.TIMEOUT), (1, ErrorCode.PROCESS_FAILED)],
)
def test_empty_stdout_exit_codes_classified_strictly(
    fake, unlocked, library, exit_code, expected
):
    root, ids = library
    fake.set(raw_stdout="", exit_code=exit_code)
    with pytest.raises(Failure) as caught:
        run_note(root, ids[0])
    assert caught.value.code == expected
    assert len(fake.sent) == 1


# ---------------------------------------------------------------------------
# 5. Executable, version, and auth/billing preflight gates (0 model calls)
# ---------------------------------------------------------------------------


def test_missing_and_unsupported_cli_versions_fail_closed_with_zero_model_calls(
    fake, unlocked, library
):
    root, ids = library
    for bad_version in (
        "1.6.0",
        "1.5.22",
        "1.7.0",
        "2.0.0",
        "99.0.0",
        "bad-version",
        "",
    ):
        fake.set(version=bad_version)
        detected = antigravity.detect()
        assert detected["installed"] is True and detected["supported"] is False
        with pytest.raises(Failure) as caught:
            run_note(root, ids[0])
        assert caught.value.code == ErrorCode.RUNTIME_OUTDATED
    assert antigravity.supported("1.6.1") is True
    assert antigravity.supported("1.6.2") is True
    assert antigravity.supported("1.6.9") is True
    assert antigravity.supported("1.7.0") is False
    assert antigravity.supported("2.0.0") is False
    assert antigravity.supported("99.0.0") is False

    fake.path.unlink()
    detected = antigravity.detect()
    assert detected["installed"] is False and detected["login"] == "unavailable"
    with pytest.raises(Failure) as caught:
        run_note(root, ids[0])
    assert caught.value.code == ErrorCode.EXECUTABLE_MISSING
    assert fake.sent == []


@pytest.mark.parametrize(
    ("changes", "expected_login"),
    [
        (
            {
                "login_status_text": "",
                "login_status_stderr": "Not signed in.",
                "login_status_rc": 1,
            },
            "signed_out",
        ),
        (
            {
                "login_status_text": "",
                "login_status_stderr": (
                    'Error: modelProvider is set to "gemini" in settings.json, '
                    "but the GEMINI_API_KEY environment variable is not set."
                ),
                "login_status_rc": 1,
            },
            "api_or_cloud",
        ),
        (
            {"login_status_text": "Authenticated via Google Cloud ADC."},
            "api_or_cloud",
        ),
        (
            {"login_status_text": "Signed in with API key."},
            "api_or_cloud",
        ),
        (
            {"login_status_text": "Signed in as person@example.com."},
            "unknown",
        ),
        (
            {
                "usage_raw": "Usage is not available with a Gemini API key.",
                "usage_rc": 1,
            },
            "api_or_cloud",
        ),
        (
            {
                "usage_payload": usage_with(
                    [
                        {
                            "name": "Gemini Models",
                            "description": "Google Cloud Vertex PAYG",
                            "buckets": [{"id": "gemini-5h"}, {"id": "gemini-weekly"}],
                        }
                    ]
                )
            },
            "api_or_cloud",
        ),
        (
            {
                "usage_payload": usage_with(
                    [
                        {
                            "name": "Gemini Models",
                            "buckets": [{"id": "gemini-5h"}, {"id": "gemini-weekly"}],
                        },
                        {
                            "name": "Workspace AI Credits",
                            "buckets": [{"id": "workspace-monthly"}],
                        },
                    ]
                )
            },
            "other_plan",
        ),
        (
            {
                "usage_payload": usage_with(
                    [
                        {
                            "name": "Gemini Models",
                            "description": "Gemini Teams plan quota",
                            "buckets": [{"id": "gemini-5h"}, {"id": "gemini-weekly"}],
                        }
                    ]
                )
            },
            "other_plan",
        ),
        (
            {
                "usage_payload": usage_with(
                    [
                        {
                            "name": "Gemini Enterprise",
                            "buckets": [{"id": "gemini-5h"}, {"id": "gemini-weekly"}],
                        }
                    ]
                )
            },
            "other_plan",
        ),
        (
            {
                "usage_payload": usage_with(
                    [
                        {
                            "name": "Gemini Models",
                            "description": "Pay-as-you-go billing",
                            "buckets": [{"id": "gemini-5h"}, {"id": "gemini-weekly"}],
                        }
                    ]
                )
            },
            "other_plan",
        ),
        (
            {
                "usage_payload": usage_with(
                    [
                        {
                            "name": "Gemini Models",
                            "buckets": [{"id": "gemini-weekly"}],
                        }
                    ]
                )
            },
            "other_plan",
        ),
        (
            {"usage_payload": usage_with([])},
            "unknown",
        ),
        (
            {"usage_raw": "not-json"},
            "unknown",
        ),
        (
            {"usage_payload": {"status": "ERROR", "message": "unknown"}},
            "unknown",
        ),
    ],
)
def test_auth_and_billing_ambiguity_fails_closed_before_dispatch(
    fake, unlocked, library, changes, expected_login
):
    root, ids = library
    fake.set(**changes)
    detected = antigravity.detect()
    assert detected["login"] == expected_login
    assert "person@example.com" not in json.dumps(detected)
    with pytest.raises(Failure) as caught:
        run_note(root, ids[0])
    assert caught.value.code == ErrorCode.AUTH_MISMATCH
    assert fake.sent == []


def test_detect_reports_unused_key_and_strips_it(fake, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)
    detected = antigravity.detect()
    assert detected["installed"] is True
    assert detected["supported"] is True
    assert detected["login"] == "google_ai_plan"
    assert detected["unused_key"] is True
    assert "person@example.com" not in json.dumps(detected)


# ---------------------------------------------------------------------------
# 6. Model catalog discovery, recommendations & option validation
# ---------------------------------------------------------------------------


def test_model_catalog_parsing_and_recommendation(fake):
    catalog = antigravity.model_catalog()
    assert catalog == {
        "gemini-4-neon": ("low", "medium", "high", "xhigh"),
        "gemini-4-carbon": ("low", "medium", "high"),
        "gemini-helium": ("medium", "high"),
        "gemini-4-hydrogen": ("medium",),
    }
    assert "gemini-pro-orchestrator" not in catalog
    assert "claude-opus-5-5" not in catalog
    assert antigravity.list_models() == list(catalog)
    assert antigravity.model_efforts("gemini-4-neon") == (
        "low",
        "medium",
        "high",
        "xhigh",
    )
    assert antigravity.model_efforts("unknown-model") == ()
    assert antigravity.model_efforts(None) == ()
    assert antigravity.recommended_model(list(catalog)) == "gemini-4-neon"
    assert (
        antigravity.recommended_model(["gemini-4-hydrogen", "gemini-4-carbon"])
        == "gemini-4-carbon"
    )
    assert antigravity.recommended_model(["gemini-custom"]) is None
    assert antigravity.recommended_model(None) is None


@pytest.mark.parametrize(
    ("overrides", "expected_code"),
    [
        ({"allow_remote": False}, ErrorCode.CONSENT_REQUIRED),
        ({"model": None, "use_provider_default": True}, ErrorCode.INVALID_OPTIONS),
        ({"model": "gemini-pro-orchestrator"}, ErrorCode.INVALID_OPTIONS),
        ({"model": "claude-opus-5-5"}, ErrorCode.INVALID_OPTIONS),
        ({"model": "gpt-6.2-sol"}, ErrorCode.INVALID_OPTIONS),
        ({"model": "gemini-4-neon-medium"}, ErrorCode.INVALID_OPTIONS),
        ({"reasoning_effort": None}, ErrorCode.INVALID_OPTIONS),
        ({"reasoning_effort": "minimal"}, ErrorCode.INVALID_OPTIONS),
        ({"reasoning_effort": "ultra"}, ErrorCode.INVALID_OPTIONS),
        ({"auth": "api-key"}, ErrorCode.INVALID_OPTIONS),
        ({"allow_paid_api": True}, ErrorCode.INVALID_OPTIONS),
        ({"max_budget_usd": 1.0}, ErrorCode.INVALID_OPTIONS),
    ],
)
def test_options_validation_fails_closed_before_any_call(
    fake, unlocked, overrides, expected_code
):
    args = Namespace(
        allow_remote=True,
        model=MODEL,
        use_provider_default=False,
        auth=None,
        allow_paid_api=False,
        max_budget_usd=None,
        reasoning_effort=EFFORT,
    )
    for key, value in overrides.items():
        setattr(args, key, value)
    with pytest.raises(Failure) as caught:
        antigravity.Options.from_args(args)
    assert caught.value.code == expected_code
    if overrides.get("model") == "gemini-4-neon-medium":
        assert "set reasoning effort separately" in str(caught.value)
    assert fake.calls == []


@pytest.mark.parametrize(
    ("model", "effort"),
    [
        ("gemini-9-nonexistent", "medium"),
        ("gemini-4-carbon", "xhigh"),
        ("gemini-4-hydrogen", "high"),
    ],
)
def test_unverified_model_or_effort_refused_before_dispatch(
    fake, unlocked, library, model, effort
):
    root, ids = library
    with pytest.raises(Failure) as caught:
        run_note(root, ids[0], model=model, reasoning_effort=effort)
    assert caught.value.code == ErrorCode.INVALID_OPTIONS
    assert fake.sent == []


# ---------------------------------------------------------------------------
# 7. Timeout, cancel, process-group cleanup, limits, lock, batch & redaction
# ---------------------------------------------------------------------------


def test_timeout_and_cancel_kill_process_group_and_clean_temp_dir(
    fake, unlocked, library, tmp_path
):
    root, ids = library
    marker = tmp_path / "grandchild-survived"
    fake.set(
        seconds=30,
        spawn_grandchild=str(marker),
        stderr_text=f"Timeout detail {ACCOUNT}\n",
    )
    with pytest.raises(Failure) as caught:
        run_note(root, ids[0], timeout=0.4)
    assert caught.value.code == ErrorCode.TIMEOUT
    assert len(fake.sent) == 1
    assert not Path(fake.sent[0]["cwd"]).parent.exists()
    time.sleep(0.7)
    assert not marker.exists(), "grandchild survived timeout process-group kill"

    marker2 = tmp_path / "grandchild-survived-cancel"
    fake.set(seconds=30, spawn_grandchild=str(marker2))

    class CancelOnceSent:
        def is_set(self):
            return len(fake.sent) == 2

    with pytest.raises(Failure) as caught:
        services.analyze_source(root, SETTINGS.request(ids[1], CancelOnceSent()))
    assert caught.value.code == ErrorCode.CANCELLED
    assert len(fake.sent) == 2
    assert not Path(fake.sent[1]["cwd"]).parent.exists()
    time.sleep(0.7)
    assert not marker2.exists(), "grandchild survived cancel process-group kill"
    assert not (root / "analyses").exists()


def test_output_limit_and_request_size_boundaries(fake, unlocked, library):
    root, ids = library
    # Task request-size boundaries fail closed before any subprocess starts.
    for bad_task, expected in (
        (Task("", ASK_SCHEMA, {}), ErrorCode.INVALID_OPTIONS),
        (Task("Do it.", {"type": "array"}, {}), ErrorCode.INVALID_OPTIONS),
        (Task("x" * ARGUMENT_LIMIT, ASK_SCHEMA, {}), ErrorCode.INPUT_TOO_LARGE),
        (
            Task("Do it.", ASK_SCHEMA, {"x": "z" * REQUEST_LIMIT}),
            ErrorCode.INPUT_TOO_LARGE,
        ),
    ):
        with pytest.raises(Failure) as caught:
            antigravity.call(
                antigravity.Options(MODEL, EFFORT), bad_task, 10, RunDiagnostics()
            )
        assert caught.value.code == expected
    assert fake.calls == []

    # Oversized single note refused without truncation during prepare().
    big = root.parent / "oversized.txt"
    big.write_bytes(("word " * 110_000).encode())
    big_id = services.import_file(root, services.ImportRequest(big, title="Oversized"))
    with pytest.raises(analysis.InputTooLarge, match="no truncation"):
        run_note(root, big_id)
    assert fake.calls == []

    # Note right at the 512,000-byte analysis limit is sent whole without shortening.
    skill = "\n".join(
        (resources.skill_dir() / name).read_text()
        for name in ("SKILL.md", "contract.md")
    )
    profile = json.loads((resources.profiles_dir() / "general.yaml").read_bytes())
    base_ctx = {
        "source_id": "local:" + "a" * 64,
        "source": {"language": "en", "caption_type": "manual"},
        "segments": [{"id": "s0001", "start_ms": 0, "end_ms": 1000, "text": ""}],
    }
    base_len = len(encode({**base_ctx, "profile": profile, "skill": skill}))
    fill = "w" * (511_950 - base_len)
    ctx = {
        **base_ctx,
        "segments": [{**base_ctx["segments"][0], "text": fill}],
    }
    assert 511_000 < len(encode({**ctx, "profile": profile, "skill": skill})) <= 512_000
    note = antigravity.analyze(
        antigravity.Options(MODEL, EFFORT), profile, skill, ctx, 20, RunDiagnostics()
    )
    assert note["source_id"] == ctx["source_id"]
    assert fake.last_payload == encode(ctx).decode()

    # Response exceeding OUTPUT_LIMIT fails closed.
    fake.set(raw_stdout_bytes=OUTPUT_LIMIT + 32_768)
    with pytest.raises(Failure) as caught:
        run_note(root, ids[0])
    assert caught.value.code == ErrorCode.OUTPUT_LIMIT


def test_workspace_lock_and_batch_quota_stop_without_retries(fake, unlocked, library):
    root, ids = library
    with (root / ".runtime.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            with pytest.raises(Failure) as caught:
                run_note(root, ids[0])
            assert caught.value.code == ErrorCode.BUSY
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
    assert fake.calls == []

    fake.set(
        problems=[
            {},
            {
                "result_overrides": {
                    "status": "ERROR",
                    "num_turns": 0,
                    "error": f"429 usage limit {ACCOUNT}",
                },
                "stderr_text": f"Denied {ACCOUNT}\n",
                "exit_code": 1,
            },
        ]
    )
    reviewed = batch.review(root, ids, SETTINGS, policy=Policy.MISSING)
    paused = batch.run(root, reviewed, authorized=True)
    assert paused.state is BatchState.PAUSED
    assert paused.code == ErrorCode.QUOTA_EXHAUSTED
    assert len(fake.sent) == 2  # Item 1 succeeded, item 2 failed once, item 3 unsent.
    assert [item.state for item in paused.items] == [
        ItemState.COMPLETED,
        ItemState.FAILED,
        ItemState.PENDING,
    ]

    # Verify redaction in both run.json provider_message and stderr.txt.
    records = run_records(root)
    assert len(records) == 2
    ((failed_dir, failed_record),) = [
        pair for pair in records if pair[1]["source_id"] == ids[1]
    ]
    assert failed_record["state"] == ErrorCode.QUOTA_EXHAUSTED
    expected_redacted = "Denied for [EMAIL] in [ID] ([ID]), request req_011abc"
    assert (failed_dir / "stderr.txt").read_text().strip() == expected_redacted
    assert (
        failed_record["telemetry"]["provider_message"]
        == "429 usage limit for [EMAIL] in [ID] ([ID]), request req_011abc"
    )
    for text in (
        (failed_dir / "run.json").read_text(),
        (failed_dir / "stderr.txt").read_text(),
    ):
        assert "example.co.uk" not in text
        assert "AbCdEf" not in text
        assert "0f8fad5b" not in text

    # Resuming requires fresh review_again() + explicit consent.
    fresh = batch.review_again(root, paused, retry=False)
    assert [item.source_id for item in fresh.send] == [ids[2]]
    resumed = batch.run(root, fresh, authorized=True)
    assert resumed.state is BatchState.COMPLETED
    assert len(fake.sent) == 3

    # Note runs feed past_usage; Ask runs (`task: "ask"`) stay excluded.
    past = batch.past_usage(root, "antigravity")
    assert past is not None and past.runs == 2 and past.input_tokens == 120
    ask_dir = root / ".knowquarry" / "antigravity" / "run-ask-check"
    ask_dir.mkdir(parents=True, exist_ok=True)
    (ask_dir / "run.json").write_bytes(
        encode(
            {
                "provider": "antigravity",
                "task": "ask",
                "state": "published",
                "local_wall_ms": 99999,
                "telemetry": {"usage": {"input_tokens": 99999}},
            }
        )
    )
    assert batch.past_usage(root, "antigravity") == past


def test_antigravity_notes_coexist_with_other_engines_and_count_for_missing_policy(
    fake, unlocked, library, tmp_path
):
    root, ids = library
    local_candidate = tmp_path / "local.json"
    local_candidate.write_bytes(
        encode(
            {
                "schema_version": 1,
                "source_id": ids[0],
                "items": [
                    {
                        "section": "Walkthrough",
                        "kind": "source_claim",
                        "text": "Local note.",
                        "refs": ["s0001"],
                        "span": ["s0001", "s0001"],
                    }
                ],
            }
        )
    )
    local_res = analysis.analyze(
        root,
        Namespace(
            source_id=ids[0],
            provider=None,
            candidate=local_candidate,
            profile="general",
            timeout=20,
            output_language="source",
        ),
    )
    local_dir = Path(local_res["directory"])
    local_bytes = (local_dir / "analysis.json").read_bytes()

    # Policy.MISSING skips the already-noted source and sends only the missing one.
    reviewed = batch.review(root, ids[:2], SETTINGS, policy=Policy.MISSING)
    assert [item.source_id for item in reviewed.has_note] == [ids[0]]
    assert [item.source_id for item in reviewed.send] == [ids[1]]

    # Policy.CURRENT writes an Antigravity note alongside the existing local note without overwriting it.
    agy_res = run_note(root, ids[0])
    assert agy_res.path.parent != local_dir
    assert (local_dir / "analysis.json").read_bytes() == local_bytes
    by_id = {c.source.source_id: c for c in batch.candidates(root)}
    assert by_id[ids[0]].analyzed is True
    assert by_id[ids[1]].analyzed is False


# ---------------------------------------------------------------------------
# 10. Independent documented stream-json protocol fixtures (MB1 / MB2)
# ---------------------------------------------------------------------------

DOCUMENTED_FIXTURES = json.loads(
    (
        Path(__file__).parent
        / "fixtures"
        / "antigravity"
        / "documented_stream_events.json"
    ).read_text()
)["cases"]


def _replay_documented(case_name: str):
    case = DOCUMENTED_FIXTURES[case_name]
    raw = ("\n".join(case["lines"]) + "\n").encode("utf-8")
    options = antigravity.Options(MODEL, EFFORT)
    record = RunDiagnostics(exit_code=case["exit_code"])
    return antigravity.parse_stream(
        raw, case["expected_model"], options, record
    ), record


def test_documented_nested_stream_success_parses_verbatim():
    """Fails against the old 2a34a06 flat parser; passes against documented nested events."""
    output, record = _replay_documented("clean_success_documented")
    assert output == {"major": 2, "minor": 14, "patch": 3}
    assert record.telemetry["cost_usd"] is None
    assert record.telemetry["turns"] == 1
    assert record.telemetry["duration_ms"] == 6880
    assert record.telemetry["usage"] == {
        "input_tokens": 10418,
        "output_tokens": 589,
        "thinking_tokens": 551,
        "cache_read_tokens": 8113,
        "total_tokens": 11007,
    }


@pytest.mark.parametrize(
    ("case_name", "expected_code", "expected_fragment"),
    [
        ("init_exposing_run_command", ErrorCode.TOOL_USE_DETECTED, "exposed tools"),
        (
            "tool_step_run_command_verbatim",
            ErrorCode.TOOL_USE_DETECTED,
            "tool or subagent",
        ),
        ("subagent_step_documented", ErrorCode.TOOL_USE_DETECTED, "tool or subagent"),
        ("wrong_model_documented", ErrorCode.PROVIDER_ERROR, "different model"),
        ("wrong_agent_documented", ErrorCode.PROVIDER_ERROR, "different agent"),
        ("quota_error_documented", ErrorCode.QUOTA_EXHAUSTED, "Not retried"),
        ("auth_error_documented", ErrorCode.AUTH_REJECTED, "refused"),
        ("slash_command_error_verbatim", ErrorCode.PROVIDER_ERROR, "successful result"),
        ("success_with_error_field", ErrorCode.PROVIDER_ERROR, "successful result"),
        ("flat_legacy_rejected", ErrorCode.INVALID_RESPONSE, "stream-json"),
        ("missing_init", ErrorCode.PROVIDER_ERROR, "initialization"),
        ("init_not_first", ErrorCode.PROVIDER_ERROR, "initialization"),
        ("init_missing_tools", ErrorCode.TOOL_USE_DETECTED, "empty tools"),
        ("init_null_tools", ErrorCode.TOOL_USE_DETECTED, "empty tools"),
        ("init_missing_agent", ErrorCode.PROVIDER_ERROR, "initialization"),
        ("init_missing_model", ErrorCode.PROVIDER_ERROR, "initialization"),
        ("unknown_event_hook_started", ErrorCode.PROVIDER_ERROR, "unrecognized"),
        ("unknown_event_tool_call", ErrorCode.TOOL_USE_DETECTED, "tool or subagent"),
        ("unknown_step_type_search_web", ErrorCode.PROVIDER_ERROR, "unrecognized"),
        (
            "unknown_step_type_upper_tool",
            ErrorCode.TOOL_USE_DETECTED,
            "tool or subagent",
        ),
    ],
)
def test_documented_stream_negative_and_regression_cases_fail_closed(
    case_name, expected_code, expected_fragment
):
    with pytest.raises(Failure) as caught:
        _replay_documented(case_name)
    assert caught.value.code == expected_code
    assert expected_fragment in str(caught.value)


# ---------------------------------------------------------------------------
# 11. Live-dispatch blockers resolved offline (L2, L4, L7) & mutation gaps
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "violation",
    [
        {"init_event": {"tools": ["run_command"]}},
        {
            "step_events": [
                {
                    "event": "step_update",
                    "step_update": {"step_type": "tool", "tool_name": "search_web"},
                }
            ]
        },
        {"omit_init": True},
        {
            "step_events": [
                {"event": "hook_started", "hook_started": {"name": "SessionStart"}}
            ]
        },
    ],
)
def test_batch_stops_immediately_on_first_tool_or_isolation_violation(
    fake, unlocked, library, violation
):
    """L2: Tool use or isolation violation on item 1 pauses the batch at once (0 more calls)."""
    root, ids = library
    fake.set(problems=[violation, {}, {}])
    reviewed = batch.review(root, ids, SETTINGS, policy=Policy.MISSING)
    paused = batch.run(root, reviewed, authorized=True)
    assert paused.state is BatchState.PAUSED
    assert len(fake.sent) == 1
    assert [item.state for item in paused.items] == [
        ItemState.FAILED,
        ItemState.PENDING,
        ItemState.PENDING,
    ]


@pytest.mark.parametrize(
    "extra_data",
    [
        {"plan": "Business Standard"},
        {"plan": {"name": "Gemini Team"}},
        {"planTier": "WORKSPACE_TEAM"},
        {"account_type": "workspace"},
        {"overages_enabled": True},
        {"useG1Credits": True},
        {"plan": "Unknown Corp Plan"},
        {
            "groups": [
                {
                    "name": "Gemini Models",
                    "buckets": [
                        {"id": "gemini-5h", "remaining_fraction": 1.0},
                        {"id": "gemini-weekly", "remaining_fraction": 1.0},
                    ],
                },
                {
                    "name": "Claude and GPT models",
                    "description": "Pay-as-you-go billing for third-party models",
                    "buckets": [],
                },
            ]
        },
    ],
)
def test_tightened_billing_route_rejects_business_team_workspace_and_overage(
    fake, unlocked, library, extra_data
):
    """L4: Business, Team, Workspace, overage, and ambiguous usage routes fail closed."""
    root, ids = library
    payload = copy.deepcopy(DEFAULT_USAGE)
    payload["command"]["data"] |= extra_data
    fake.set(usage_payload=payload)
    assert antigravity.detect()["login"] == "other_plan"
    with pytest.raises(Failure) as caught:
        run_note(root, ids[0])
    assert caught.value.code == ErrorCode.AUTH_MISMATCH
    assert fake.sent == []


def test_preflight_passes_no_server_respects_cancel_and_kills_grandchildren(
    fake, unlocked, library, tmp_path
):
    """L7: Preflight uses --no-server, honors cancel promptly, and kills grandchildren."""
    import threading

    root, ids = library
    run_note(root, ids[0])
    login_call = next(c for c in fake.calls if c["kind"] == "login_status")
    assert login_call["has_settings"] is False
    assert login_call["has_no_server"] is True

    marker = tmp_path / "preflight-orphan"
    fake.set(
        login_status_seconds=10,
        login_status_spawn_grandchild=str(marker),
    )
    cancel = threading.Event()
    threading.Timer(0.15, cancel.set).start()
    started = time.monotonic()
    with pytest.raises(Failure) as caught:
        services.analyze_source(root, SETTINGS.request(ids[1], cancel=cancel))
    elapsed = time.monotonic() - started
    assert caught.value.code == ErrorCode.CANCELLED
    assert elapsed < 3.0
    time.sleep(0.7)
    assert not marker.exists(), "preflight grandchild survived cancel"


def test_behavioral_settings_and_analysis_gate_mutation_guards(
    fake, library, monkeypatch
):
    """Mutation guards: analysis.analyze gate and every transient_settings isolation key."""
    root, ids = library
    # Guard 1: analysis.analyze blocks on UNAVAILABLE before calling adapter.analyze/run_task.
    called = []
    with monkeypatch.context() as mp:
        mp.setattr(antigravity, "analyze", lambda *a, **k: called.append("analyze"))
        mp.setattr(antigravity, "run_task", lambda *a, **k: called.append("run_task"))
        with pytest.raises(Failure) as caught:
            analysis.analyze(root, SETTINGS.request(ids[0]))
        assert caught.value.code == ErrorCode.ENGINE_UNAVAILABLE
    assert called == []
    assert fake.calls == []

    # Guard 2: engines.model_efforts never spawns agy while UNAVAILABLE is active.
    assert engines.model_efforts("antigravity", MODEL) == ()
    assert fake.calls == []

    # Guard 3: Every isolation field in transient_settings reaches agy as specified.
    monkeypatch.setattr(antigravity, "UNAVAILABLE", None)
    published = run_note(root, ids[0])
    sent_settings = fake.sent[-1]["settings"]
    assert sent_settings["modelProvider"] == ""
    assert sent_settings["useG1Credits"] is False
    assert sent_settings["agentMode"] == ""
    assert sent_settings["toolPermission"] == "strict"
    assert sent_settings["allowNonWorkspaceAccess"] is False
    assert sent_settings["enableTerminalSandbox"] is True
    assert sent_settings["disableSlashCommands"] is True
    assert sent_settings["sharedServer"] == "off"
    assert sent_settings["permissions"] == {
        "allow": [],
        "ask": [],
        "deny": [
            "command(*)",
            "read_file(*)",
            "write_file(*)",
            "read_url(*)",
            "execute_url(*)",
            "mcp(*)",
        ],
    }

    # Guard 4: note_access.evidence surfaces Antigravity run records.
    detail = note_access.evidence(root, published.path)
    assert "Antigravity" in detail or "antigravity" in detail.lower()
