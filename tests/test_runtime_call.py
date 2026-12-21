"""The task-neutral engine call (XIA-100) keeps every safeguard of note analysis.

Fake Codex and fake Claude Code only: no network, no account, no model. Each test checks
what reaches the command line, its environment and stdin, and that a refusal or failure
happens once, before or instead of anything being sent.
"""

import json
import threading
from pathlib import Path

import pytest
from fake_claude import SIGNED_OUT, FakeClaude, on_path
from fake_codex import FakeCodex

from knowquarry import claude_code, claude_plan, codex
from knowquarry.archive import Failure, encode
from knowquarry.runtime import (
    ARGUMENT_LIMIT,
    REQUEST_LIMIT,
    ErrorCode,
    RunDiagnostics,
    Task,
)

PAID_KEY = "sk-fixture-openai-never-use"
CODEX_KEY = "fixture-codex-key-never-send"
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["answer", "keys"],
    "properties": {
        "answer": {"type": "string"},
        "keys": {"type": "array", "items": {"type": "string"}},
    },
}
TASK = Task(
    "Answer the question from the passages only.",
    SCHEMA,
    {"question": "What is BM25?", "passages": [{"id": "p1", "text": "BM25 ranks."}]},
)
OPUS = "claude-opus-5-5"


@pytest.fixture
def fake_codex(tmp_path, monkeypatch):
    fake = FakeCodex(tmp_path / "codex-bin")
    monkeypatch.setenv("PATH", on_path(fake))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    # Paid credentials in the caller's environment must never reach a ChatGPT-mode run.
    monkeypatch.setenv("OPENAI_API_KEY", PAID_KEY)
    monkeypatch.setenv("CODEX_API_KEY", CODEX_KEY)
    return fake


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    fake = FakeClaude(tmp_path / "claude-bin")
    monkeypatch.setenv("PATH", on_path(fake))
    monkeypatch.setenv("ANTHROPIC_API_KEY", PAID_KEY)  # Must never reach Claude Code.
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", PAID_KEY)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    return fake


CODEX_OPTIONS = codex.Options("codex-test", "chatgpt", None)
CLAUDE_OPTIONS = claude_plan.Options(OPUS, "medium")


def codex_call(task=TASK, record=None, timeout=10):
    return codex.call(CODEX_OPTIONS, task, timeout, record or RunDiagnostics())


def claude_call(task=TASK, record=None, timeout=10):
    return claude_plan.call(CLAUDE_OPTIONS, task, timeout, record or RunDiagnostics())


def code(caught):
    return caught.value.code


# The request is checked before anything starts.


@pytest.mark.parametrize(
    ("task", "expected"),
    [
        (Task("", SCHEMA, {}), ErrorCode.INVALID_OPTIONS),
        (Task("  \n", SCHEMA, {}), ErrorCode.INVALID_OPTIONS),
        (Task("Do it.", {"type": "array"}, {}), ErrorCode.INVALID_OPTIONS),
        (Task("Do it.", SCHEMA, ["not", "an", "object"]), ErrorCode.INVALID_OPTIONS),
        (Task("Do it.", SCHEMA, {"x": float("nan")}), ErrorCode.INVALID_OPTIONS),
        (Task("Do it.", SCHEMA, {"x": object()}), ErrorCode.INVALID_OPTIONS),
        (Task("x" * ARGUMENT_LIMIT, SCHEMA, {}), ErrorCode.INPUT_TOO_LARGE),
        (
            Task("Do it.", {**SCHEMA, "description": "y" * ARGUMENT_LIMIT}, {}),
            ErrorCode.INPUT_TOO_LARGE,
        ),
        (Task("Do it.", SCHEMA, {"x": "z" * REQUEST_LIMIT}), ErrorCode.INPUT_TOO_LARGE),
    ],
)
def test_a_bad_or_oversized_task_is_refused_before_anything_starts(
    fake_codex, fake_claude, task, expected
):
    for call in (codex_call, claude_call):
        with pytest.raises(Failure) as caught:
            call(task)
        assert code(caught) == expected
    assert fake_codex.calls == [] and fake_claude.calls == []


def test_the_size_limit_counts_the_whole_serialized_request():
    prompt, payload = TASK.prepared("Test", "RULES\n\n")
    assert prompt == "RULES\n\n" + TASK.instructions
    assert payload == encode(TASK.payload)
    # Just within the limit, counted in bytes, with multibyte text.
    room = REQUEST_LIMIT - len(b"RI") - len(json.dumps(SCHEMA, separators=(",", ":")))
    base = len(encode({"x": ""}))
    fits = Task("I", SCHEMA, {"x": "é" * ((room - base) // 2)})
    fits.prepared("Test", "R")
    over = Task("I", SCHEMA, {"x": "é" * ((room - base) // 2 + 1)})
    with pytest.raises(Failure, match="too large"):
        over.prepared("Test", "R")


# Codex


def test_a_codex_task_keeps_isolation_sign_in_and_stdin(fake_codex):
    record = RunDiagnostics()
    answer = codex_call(record=record)
    assert answer == {"answer": "A fake answer.", "keys": ["passages", "question"]}
    version, login, (sent,) = fake_codex.calls[0], fake_codex.calls[1], fake_codex.sent
    assert version == {"version": True} and login["login"]  # Sign-in checked first.
    args = sent["argv"]
    assert args[:2] == ["exec", "--json"]
    assert {
        "--ephemeral",
        "--skip-git-repo-check",
        "--ignore-user-config",
        "--ignore-rules",
    } <= set(args)
    assert args[args.index("--sandbox") + 1] == "read-only"
    assert args[args.index("--model") + 1] == "codex-test"
    assert 'forced_login_method="chatgpt"' in args
    assert args[-1].startswith(codex.TASK_RULES) and args[-1].endswith(
        TASK.instructions
    )
    assert sent["schema"] == SCHEMA
    assert sent["stdin"] == encode(TASK.payload).decode()
    assert sent["work_empty"] and Path(sent["cwd"]).name == "work"
    for env in (sent["env"], login["env"]):
        assert not {"OPENAI_API_KEY", "CODEX_API_KEY"} & set(env)
        assert PAID_KEY not in json.dumps(env) and CODEX_KEY not in json.dumps(env)
    assert record.telemetry["billing"] == "chatgpt_plan"
    assert record.telemetry["usage"]["input_tokens"] == 10


@pytest.mark.parametrize(
    ("mode", "expected", "sent"),
    [
        ("signed-out", ErrorCode.AUTH_MISMATCH, 0),
        ("tool", ErrorCode.TOOL_USE_DETECTED, 1),
        ("quota", ErrorCode.QUOTA_EXHAUSTED, 1),
        ("no-output", ErrorCode.INVALID_RESPONSE, 1),
        ("list", ErrorCode.INVALID_RESPONSE, 1),
    ],
)
def test_a_codex_task_fails_once_and_is_never_retried(fake_codex, mode, expected, sent):
    fake_codex.mode(mode)
    with pytest.raises(Failure) as caught:
        codex_call()
    assert code(caught) == expected and len(fake_codex.sent) == sent


def test_a_codex_task_stops_on_timeout_and_cancel(fake_codex):
    fake_codex.mode("slow")
    with pytest.raises(Failure) as caught:
        codex_call(timeout=1)
    assert code(caught) == ErrorCode.TIMEOUT and len(fake_codex.sent) == 1
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Failure) as caught:
        codex_call(record=RunDiagnostics(cancel=cancel))
    assert code(caught) == ErrorCode.CANCELLED and len(fake_codex.sent) == 1


def test_codex_api_key_mode_stays_explicit(fake_codex, monkeypatch):
    options = codex.Options("codex-test", "api-key", None)
    answer = codex.call(options, TASK, 10, RunDiagnostics())
    assert answer["answer"] == "A fake answer."
    (sent,) = fake_codex.sent
    assert (
        sent["env"]["CODEX_API_KEY"] == CODEX_KEY
        and "OPENAI_API_KEY" not in sent["env"]
    )
    assert sent["env"]["CODEX_HOME"] != str(Path.cwd()) and not any(
        call.get("login") for call in fake_codex.calls
    )
    monkeypatch.delenv("CODEX_API_KEY")
    with pytest.raises(Failure) as caught:
        codex.call(options, TASK, 10, RunDiagnostics())
    assert code(caught) == ErrorCode.CREDENTIALS_MISSING and len(fake_codex.sent) == 1


# Claude Code


def test_a_claude_task_keeps_isolation_sign_in_and_stdin(fake_claude):
    record = RunDiagnostics()
    answer = claude_call(record=record)
    assert answer == {"answer": "A fake answer.", "keys": ["passages", "question"]}
    names = [call["args"][:2] for call in fake_claude.calls]
    assert names == [
        ["--version"],
        ["auth", "status"],
        ["--print", "--no-session-persistence"],
    ]
    (sent,) = fake_claude.sent
    args = sent["args"]
    for flag, value in {
        "--model": OPUS,
        "--effort": "medium",
        "--setting-sources": "",
        "--tools": "",
        "--max-turns": "1",
        "--mcp-config": '{"mcpServers":{}}',
        "--disallowedTools": "mcp__*",
        "--permission-prompts": "none",
        "--output-format": "json",
    }.items():
        assert args[args.index(flag) + 1] == value
    assert {"--restricted", "--safe-mode", "--strict-mcp-config"} <= set(args)
    assert not {"--bare", "--max-budget-usd", "--fallback-model"} & set(args)
    assert json.loads(args[args.index("--json-schema") + 1]) == SCHEMA
    prompt = args[args.index("--system-prompt") + 1]
    assert prompt == claude_plan.TASK_RULES + TASK.instructions
    for call in fake_claude.calls:
        assert not {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"} & set(call["env"])
        assert PAID_KEY not in json.dumps(call["env"])
    assert record.telemetry["total_cost_usd"] is None
    assert record.telemetry["model_usage"][OPUS]["costUSD"] is None


@pytest.mark.parametrize(
    ("state", "expected", "sent"),
    [
        ({"auth": SIGNED_OUT}, ErrorCode.AUTH_MISMATCH, 0),
        ({"version": "2.1.100 (Claude Code)"}, ErrorCode.RUNTIME_OUTDATED, 0),
        (
            {
                "problems": [
                    {"api_error_status": 429, "result": "You've hit your limit"}
                ]
            },
            ErrorCode.QUOTA_EXHAUSTED,
            1,
        ),
        (
            {"problems": [{"api_error_status": 529, "result": "x"}]},
            ErrorCode.PROVIDER_ERROR,
            1,
        ),
        ({"answer": ["not", "an", "object"]}, ErrorCode.INVALID_RESPONSE, 1),
    ],
)
def test_a_claude_task_fails_once_and_is_never_retried(
    fake_claude, state, expected, sent
):
    fake_claude.set(**state)
    with pytest.raises(Failure) as caught:
        claude_call()
    assert code(caught) == expected and len(fake_claude.sent) == sent


def test_a_claude_task_stops_on_timeout_and_cancel(fake_claude):
    fake_claude.set(seconds=30)
    with pytest.raises(Failure) as caught:
        claude_call(timeout=1)
    assert code(caught) == ErrorCode.TIMEOUT and len(fake_claude.sent) == 1
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Failure) as caught:
        claude_call(record=RunDiagnostics(cancel=cancel))
    assert code(caught) == ErrorCode.CANCELLED and len(fake_claude.sent) == 1


# Size limits, in UTF-8 bytes, and note workloads.


def test_the_argument_limit_is_exact_in_utf8_bytes():
    rules = "R"
    fits = "é" * ((ARGUMENT_LIMIT - 1) // 2)  # Two bytes each.
    assert len((rules + fits).encode()) <= ARGUMENT_LIMIT
    Task(fits, SCHEMA, {}).prepared("Test", rules)
    over = fits + "é" * (ARGUMENT_LIMIT - len((rules + fits).encode()) + 1)
    with pytest.raises(Failure, match="too large"):
        Task(over, SCHEMA, {}).prepared("Test", rules)
    # The exact boundary: ARGUMENT_LIMIT bytes pass, one more doesn't.
    Task("x" * (ARGUMENT_LIMIT - 1), SCHEMA, {}).prepared("Test", rules)
    with pytest.raises(Failure, match="too large"):
        Task("x" * ARGUMENT_LIMIT, SCHEMA, {}).prepared("Test", rules)


def test_a_task_limit_can_be_set_and_nothing_is_shortened():
    small = Task("Do it.", SCHEMA, {"x": "y" * 100}, limit=200)
    with pytest.raises(Failure, match="nothing was shortened"):
        small.prepared("Test", "")
    _, payload = Task("Do it.", SCHEMA, {"x": "y" * 100}, limit=1000).prepared("T", "")
    assert json.loads(payload)["x"] == "y" * 100  # Sent whole.


def big_context(size):
    """A note context whose analysis request is close to `size` bytes."""
    text = "word " * (size // 5)
    return {**NOTE_CONTEXT, "segments": [{**NOTE_CONTEXT["segments"][0], "text": text}]}


NOTE_CONTEXT = {
    "source_id": "local:" + "b" * 64,
    "source": {"language": "en", "caption_type": "manual"},
    "segments": [{"id": "s0001", "start_ms": 0, "end_ms": 1000, "text": "Hi."}],
}


def test_a_note_at_the_analysis_limit_is_still_sent_whole(
    fake_codex, fake_claude, monkeypatch
):
    """Analysis bounds a note request in its own terms (512,000 bytes of its request
    document). The bytes actually sent are a few hundred more, so the task limit must not
    refuse a note that analysis accepted."""
    from knowquarry import resources

    monkeypatch.setenv(
        "PATH", f"{fake_codex.folder}:{fake_claude.folder}:/usr/bin:/bin"
    )

    skill = "\n".join(
        (resources.skill_dir() / name).read_text()
        for name in ("SKILL.md", "contract.md")
    )
    profile = json.loads((resources.profiles_dir() / "general.yaml").read_bytes())
    context = big_context(400_000)
    measured = len(encode({**context, "profile": profile, "skill": skill}))
    context = big_context(400_000 + (511_990 - measured))
    analysis_size = len(encode({**context, "profile": profile, "skill": skill}))
    assert 511_000 < analysis_size <= 512_000  # Accepted by analysis.
    for rules, schema in (
        (codex.RULES, codex.RESPONSE_SCHEMA),
        (claude_code.RULES, claude_code.RESPONSE_SCHEMA),
    ):
        prompt = rules + skill + "\n\nLearning profile\n" + json.dumps(profile)
        sent = (
            len(prompt.encode())
            + len(json.dumps(schema, separators=(",", ":")))
            + len(encode(context))
        )
        assert sent > REQUEST_LIMIT  # Would be refused under the task limit.
        assert (
            len(prompt.encode()) < ARGUMENT_LIMIT // 10
        )  # Far below the argument limit.
    note = codex.analyze(CODEX_OPTIONS, profile, skill, context, 10, RunDiagnostics())
    assert note["source_id"] == context["source_id"]
    (sent,) = fake_codex.sent
    assert sent["stdin"] == encode(context).decode()  # Whole, not shortened.
    note = claude_plan.analyze(
        CLAUDE_OPTIONS, profile, skill, context, 10, RunDiagnostics()
    )
    assert note["source_id"] == context["source_id"]
    assert len(fake_claude.sent) == 1


def test_analysis_still_refuses_a_note_request_over_its_limit(tmp_path):
    from argparse import Namespace

    from knowquarry import analysis, archive

    root = tmp_path / "ws"
    root.mkdir()
    sid = archive.store(
        root,
        ("word " * 110_000).encode(),
        {"format": ".txt", "title": "Long", "language": "en", "caption_type": "manual"},
    )["source_id"]
    args = Namespace(
        source_id=sid, provider="codex", candidate=None, profile="general", timeout=20
    )
    with pytest.raises(analysis.InputTooLarge):
        analysis.prepare(root, args, None, None)


def test_a_request_of_exactly_the_limit_is_sent():
    rules, instructions = "R", "Do it."
    task = Task(instructions, SCHEMA, {"x": ""}, limit=10_000)
    prompt, payload = task.prepared("Test", rules)
    schema = json.dumps(SCHEMA, separators=(",", ":")).encode()
    room = 10_000 - len(prompt.encode()) - len(schema) - len(payload)
    exact = Task(
        instructions, SCHEMA, {"x": "ü" * (room // 2) + "x" * (room % 2)}, limit=10_000
    )
    prompt, payload = exact.prepared("Test", rules)
    assert len(prompt.encode()) + len(schema) + len(payload) == 10_000
    over = Task(
        instructions,
        SCHEMA,
        {"x": "ü" * (room // 2) + "x" * (room % 2 + 1)},
        limit=10_000,
    )
    with pytest.raises(Failure, match="too large"):
        over.prepared("Test", rules)
