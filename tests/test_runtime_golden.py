"""Note analysis behaves exactly as before XIA-100 made it a caller of the task call.

`tests/data/runtime_golden.json` was recorded with the code on main before the refactor
(see `runtime_golden.py`). Every situation in it is replayed against the current code:
command lines, environments, stdin, schemas, results, errors, diagnostics, the number of
calls (no retries), and the note cache keys.
"""

import json
from pathlib import Path

import pytest
from runtime_golden import CLAUDE_RUNS, CODEX_RUNS, record

GOLDEN = json.loads(
    (Path(__file__).parent / "data" / "runtime_golden.json").read_text()
)


@pytest.fixture(scope="module")
def current():
    return record()


@pytest.mark.parametrize("name", sorted(CODEX_RUNS))
def test_codex_note_requests_are_unchanged(current, name):
    assert current["codex"][name] == GOLDEN["codex"][name]


@pytest.mark.parametrize("name", sorted(CLAUDE_RUNS))
def test_claude_note_requests_are_unchanged(current, name):
    assert current["claude-plan"][name] == GOLDEN["claude-plan"][name]


def test_note_cache_keys_are_unchanged(current):
    assert current["cache_keys"] == GOLDEN["cache_keys"]
    assert len(GOLDEN["cache_keys"]) == 4


def test_the_golden_record_covers_every_failure_path():
    codes = {
        run.get("error")
        for engine in ("codex", "claude-plan")
        for run in GOLDEN[engine].values()
    }
    assert codes >= {
        None,
        "auth_mismatch",
        "tool_use_detected",
        "quota_exhausted",
        "invalid_response",
        "timeout",
        "cancelled",
        "credentials_missing",
        "executable_missing",
        "runtime_outdated",
        "provider_error",
    }


@pytest.mark.parametrize(
    ("provider", "model", "effort"),
    [("codex", "codex-test", None), ("claude-plan", "claude-opus-5-5", "medium")],
)
def test_a_stored_note_is_reused_without_any_engine(
    tmp_path, monkeypatch, provider, model, effort
):
    """A note stored under the pre-refactor key is opened again with no engine on PATH."""
    from argparse import Namespace

    from fake_claude import FakeClaude, on_path
    from fake_codex import FakeCodex

    from knowquarry import analysis, archive

    root = tmp_path / "workspace"
    root.mkdir()
    source_id = archive.store(
        root,
        b"A fixed transcript for cache keys.",
        {"format": ".txt", "title": "Keys", "language": "en", "caption_type": "manual"},
    )["source_id"]
    fake = (FakeCodex if provider == "codex" else FakeClaude)(tmp_path / "bin")
    monkeypatch.setenv("PATH", on_path(fake))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    for name in (
        "OPENAI_API_KEY",
        "CODEX_API_KEY",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)
    args = Namespace(
        source_id=source_id,
        provider=provider,
        candidate=None,
        profile="general",
        timeout=20,
        allow_remote=True,
        model=model,
        auth=None,
        allow_paid_api=False,
        max_budget_usd=None,
        reasoning_effort=effort,
        use_provider_default=False,
        output_language="source",
    )
    first = analysis.analyze(root, args)
    key = Path(first["directory"]).name
    assert key == GOLDEN["cache_keys"][f"{provider} {model} {effort}"]

    def model_calls():
        return [c for c in fake.calls if "stdin" in c or "--print" in c.get("args", [])]

    sent = model_calls()
    assert len(sent) == 1
    monkeypatch.setenv("PATH", "/usr/bin:/bin")  # No engine at all now.
    again = analysis.analyze(root, args)
    assert again == first
    assert model_calls() == sent
