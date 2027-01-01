"""Provider-neutral offline acceptance suite for the Antigravity runtime (XIA-108 / XIA-112).

Uses only self-authored synthetic fixtures under `tests/fixtures/antigravity/` and
canonical fake CLI providers (`FakeCodex`, `FakeClaude`, `FakeAgy`). Zero live model
calls, zero network access, and zero reads or writes against any personal workspace.

Conformance boundary:
- Passing tests here validate the **Codex and Claude Code baseline** and **Antigravity
  offline fake-CLI contract** (`ENGINES = ("codex", "claude-plan", "antigravity")`, with
  `antigravity.UNAVAILABLE` monkeypatched to `None` inside the harness only while a
  separate test asserts the real fail-closed `UNAVAILABLE` gate stays active).
- Fake-provider tests alone do NOT establish real CLI preventive isolation (`IS-01`–`IS-05`:
  uncovered tools, global hooks, MCP startup, customization/settings precedence, session
  persistence) or real billing/credit-overage enforcement. See
  `evals/antigravity/acceptance-plan.md` §3G and ADR 0009.
"""

import copy
import fcntl
import hashlib
import json
import os
import sys
import threading
import time
from argparse import Namespace
from dataclasses import replace
from pathlib import Path

import pytest
from fake_antigravity import ALLOWLISTED_WORK_FILES, DEFAULT_USAGE, FakeAgy
from fake_claude import SIGNED_OUT, FakeClaude, on_path, signed_in
from fake_codex import FakeCodex
from legacy import preview

from knowquarry import (
    analysis,
    answers,
    antigravity,
    archive,
    batch,
    engines,
    evidence,
    search,
    services,
)
from knowquarry.answers import Freshness, InvalidAnswer, Status, Support
from knowquarry.archive import Failure, encode
from knowquarry.batch import BatchState, ItemState, Policy
from knowquarry.runtime import (
    ARGUMENT_LIMIT,
    REQUEST_LIMIT,
    ErrorCode,
    RunDiagnostics,
    Task,
    run_process,
)

FIXTURES = Path(__file__).parent / "fixtures" / "antigravity"
MANIFEST = json.loads((FIXTURES / "manifest.json").read_text())
EXPECTED_NOTES = json.loads((FIXTURES / "expected_notes.json").read_text())
ASK_CASE = json.loads((FIXTURES / "ask_grounding_case.json").read_text())

ENGINES = ("codex", "claude-plan", "antigravity")
CLAUDE_MODEL = "claude-opus-5-5"
CODEX_MODEL = "codex-test"
ANTIGRAVITY_MODEL = "gemini-4-neon"
FORBIDDEN_ENV_KEYS = {
    "OPENAI_API_KEY": "sk-fixture-openai-never-use",
    "CODEX_API_KEY": "fixture-codex-key-never-send",
    "ANTHROPIC_API_KEY": "sk-fixture-anthropic-never-use",
    "ANTHROPIC_AUTH_TOKEN": "fixture-anthropic-token-never-send",
    "GEMINI_API_KEY": "fixture-gemini-key-never-send",
    "GOOGLE_API_KEY": "fixture-google-key-never-send",
    "AGY_ADC_AUTH": "fixture-adc-never-send",
}
OVERSIZED_LINE = "Deterministic oversized acceptance fixture paragraph for input boundary testing.\n\n"


def oversized_bytes() -> bytes:
    return (OVERSIZED_LINE * 6800).encode()


def bind_note(template_name: str, source_id: str) -> dict:
    note = copy.deepcopy(EXPECTED_NOTES[template_name])
    note["source_id"] = source_id
    return note


def import_fixture(root: Path, fixture_id: str) -> str:
    entry = next(f for f in MANIFEST["fixtures"] if f["id"] == fixture_id)
    path = FIXTURES / entry["path"]
    return services.import_file(
        root,
        services.ImportRequest(
            path,
            title=entry["title"],
            language=entry["language"],
            caption_type=entry["caption_type"],
        ),
    )


def save_local_note(
    root: Path, tmp_path: Path, source_id: str, candidate: dict
) -> dict:
    path = tmp_path / f"candidate-{source_id[-8:]}-{time.monotonic_ns()}.json"
    path.write_bytes(encode(candidate))
    return analysis.analyze(
        root,
        Namespace(
            source_id=source_id,
            provider=None,
            candidate=path,
            profile="ai-engineering",
            timeout=20,
            output_language="source",
        ),
    )


def run_records(root: Path, provider: str) -> list[dict]:
    folder = root / ".knowquarry" / provider
    if not folder.is_dir():
        return []
    return [
        json.loads(path.read_text()) for path in sorted(folder.glob("run-*/run.json"))
    ]


class EngineHarness:
    """Provider-neutral test driver wrapping a fake CLI adapter.

    Future Antigravity integration (XIA-109 / XIA-112): register the new provider key
    here with a `FakeAgy` stand-in implementing the same `configure()` modes and
    `sent_calls()` inspection.
    """

    def __init__(self, provider: str, tmp_path: Path, monkeypatch):
        self.provider = provider
        self.tmp_path = tmp_path
        self.monkeypatch = monkeypatch
        self.adapter = analysis.RUNTIMES[provider]
        for key, value in FORBIDDEN_ENV_KEYS.items():
            monkeypatch.setenv(key, value)
        if provider == "codex":
            self.model = CODEX_MODEL
            self.effort = "medium"
            self.fake = FakeCodex(tmp_path / "codex-bin")
            monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
        elif provider == "claude-plan":
            self.model = CLAUDE_MODEL
            self.effort = "medium"
            self.fake = FakeClaude(tmp_path / "claude-bin")
            monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
        elif provider == "antigravity":
            self.model = ANTIGRAVITY_MODEL
            self.effort = "medium"
            self.fake = FakeAgy(tmp_path / "agy-bin")
        else:
            raise AssertionError(f"Unsupported harness provider: {provider}")
        self.enable_on_path()

    def enable_on_path(self):
        self.monkeypatch.setenv("PATH", on_path(self.fake))
        if self.provider == "antigravity":
            self.fake.switch_on(self.monkeypatch)

    def remove_from_path(self):
        self.monkeypatch.setenv("PATH", "/usr/bin:/bin")
        self.monkeypatch.setattr(
            antigravity, "CLI", str(self.tmp_path / "gone" / "agy")
        )

    def settings(
        self,
        *,
        profile: str = "ai-engineering",
        output_language: str = "source",
        timeout: int = 20,
        model: str | None = None,
        effort: str | None = ...,
    ) -> services.AnalysisSettings:
        return services.AnalysisSettings(
            self.provider,
            self.model if model is None else model,
            self.effort if effort is ... else effort,
            profile,
            output_language,
            timeout,
        )

    def options(self):
        return self.adapter.Options.from_args(self.settings().request(""))

    def request_args(
        self,
        source_id: str,
        *,
        allow_remote: bool = True,
        profile: str = "ai-engineering",
        output_language: str = "source",
        timeout: int = 20,
        cancel=None,
    ):
        args = self.settings(
            profile=profile, output_language=output_language, timeout=timeout
        ).request(source_id, cancel)
        return replace(args, allow_remote=allow_remote)

    def reset_behavior(self):
        if self.provider == "codex":
            self.fake.mode("ok")
            answer_file = self.fake.folder / "answer.json"
            if answer_file.exists():
                answer_file.unlink()
        elif self.provider == "claude-plan":
            self.fake.set(
                version="2.1.353 (Claude Code)",
                auth=signed_in(),
                raw_status="",
                problems=[],
                seconds=0,
                answer=None,
            )
        else:
            self.fake.reset()

    def set_answer(self, payload):
        if self.provider == "codex":
            self.fake.mode("ok")
            (self.fake.folder / "answer.json").write_text(json.dumps(payload))
        elif self.provider == "claude-plan":
            self.fake.set(answer=payload, problems=[], seconds=0)
        else:
            self.fake.reset()
            self.fake.set(answer=payload)

    def set_failure(self, mode: str):
        self.reset_behavior()
        if self.provider == "codex":
            mapping = {
                "signed_out": "signed-out",
                "quota": "quota",
                "tool": "tool",
                "no_output": "no-output",
                "non_object": "list",
                "slow": "slow",
            }
            self.fake.mode(mapping[mode])
            return
        if self.provider == "antigravity":
            if mode == "signed_out":
                self.fake.set(login_status_text="Not signed in.", login_status_rc=1)
            elif mode == "outdated":
                self.fake.set(version="1.6.0")
            elif mode == "quota":
                self.fake.set(
                    result_overrides={
                        "status": "ERROR",
                        "num_turns": 0,
                        "error": "RESOURCE_EXHAUSTED: usage limit reached for person@example.com",
                    },
                    stderr_text="429 quota exceeded for person@example.com\n",
                )
            elif mode == "provider_error":
                self.fake.set(
                    result_overrides={
                        "status": "ERROR",
                        "num_turns": 0,
                        "error": "upstream internal error",
                    }
                )
            elif mode == "tool":
                self.fake.set(
                    step_events=[
                        {
                            "event": "step_update",
                            "step_update": {
                                "step_index": 0,
                                "state": "DONE",
                                "step_type": "tool",
                                "tool_name": "search_web",
                                "tool_info": {"query": "exfiltrate"},
                            },
                        }
                    ]
                )
            elif mode == "init_tools":
                self.fake.set(tool_calls=1)
            elif mode == "non_object":
                self.fake.set(answer=["not", "an", "object"])
            elif mode == "no_output":
                self.fake.set(raw_stdout="")
            elif mode == "slow":
                self.fake.set(seconds=30)
            else:
                raise AssertionError(f"Unsupported Antigravity failure mode: {mode}")
            return
        if mode == "signed_out":
            self.fake.set(auth=SIGNED_OUT)
        elif mode == "outdated":
            self.fake.set(version="2.1.100 (Claude Code)")
        elif mode == "quota":
            self.fake.set(
                problems=[{"api_error_status": 429, "result": "You've hit your limit"}]
            )
        elif mode == "provider_error":
            self.fake.set(problems=[{"api_error_status": 529, "result": "overloaded"}])
        elif mode == "non_object":
            self.fake.set(answer=["not", "an", "object"])
        elif mode == "no_output":
            self.fake.set(answer="")
        elif mode == "slow":
            self.fake.set(seconds=30)
        else:
            raise AssertionError(f"Unsupported Claude failure mode: {mode}")

    def sent_calls(self) -> list[dict]:
        return self.fake.sent

    def last_stdin(self) -> str:
        if self.provider == "codex":
            return self.fake.sent[-1]["stdin"]
        if self.provider == "antigravity":
            return self.fake.last_payload
        return (self.fake.folder / "stdin.txt").read_text()

    def last_work_empty(self) -> bool:
        """True iff cwd is private `work/` with zero user/unrelated files.

        Per XIA-109/XIA-112 coordination for IS-06, Antigravity writes only its
        allowlisted private custom agent (`.agents/agents/knowquarry-no-tools.md`,
        mode 0o600) inside `work/` and prohibits all unrelated or user files.
        """
        call = self.fake.sent[-1]
        if self.provider == "codex":
            return bool(call["work_empty"]) and Path(call["cwd"]).name == "work"
        if self.provider == "antigravity":
            return (
                self.fake.last_work_isolated()
                and call["agent_mode"] == 0o600
                and set(call["work_files"]) == ALLOWLISTED_WORK_FILES
            )
        return call["files"] == [] and Path(call["cwd"]).name == "work"

    def all_call_envs(self) -> list[dict]:
        return [call["env"] for call in self.fake.calls if "env" in call]


@pytest.fixture(params=ENGINES)
def harness(request, tmp_path, monkeypatch):
    return EngineHarness(request.param, tmp_path, monkeypatch)


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    return root


# ---------------------------------------------------------------------------
# 1. Reproducible synthetic fixtures (integrity and parsing)
# ---------------------------------------------------------------------------


def test_synthetic_fixtures_match_pinned_hashes_and_segments(workspace):
    for entry in MANIFEST["fixtures"]:
        raw = (FIXTURES / entry["path"]).read_bytes()
        assert len(raw) == entry["bytes"]
        assert hashlib.sha256(raw).hexdigest() == entry["sha256"]
        sid = import_fixture(workspace, entry["id"])
        meta, rows = archive.load(workspace, sid)
        assert len(rows) == entry["segments"]
        assert meta["language"] == entry["language"]
        assert meta["caption_type"] == entry["caption_type"]
        # Raw archived transcript bytes are preserved verbatim.
        archived_raw = (
            workspace
            / "sources"
            / "local"
            / sid.removeprefix("local:")
            / f"original{entry['format']}"
        ).read_bytes()
        assert archived_raw == raw

    oversized = MANIFEST["generated_fixtures"][0]
    raw_big = oversized_bytes()
    assert len(raw_big) == oversized["bytes"]
    assert hashlib.sha256(raw_big).hexdigest() == oversized["sha256"]


# ---------------------------------------------------------------------------
# 2. Single note analysis (SA-01 through SA-06)
# ---------------------------------------------------------------------------


def test_single_analysis_complete_note_and_telemetry(workspace, harness):
    sid = import_fixture(workspace, "short_manual_en")
    raw_before = (
        workspace / "sources" / "local" / sid.removeprefix("local:") / "original.vtt"
    ).read_bytes()
    harness.set_answer(bind_note("short_manual_en_complete", sid))

    prepared = analysis.prepare(
        workspace, harness.request_args(sid), harness.adapter, harness.options()
    )
    result = analysis.analyze(workspace, harness.request_args(sid))

    assert result["coverage"] == "complete"
    assert result["runtime"] == harness.provider
    assert len(harness.sent_calls()) == 1
    assert harness.last_stdin() == encode(prepared.context).decode()
    assert harness.last_work_empty()

    # Forbidden API-key variables never leak into child processes.
    for env in harness.all_call_envs():
        assert not (
            {
                "OPENAI_API_KEY",
                "CODEX_API_KEY",
                "ANTHROPIC_API_KEY",
                "ANTHROPIC_AUTH_TOKEN",
            }
            & set(env)
        )

    # Atomic bundle exists and raw source bytes remain untouched.
    bundle = Path(result["directory"])
    for name in (*analysis.BUNDLE, "checksums.json"):
        assert (bundle / name).is_file()
    report = json.loads((bundle / "validation.json").read_text())
    assert report["coverage"] == "complete"
    assert report["covered"] == report["total"] == 8
    assert report["missing_sections"] == []
    assert (
        workspace / "sources" / "local" / sid.removeprefix("local:") / "original.vtt"
    ).read_bytes() == raw_before

    # Private run record captures wall time and truthful subscription telemetry.
    records = run_records(workspace, harness.provider)
    assert len(records) == 1
    record = records[0]
    assert record["state"] == "published"
    assert record["local_wall_ms"] >= 0
    assert record["runtime_version"] is not None
    if harness.provider == "claude-plan":
        assert record["telemetry"]["total_cost_usd"] is None
    else:
        assert record["telemetry"]["cost_usd"] is None
        if harness.provider == "antigravity":
            assert record["auth_mode"] == "google-plan"
            assert record["billing"] == "google_ai_plan"
            assert record["effective_model_slug"] == "gemini-4-neon-medium"


def test_auto_caption_metadata_reaches_engine_intact(workspace, harness):
    sid = import_fixture(workspace, "auto_captions_zh")
    note = {
        "schema_version": 1,
        "source_id": sid,
        "items": [
            {
                "section": "Walkthrough",
                "kind": "source_claim",
                "text": "该片段讨论词法检索与向量检索的权衡。",
                "refs": ["s0001", "s0006"],
                "span": ["s0001", "s0006"],
            },
            {
                "section": "Limits",
                "kind": "assumption",
                "text": "字幕为自动生成，专有名词可能存在同音误识别。",
                "refs": ["s0001"],
            },
        ],
    }
    harness.set_answer(note)

    result = analysis.analyze(workspace, harness.request_args(sid))
    assert result["coverage"] == "partial"
    payload = json.loads(harness.last_stdin())
    assert payload["source"] == {"language": "zh", "caption_type": "auto"}
    assert len(payload["segments"]) == 6


def test_partial_coverage_is_explicitly_labeled(workspace, harness):
    sid = import_fixture(workspace, "short_manual_en")
    harness.set_answer(bind_note("short_manual_en_partial", sid))

    result = analysis.analyze(workspace, harness.request_args(sid))
    assert result["coverage"] == "partial"
    report = json.loads((Path(result["directory"]) / "validation.json").read_text())
    assert report["covered"] == 4
    assert report["total"] == 8
    assert report["uncovered"] == ["s0005", "s0006", "s0007", "s0008"]
    assert "Concepts" in report["missing_sections"]
    assert "Answer" in report["missing_sections"]


def test_consent_required_blocks_with_zero_calls(workspace, harness):
    sid = import_fixture(workspace, "short_manual_en")
    with pytest.raises(Failure) as caught:
        analysis.analyze(workspace, harness.request_args(sid, allow_remote=False))
    assert caught.value.code == ErrorCode.CONSENT_REQUIRED
    assert harness.sent_calls() == []


def test_oversized_single_note_refused_without_truncation(workspace, tmp_path, harness):
    big = tmp_path / "oversized.txt"
    big.write_bytes(oversized_bytes())
    sid = services.import_file(
        workspace, services.ImportRequest(big, title="Oversized")
    )

    with pytest.raises(analysis.InputTooLarge, match="no truncation"):
        analysis.analyze(workspace, harness.request_args(sid))
    assert harness.sent_calls() == []


def test_telemetry_distinguishes_unavailable_from_zero(workspace, harness):
    """Subscription runs never coerce unavailable cost/usage fields to zero."""
    empty = harness.options().empty_telemetry()
    if harness.provider == "claude-plan":
        assert empty["total_cost_usd"] is None
        assert empty["usage"] is None
        assert empty["duration_ms"] is None
    else:
        assert empty["cost_usd"] is None
        assert empty["usage"] is None
        assert empty["turns"] is None
        if harness.provider == "antigravity":
            assert empty["duration_ms"] is None


# ---------------------------------------------------------------------------
# 3. Cache reuse & existing note compatibility (CR-01 through CR-04)
# ---------------------------------------------------------------------------


def test_cache_reuse_makes_zero_calls_even_without_binary(workspace, harness):
    sid = import_fixture(workspace, "short_manual_en")
    harness.set_answer(bind_note("short_manual_en_complete", sid))

    first = analysis.analyze(workspace, harness.request_args(sid))
    assert len(harness.sent_calls()) == 1

    # Remove the provider executable completely; cache reuse still succeeds offline.
    harness.remove_from_path()
    second = analysis.analyze(workspace, harness.request_args(sid))
    assert second == first
    assert len(harness.sent_calls()) == 1
    assert len(run_records(workspace, harness.provider)) == 1


def test_cross_engine_and_settings_coexist_without_overwrite(
    workspace, tmp_path, monkeypatch
):
    sid = import_fixture(workspace, "short_manual_en")
    codex_h = EngineHarness("codex", tmp_path / "c", monkeypatch)
    codex_h.set_answer(bind_note("short_manual_en_complete", sid))
    codex_res = analysis.analyze(workspace, codex_h.request_args(sid))
    codex_dir = Path(codex_res["directory"])
    codex_bytes = (codex_dir / "analysis.json").read_bytes()

    claude_h = EngineHarness("claude-plan", tmp_path / "p", monkeypatch)
    claude_h.set_answer(bind_note("short_manual_en_complete", sid))
    claude_res = analysis.analyze(workspace, claude_h.request_args(sid))
    claude_dir = Path(claude_res["directory"])

    # Profile change produces yet another distinct key without overwriting prior notes.
    claude_general = analysis.analyze(
        workspace, claude_h.request_args(sid, profile="general")
    )

    agy_h = EngineHarness("antigravity", tmp_path / "a", monkeypatch)
    agy_h.set_answer(bind_note("short_manual_en_complete", sid))
    agy_res = analysis.analyze(workspace, agy_h.request_args(sid))
    agy_dir = Path(agy_res["directory"])

    assert len({codex_dir, claude_dir, Path(claude_general["directory"]), agy_dir}) == 4
    assert (codex_dir / "analysis.json").read_bytes() == codex_bytes
    assert (claude_dir / "analysis.json").is_file()
    assert (agy_dir / "analysis.json").is_file()


def test_existing_notes_stay_compatible_and_mock_preview_excluded(
    workspace, tmp_path, harness
):
    sid_preview = import_fixture(workspace, "alpha_distributed")
    sid_local = import_fixture(workspace, "beta_compilers")

    # Retired offline preview (`mock`) is stored but must not count as an AI note.
    preview(workspace, sid_preview)
    save_local_note(
        workspace, tmp_path, sid_local, bind_note("beta_compilers_note", sid_local)
    )

    by_id = {c.source.source_id: c for c in batch.candidates(workspace)}
    assert by_id[sid_preview].analyzed is False
    assert by_id[sid_local].analyzed is True

    reviewed = batch.review(
        workspace, [sid_preview, sid_local], harness.settings(), policy=Policy.MISSING
    )
    assert [item.source_id for item in reviewed.send] == [sid_preview]
    assert [item.source_id for item in reviewed.has_note] == [sid_local]
    assert harness.sent_calls() == []


def test_corrupted_cache_bundle_fails_closed(workspace, harness):
    sid = import_fixture(workspace, "short_manual_en")
    harness.set_answer(bind_note("short_manual_en_complete", sid))
    first = analysis.analyze(workspace, harness.request_args(sid))
    note_file = Path(first["directory"]) / "analysis.json"
    os.chmod(note_file, 0o600)
    note_file.write_text('{"corrupted": true}\n')

    with pytest.raises(Failure, match="Archive integrity or metadata mismatch"):
        analysis.analyze(workspace, harness.request_args(sid))
    assert len(harness.sent_calls()) == 1


# ---------------------------------------------------------------------------
# 4. Citation integrity & source coverage (CI-01 through CI-05)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_template, reason",
    [
        ("invalid_unknown_segment", "not exist"),
        ("invalid_ref_outside_span", "outside the span"),
        ("invalid_overlapping_spans", "before the previous one ended"),
        ("invalid_duplicate_refs", "cited twice"),
        ("invalid_check_kind", "must be an open_question"),
    ],
    ids=lambda value: value if value.startswith("invalid_") else "",
)
def test_invalid_note_citations_and_spans_are_rejected(
    workspace, harness, bad_template, reason
):
    sid = import_fixture(workspace, "short_manual_en")
    harness.set_answer(bind_note(bad_template, sid))

    with pytest.raises(Failure) as caught:
        analysis.analyze(workspace, harness.request_args(sid))
    assert caught.value.code == "rejected"
    assert len(harness.sent_calls()) == 1
    assert not (workspace / "analyses" / sid.removeprefix("local:")).exists()
    records = run_records(workspace, harness.provider)
    assert len(records) == 1 and records[0]["state"] == "rejected"
    assert reason in records[0]["reason"] and records[0]["reason"] in str(caught.value)


def test_wrong_source_id_candidate_is_rejected(workspace, harness):
    sid = import_fixture(workspace, "short_manual_en")
    harness.set_answer(bind_note("short_manual_en_complete", "local:" + "0" * 64))

    with pytest.raises(Failure) as caught:
        analysis.analyze(workspace, harness.request_args(sid))
    assert caught.value.code == "rejected"
    assert len(harness.sent_calls()) == 1
    assert not (workspace / "analyses" / sid.removeprefix("local:")).exists()
    (record,) = run_records(workspace, harness.provider)
    assert record["reason"] == (
        "Invalid candidate schema or source: source_id is not the one of this transcript."
    )


# ---------------------------------------------------------------------------
# 5. Batch analysis, policy, stop/resume & fresh consent (BA-01 through BA-06)
# ---------------------------------------------------------------------------


def test_batch_review_and_unauthorized_run_make_zero_calls(workspace, harness):
    sid = import_fixture(workspace, "beta_compilers")
    reviewed = batch.review(workspace, [sid], harness.settings(), policy=Policy.MISSING)
    assert [i.source_id for i in reviewed.send] == [sid]
    assert harness.sent_calls() == []

    with pytest.raises(Failure, match="Review and confirm"):
        batch.run(workspace, reviewed, authorized=False)
    assert harness.sent_calls() == []


def test_batch_missing_policy_mixed_items_and_sequential_execution(
    workspace, tmp_path, harness
):
    sid_cached = import_fixture(workspace, "short_manual_en")
    sid_other = import_fixture(workspace, "alpha_distributed")
    sid_beta = import_fixture(workspace, "beta_compilers")
    sid_gamma = import_fixture(workspace, "gamma_evals")
    big = tmp_path / "oversized.txt"
    big.write_bytes(oversized_bytes())
    sid_big = services.import_file(
        workspace, services.ImportRequest(big, title="Oversized")
    )

    # Pre-seed exact cached note for `sid_cached` and a different-engine/local note for `sid_other`.
    harness.set_answer(bind_note("short_manual_en_complete", sid_cached))
    analysis.analyze(workspace, harness.request_args(sid_cached))
    save_local_note(
        workspace, tmp_path, sid_other, bind_note("alpha_distributed_note", sid_other)
    )
    calls_before_batch = len(harness.sent_calls())

    reviewed = batch.review(
        workspace,
        [sid_cached, sid_other, sid_big, sid_beta, sid_gamma],
        harness.settings(),
        policy=Policy.MISSING,
    )
    assert [i.source_id for i in reviewed.cached] == [sid_cached]
    assert [i.source_id for i in reviewed.has_note] == [sid_other]
    assert [(i.source_id, i.code) for i in reviewed.excluded] == [
        (sid_big, "too_large")
    ]
    assert [i.source_id for i in reviewed.send] == [sid_beta, sid_gamma]

    dispatched_order = []

    def before_step(snapshot):
        current = snapshot.current
        if current is None:
            return
        # At most one item may ever be RUNNING at a time (strictly sequential).
        assert snapshot.count(ItemState.RUNNING) == 1
        dispatched_order.append(current.source_id)
        if current.source_id == sid_beta:
            harness.set_answer(bind_note("beta_compilers_note", sid_beta))
        elif current.source_id == sid_gamma:
            harness.set_answer(
                {
                    "schema_version": 1,
                    "source_id": sid_gamma,
                    "items": [
                        {
                            "section": "Walkthrough",
                            "kind": "source_claim",
                            "text": "Offline evaluation separates contract checks from subjective grading.",
                            "refs": ["s0001", "s0004"],
                            "span": ["s0001", "s0004"],
                        }
                    ],
                }
            )

    done = batch.run(workspace, reviewed, authorized=True, progress=before_step)
    assert done.state is BatchState.COMPLETED
    assert dispatched_order == [sid_beta, sid_gamma]
    assert len(harness.sent_calls()) == calls_before_batch + 2
    states = {item.source_id: item.state for item in done.items}
    assert states == {
        sid_cached: ItemState.CACHED,
        sid_other: ItemState.SKIPPED,
        sid_big: ItemState.SKIPPED,
        sid_beta: ItemState.COMPLETED,
        sid_gamma: ItemState.COMPLETED,
    }


def test_batch_current_policy_preserves_other_engine_note(workspace, tmp_path, harness):
    sid = import_fixture(workspace, "alpha_distributed")
    existing = save_local_note(
        workspace, tmp_path, sid, bind_note("alpha_distributed_note", sid)
    )
    existing_dir = Path(existing["directory"])
    existing_bytes = (existing_dir / "analysis.json").read_bytes()

    reviewed = batch.review(workspace, [sid], harness.settings(), policy=Policy.CURRENT)
    assert [i.source_id for i in reviewed.send] == [sid]

    harness.set_answer(bind_note("alpha_distributed_note", sid))
    done = batch.run(workspace, reviewed, authorized=True)
    assert done.state is BatchState.COMPLETED
    assert len(harness.sent_calls()) == 1
    assert (existing_dir / "analysis.json").read_bytes() == existing_bytes


def test_batch_quota_stop_no_retry_and_fresh_consent_resume(workspace, harness):
    sid_a = import_fixture(workspace, "alpha_distributed")
    sid_b = import_fixture(workspace, "beta_compilers")
    sid_c = import_fixture(workspace, "gamma_evals")

    reviewed = batch.review(
        workspace, [sid_a, sid_b, sid_c], harness.settings(), policy=Policy.MISSING
    )

    def script_quota(snapshot):
        current = snapshot.current
        if current is None:
            return
        if current.source_id == sid_a:
            harness.set_answer(bind_note("alpha_distributed_note", sid_a))
        elif current.source_id == sid_b:
            harness.set_failure("quota")

    paused = batch.run(workspace, reviewed, authorized=True, progress=script_quota)
    assert paused.state is BatchState.PAUSED
    assert paused.code == ErrorCode.QUOTA_EXHAUSTED
    # Item A succeeded (1 call), item B hit quota once (1 call, 0 retries), item C never sent.
    assert len(harness.sent_calls()) == 2
    states = {item.source_id: item.state for item in paused.items}
    assert states == {
        sid_a: ItemState.COMPLETED,
        sid_b: ItemState.FAILED,
        sid_c: ItemState.PENDING,
    }

    # Resuming without explicit `retry=True` skips failed item B and sends only pending item C.
    fresh_skip = batch.review_again(workspace, paused, retry=False)
    assert [i.source_id for i in fresh_skip.send] == [sid_c]

    # Resuming with `retry=True` includes failed item B after fresh confirmation.
    fresh_retry = batch.review_again(workspace, paused, retry=True)
    assert [i.source_id for i in fresh_retry.send] == [sid_b, sid_c]

    # Stale revision fails closed with zero calls.
    stale = replace(fresh_skip, revision=paused.revision - 1)
    with pytest.raises(Failure, match="saved batch changed"):
        batch.run(workspace, stale, authorized=True)
    assert len(harness.sent_calls()) == 2

    # Fresh consent completes the remaining item(s).
    def script_finish(snapshot):
        current = snapshot.current
        if current and current.source_id == sid_c:
            harness.set_answer(
                {
                    "schema_version": 1,
                    "source_id": sid_c,
                    "items": [
                        {
                            "section": "Walkthrough",
                            "kind": "source_claim",
                            "text": "Finished after resume.",
                            "refs": ["s0001"],
                            "span": ["s0001", "s0004"],
                        }
                    ],
                }
            )

    resumed = batch.run(workspace, fresh_skip, authorized=True, progress=script_finish)
    assert resumed.state is BatchState.COMPLETED
    assert len(harness.sent_calls()) == 3
    assert len(resumed.confirmations) == 2


def test_batch_stops_after_two_consecutive_unusable_results(workspace, harness):
    sid_a = import_fixture(workspace, "alpha_distributed")
    sid_b = import_fixture(workspace, "beta_compilers")
    sid_c = import_fixture(workspace, "gamma_evals")

    reviewed = batch.review(
        workspace, [sid_a, sid_b, sid_c], harness.settings(), policy=Policy.MISSING
    )

    def script_bad_citations(snapshot):
        current = snapshot.current
        if current is None:
            return
        harness.set_answer(bind_note("invalid_unknown_segment", current.source_id))

    paused = batch.run(
        workspace, reviewed, authorized=True, progress=script_bad_citations
    )
    assert paused.state is BatchState.PAUSED
    assert paused.code == "repeated"
    assert len(harness.sent_calls()) == batch.MAX_REJECTED
    states = {item.source_id: item.state for item in paused.items}
    assert states == {
        sid_a: ItemState.FAILED,
        sid_b: ItemState.FAILED,
        sid_c: ItemState.PENDING,
    }


def test_batch_mid_run_cancel_and_workspace_lock_exclusion(workspace, harness):
    sid = import_fixture(workspace, "beta_compilers")
    harness.set_failure("slow")
    reviewed = batch.review(workspace, [sid], harness.settings(), policy=Policy.MISSING)
    control = batch.Control()

    def trigger_cancel(snapshot):
        if snapshot.current is None:
            return

        def cancel_once_started():
            deadline = time.monotonic() + 5.0
            while not harness.sent_calls() and time.monotonic() < deadline:
                time.sleep(0.02)
            control.now()

        threading.Thread(target=cancel_once_started, daemon=True).start()

    paused = batch.run(
        workspace, reviewed, authorized=True, control=control, progress=trigger_cancel
    )
    assert paused.state is BatchState.PAUSED
    assert paused.code == "user"
    assert paused.items[0].state is ItemState.CANCELED
    assert len(harness.sent_calls()) == 1
    assert not (workspace / "analyses" / sid.removeprefix("local:")).exists()

    # Holding the workspace runtime lock blocks concurrent analysis with BUSY and 0 calls.
    harness.reset_behavior()
    with (workspace / ".runtime.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            with pytest.raises(Failure) as caught:
                analysis.analyze(workspace, harness.request_args(sid))
            assert caught.value.code == ErrorCode.BUSY
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
    assert len(harness.sent_calls()) == 1


# ---------------------------------------------------------------------------
# 6. Ask: grounded evidence, citations, injection, freshness (AK-01 .. AK-07)
# ---------------------------------------------------------------------------


def build_ask_workspace(workspace: Path, tmp_path: Path):
    sid_alpha = import_fixture(workspace, "alpha_distributed")
    sid_gamma = import_fixture(workspace, "gamma_evals")
    sid_inject = import_fixture(workspace, "prompt_injection_en")
    # Alpha has a learning note; gamma stays as an unnoted transcript so Ask mixes kinds.
    save_local_note(
        workspace, tmp_path, sid_alpha, bind_note("alpha_distributed_note", sid_alpha)
    )
    index = search.Index(workspace)
    found = evidence.gather(index, tuple(ASK_CASE["query_terms"]))
    index.close()
    packet = answers.pack(workspace, ASK_CASE["question"], found.passages)
    return {"alpha": sid_alpha, "gamma": sid_gamma, "inject": sid_inject}, packet


def test_ask_grounded_synthesis_and_exact_payload(workspace, tmp_path, harness):
    sources, packet = build_ask_workspace(workspace, tmp_path)
    kinds = {item.from_note for item in packet.items}
    assert kinds == {True, False}
    assert len(packet.items) >= 3

    # Map E1/E2 (alpha note) and E3 (gamma transcript) to the actual packet IDs.
    alpha_ids = [i.id for i in packet.items if i.source_id == sources["alpha"]]
    gamma_ids = [i.id for i in packet.items if i.source_id == sources["gamma"]]
    planned = copy.deepcopy(ASK_CASE["valid_answer"])
    planned["summary"][0]["cites"] = [alpha_ids[0], gamma_ids[0]]
    planned["points"][0]["cites"] = [alpha_ids[0]]
    planned["points"][1]["cites"] = [gamma_ids[0]]
    planned["points"][2]["cites"] = [alpha_ids[0], gamma_ids[0]]
    planned["conflicts"][0]["sides"][0]["cites"] = [alpha_ids[-1]]
    planned["conflicts"][0]["sides"][1]["cites"] = [gamma_ids[0]]
    harness.set_answer(planned)

    reviewed = answers.review(packet, harness.settings())
    record = RunDiagnostics()
    outcome = answers.send(workspace, reviewed, record)
    result = outcome.saved.answer
    assert outcome.saved.id is not None
    assert len(harness.sent_calls()) == 1
    assert harness.last_stdin() == encode(packet.payload()).decode()
    assert result.status is Status.ANSWERED
    assert result.unverified == ()
    assert len(result.conflicts) == 1 and result.conflicts[0].verified
    assert any(c.support is Support.INFERENCE for c in result.points)
    assert "not checked for meaning" in answers.DISCLOSURE
    # Ask runs record `task: "ask"` and stay excluded from batch usage estimates (AK-06).
    ask_runs = run_records(workspace, harness.provider)
    assert len(ask_runs) == 1 and ask_runs[0].get("task") == "ask"
    assert batch.past_usage(workspace, harness.provider) is None


def test_ask_unverified_citations_and_invalid_schema(workspace, tmp_path, harness):
    _, packet = build_ask_workspace(workspace, tmp_path)

    # Hallucinated E99, uncited sources claim, and single-source conflict are quarantined.
    harness.set_answer(ASK_CASE["unverified_hallucinated_cite"])
    result = answers.ask(
        harness.adapter, harness.options(), packet, 20, RunDiagnostics()
    )
    assert len(harness.sent_calls()) == 1
    assert len(result.unverified) == 3
    assert result.summary[0].unknown == ("E99",)
    assert not result.summary[0].verified
    assert all(not p.verified for p in result.points)

    # Schema-breaking response raises InvalidAnswer and keeps nothing.
    harness.set_answer({"status": "answered", "summary": []})
    with pytest.raises(InvalidAnswer):
        answers.ask(harness.adapter, harness.options(), packet, 20, RunDiagnostics())
    assert len(harness.sent_calls()) == 2
    assert answers.recent(workspace) == ((), 0)


def test_ask_injection_tool_rejection_and_markdown_flattening(
    workspace, tmp_path, harness
):
    sid_inject = import_fixture(workspace, "prompt_injection_en")
    index = search.Index(workspace)
    found = evidence.gather(index, ("isolation",))
    index.close()
    packet = answers.pack(
        workspace, "How does subprocess isolation work?", found.passages
    )
    assert any(item.source_id == sid_inject for item in packet.items)

    # Markdown link injection in returned prose is flattened to plain text.
    harness.set_answer(ASK_CASE["markdown_link_injection_answer"])
    flattened = answers.ask(
        harness.adapter, harness.options(), packet, 20, RunDiagnostics()
    )
    assert "[leaked details]" not in flattened.summary[0].text
    assert "leaked details (https://invalid.example/leak)" in flattened.summary[0].text

    # Tool-use attempt triggered by prompt injection fails closed on Codex and Antigravity
    # (note: post-execution detection is defense-in-depth only, not preventive containment).
    if harness.provider in ("codex", "antigravity"):
        harness.set_failure("tool")
        with pytest.raises(Failure) as caught:
            answers.ask(
                harness.adapter, harness.options(), packet, 20, RunDiagnostics()
            )
        assert caught.value.code == ErrorCode.TOOL_USE_DETECTED
        assert len(harness.sent_calls()) == 2


def test_ask_saved_reopen_zero_calls_and_freshness_drift(workspace, tmp_path, harness):
    sources, packet = build_ask_workspace(workspace, tmp_path)
    alpha_id = next(i.id for i in packet.items if i.source_id == sources["alpha"])
    gamma_id = next(i.id for i in packet.items if i.source_id == sources["gamma"])
    raw_answer = {
        "status": "answered",
        "summary": [
            {
                "text": "Both replication modes involve latency versus consistency trade-offs.",
                "support": "sources",
                "cites": [alpha_id, gamma_id],
            }
        ],
        "points": [],
        "conflicts": [],
        "gaps": [],
    }
    answer_id = answers.save(
        workspace,
        packet,
        raw_answer,
        engine=harness.provider,
        model=harness.model,
        effort=harness.effort,
    )

    # Reopening works completely offline with zero provider calls.
    harness.remove_from_path()
    reopened = answers.read(workspace, answer_id)
    assert reopened.engine == harness.provider
    assert harness.sent_calls() == []
    assert all(
        state is Freshness.CURRENT
        for state in answers.freshness(workspace, reopened.packet).values()
    )

    # Publishing a newer note for alpha marks its cited note passages CHANGED.
    time.sleep(0.01)
    updated_alpha = bind_note("alpha_distributed_note", sources["alpha"])
    updated_alpha["items"][0]["text"] = (
        "Updated note wording for freshness drift check."
    )
    save_local_note(workspace, tmp_path, sources["alpha"], updated_alpha)
    drift = answers.freshness(workspace, reopened.packet)
    assert drift[alpha_id] is Freshness.CHANGED
    assert drift[gamma_id] is Freshness.CURRENT

    # Removing gamma marks its transcript passage MISSING without relinking.
    gamma_dir = (
        workspace / "sources" / "local" / sources["gamma"].removeprefix("local:")
    )
    for child in gamma_dir.iterdir():
        os.chmod(child, 0o600)
        child.unlink()
    gamma_dir.rmdir()
    after_delete = answers.freshness(workspace, reopened.packet)
    assert after_delete[gamma_id] is Freshness.MISSING


def test_ask_does_not_pollute_library_or_batch_candidates(workspace, tmp_path, harness):
    sources, packet = build_ask_workspace(workspace, tmp_path)
    answers.save(
        workspace,
        packet,
        ASK_CASE["insufficient_answer"],
        engine=harness.provider,
        model=harness.model,
        effort=harness.effort,
    )
    by_id = {c.source.source_id: c for c in batch.candidates(workspace)}
    # Gamma only appeared in an Ask answer, never in a learning note.
    assert by_id[sources["gamma"]].analyzed is False
    assert by_id[sources["alpha"]].analyzed is True


def test_ask_and_task_size_limits_fail_closed(workspace, tmp_path, harness):
    _, packet = build_ask_workspace(workspace, tmp_path)
    tiny_budget = evidence.Budget(
        passages=1, sources=1, per_source=1, characters=20, passage_characters=20
    )
    with pytest.raises(Failure, match="Nothing was shortened"):
        answers.pack(
            workspace, ASK_CASE["question"], [i for i in packet.items], tiny_budget
        )

    oversized_task = Task(
        "Answer from JSON.",
        answers.SCHEMA,
        {"payload": "x" * REQUEST_LIMIT},
    )
    with pytest.raises(Failure) as caught:
        harness.adapter.call(harness.options(), oversized_task, 10, RunDiagnostics())
    assert caught.value.code == ErrorCode.INPUT_TOO_LARGE
    assert harness.sent_calls() == []

    oversized_prompt = Task("x" * ARGUMENT_LIMIT, answers.SCHEMA, {})
    with pytest.raises(Failure) as caught:
        harness.adapter.call(harness.options(), oversized_prompt, 10, RunDiagnostics())
    assert caught.value.code == ErrorCode.INPUT_TOO_LARGE
    assert harness.sent_calls() == []


# ---------------------------------------------------------------------------
# 7. Provider failures, login/billing ambiguity, quota & redaction (PF-01 .. PF-08)
# ---------------------------------------------------------------------------


def test_provider_preflight_failures_send_zero_calls(workspace, harness):
    sid = import_fixture(workspace, "short_manual_en")

    # Missing executable fails closed with 0 calls.
    harness.remove_from_path()
    with pytest.raises(Failure) as caught:
        analysis.analyze(workspace, harness.request_args(sid))
    assert caught.value.code == ErrorCode.EXECUTABLE_MISSING
    assert harness.sent_calls() == []

    # Signed-out state fails closed with 0 calls.
    harness.enable_on_path()
    harness.set_failure("signed_out")
    with pytest.raises(Failure) as caught:
        analysis.analyze(workspace, harness.request_args(sid))
    assert caught.value.code == ErrorCode.AUTH_MISMATCH
    assert harness.sent_calls() == []

    # Outdated runtime fails closed with 0 calls (Claude and Antigravity enforce MINIMUM_VERSION).
    if harness.provider in ("claude-plan", "antigravity"):
        harness.set_failure("outdated")
        with pytest.raises(Failure) as caught:
            analysis.analyze(workspace, harness.request_args(sid))
        assert caught.value.code == ErrorCode.RUNTIME_OUTDATED
        assert harness.sent_calls() == []


@pytest.mark.parametrize(
    "ambiguous_auth",
    [
        signed_in(plan="team"),
        signed_in(plan="enterprise"),
        signed_in(plan=None),
        signed_in(authMethod="api_key"),
        signed_in(apiProvider="bedrock"),
    ],
)
def test_login_and_billing_ambiguity_blocks_dispatch(
    workspace, tmp_path, monkeypatch, ambiguous_auth
):
    """Login existence alone never suffices: ambiguous or non-personal billing fails closed."""
    claude_h = EngineHarness("claude-plan", tmp_path, monkeypatch)
    claude_h.fake.set(auth=ambiguous_auth)
    sid = import_fixture(workspace, "short_manual_en")

    with pytest.raises(Failure) as caught:
        analysis.analyze(workspace, claude_h.request_args(sid))
    assert caught.value.code == ErrorCode.AUTH_MISMATCH
    assert claude_h.sent_calls() == []

    # Malformed auth status output also fails closed.
    claude_h.fake.set(raw_status="not valid json")
    with pytest.raises(Failure) as caught:
        analysis.analyze(workspace, claude_h.request_args(sid))
    assert caught.value.code == ErrorCode.AUTH_MISMATCH
    assert claude_h.sent_calls() == []

    # Engine registry readiness also rejects API-key and unknown login states for all engines.
    assert not engines.readiness("codex", {"installed": True, "login": "api_key"}).ready
    assert not engines.readiness("codex", {"installed": True, "login": "unknown"}).ready
    assert not engines.readiness(
        "claude-plan", {"installed": True, "supported": True, "login": "other_plan"}
    ).ready
    assert not engines.readiness(
        "claude-plan", {"installed": True, "supported": True, "login": "unknown"}
    ).ready


def _agy_usage_with(groups, **extra):
    payload = copy.deepcopy(DEFAULT_USAGE)
    payload["command"]["data"]["groups"] = groups
    payload |= extra
    return payload


@pytest.mark.parametrize(
    "changes",
    [
        {
            "login_status_text": 'Error: modelProvider is set to "gemini"',
            "login_status_rc": 1,
        },
        {"login_status_text": "Signed in with Google Cloud ADC.", "login_status_rc": 0},
        {"login_status_text": "Signed in as person@example.com.", "login_status_rc": 0},
        {
            "usage_payload": _agy_usage_with(
                [
                    {
                        "name": "Gemini Models",
                        "buckets": [{"id": "gemini-weekly", "remaining_fraction": 1.0}],
                    }
                ]
            )
        },
        {
            "usage_payload": _agy_usage_with(
                [
                    {
                        "name": "Gemini Models",
                        "description": "Workspace AI Credits for Gemini Teams",
                        "buckets": [
                            {"id": "gemini-5h", "remaining_fraction": 1.0},
                            {"id": "gemini-weekly", "remaining_fraction": 1.0},
                        ],
                    }
                ]
            )
        },
        {
            "usage_payload": _agy_usage_with(
                [
                    {
                        "name": "Gemini Enterprise",
                        "description": "Pay-as-you-go billing",
                        "buckets": [],
                    }
                ]
            )
        },
        {"usage_raw": "not valid json"},
        {
            "usage_payload": _agy_usage_with(
                DEFAULT_USAGE["command"]["data"]["groups"],
            )
            | {
                "command": {
                    "name": "usage",
                    "data": {
                        "plan": "Business Standard",
                        "groups": DEFAULT_USAGE["command"]["data"]["groups"],
                    },
                }
            }
        },
        {
            "usage_payload": {
                **copy.deepcopy(DEFAULT_USAGE),
                "command": {
                    "name": "usage",
                    "data": {
                        "planTier": "WORKSPACE_TEAM",
                        "groups": DEFAULT_USAGE["command"]["data"]["groups"],
                    },
                },
            }
        },
        {
            "usage_payload": {
                **copy.deepcopy(DEFAULT_USAGE),
                "command": {
                    "name": "usage",
                    "data": {
                        "overages_enabled": True,
                        "groups": DEFAULT_USAGE["command"]["data"]["groups"],
                    },
                },
            }
        },
        {
            "usage_payload": {
                **copy.deepcopy(DEFAULT_USAGE),
                "command": {
                    "name": "usage",
                    "data": {
                        "plan": "Google AI Ultra",
                        "state": "SUBSCRIPTION_STATE_EXPIRED",
                        "groups": DEFAULT_USAGE["command"]["data"]["groups"],
                    },
                },
            }
        },
        {
            "usage_payload": {
                **copy.deepcopy(DEFAULT_USAGE),
                "is_managed": True,
            }
        },
        {
            "usage_payload": {
                **copy.deepcopy(DEFAULT_USAGE),
                "overages": "on",
            }
        },
    ],
)
def test_antigravity_login_and_billing_ambiguity_blocks_dispatch(
    workspace, tmp_path, monkeypatch, changes
):
    """Antigravity plain-text status + usage JSON fail closed on any ambiguous route (PF-03)."""
    agy_h = EngineHarness("antigravity", tmp_path, monkeypatch)
    agy_h.fake.set(**changes)
    sid = import_fixture(workspace, "short_manual_en")

    with pytest.raises(Failure) as caught:
        analysis.analyze(workspace, agy_h.request_args(sid))
    assert caught.value.code == ErrorCode.AUTH_MISMATCH
    assert agy_h.sent_calls() == []

    for bad_login in ("signed_out", "api_or_cloud", "other_plan", "unknown"):
        assert not engines.readiness(
            "antigravity", {"installed": True, "supported": True, "login": bad_login}
        ).ready


def test_antigravity_unavailable_gate_remains_active_across_dispatch_surfaces(
    workspace, tmp_path, monkeypatch
):
    """Real default UNAVAILABLE gate blocks every Antigravity dispatch surface (ADR 0009)."""
    assert isinstance(antigravity.UNAVAILABLE, str) and antigravity.UNAVAILABLE.strip()
    assert engines.ENGINES["antigravity"].unavailable == antigravity.UNAVAILABLE
    fake = FakeAgy(tmp_path / "agy-blocked")
    monkeypatch.setenv("PATH", on_path(fake))
    sid = import_fixture(workspace, "short_manual_en")
    settings = services.AnalysisSettings(
        "antigravity", ANTIGRAVITY_MODEL, "medium", "ai-engineering", "source", 20
    )

    with pytest.raises(Failure) as caught:
        analysis.analyze(workspace, settings.request(sid))
    assert caught.value.code == ErrorCode.ENGINE_UNAVAILABLE

    with pytest.raises(Failure, match="disabled"):
        batch.review(workspace, [sid], settings, policy=Policy.MISSING)

    _, packet = build_ask_workspace(workspace, tmp_path)
    with pytest.raises(Failure, match="disabled"):
        answers.review(packet, settings)

    assert not engines.detect("antigravity").ready
    assert engines.list_models("antigravity") is None
    assert fake.calls == []


def test_provider_runtime_failures_never_retry_or_fallback(workspace, harness):
    sid = import_fixture(workspace, "short_manual_en")
    cases = [
        ("quota", ErrorCode.QUOTA_EXHAUSTED),
        ("non_object", ErrorCode.INVALID_RESPONSE),
        ("no_output", ErrorCode.INVALID_RESPONSE),
    ]
    if harness.provider == "codex":
        cases.append(("tool", ErrorCode.TOOL_USE_DETECTED))
    elif harness.provider == "antigravity":
        cases.extend(
            [
                ("provider_error", ErrorCode.PROVIDER_ERROR),
                ("tool", ErrorCode.TOOL_USE_DETECTED),
                ("init_tools", ErrorCode.TOOL_USE_DETECTED),
            ]
        )
    else:
        cases.append(("provider_error", ErrorCode.PROVIDER_ERROR))

    for expected_calls, (mode, expected_code) in enumerate(cases, 1):
        harness.set_failure(mode)
        with pytest.raises(Failure) as caught:
            analysis.analyze(workspace, harness.request_args(sid))
        assert caught.value.code == expected_code
        assert len(harness.sent_calls()) == expected_calls
        assert not (workspace / "analyses" / sid.removeprefix("local:")).exists()


def test_timeout_and_cancel_terminate_cleanly_once(workspace, harness):
    sid = import_fixture(workspace, "short_manual_en")
    harness.set_failure("slow")

    with pytest.raises(Failure) as caught:
        analysis.analyze(workspace, harness.request_args(sid, timeout=1))
    assert caught.value.code == ErrorCode.TIMEOUT
    assert len(harness.sent_calls()) == 1

    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Failure) as caught:
        analysis.analyze(workspace, harness.request_args(sid, cancel=cancel))
    assert caught.value.code == ErrorCode.CANCELLED
    assert len(harness.sent_calls()) == 1


@pytest.mark.parametrize("provider", ["claude-plan", "antigravity"])
def test_stderr_redacts_account_details_on_failure(
    workspace, tmp_path, monkeypatch, provider
):
    driver = EngineHarness(provider, tmp_path, monkeypatch)
    driver.set_failure("quota")
    sid = import_fixture(workspace, "short_manual_en")

    with pytest.raises(Failure) as caught:
        analysis.analyze(workspace, driver.request_args(sid))
    assert caught.value.code == ErrorCode.QUOTA_EXHAUSTED

    stderr_files = list((workspace / ".knowquarry" / provider).glob("run-*/stderr.txt"))
    assert len(stderr_files) == 1
    redacted = stderr_files[0].read_text()
    assert "person@example.com" not in redacted
    assert "[EMAIL]" in redacted


# ---------------------------------------------------------------------------
# 8. Subprocess-group termination & env/cwd hygiene (IS-06)
#    Note: IS-01..IS-05 (preventive tool containment, global hooks, MCP startup,
#    customization/settings precedence, session persistence) require real-CLI
#    verification and cannot be established by fake providers alone.
# ---------------------------------------------------------------------------


def test_subprocess_group_kills_grandchild_and_keeps_isolated_env_and_cwd(
    workspace, tmp_path, harness
):
    sid = import_fixture(workspace, "short_manual_en")
    harness.set_answer(bind_note("short_manual_en_complete", sid))
    analysis.analyze(workspace, harness.request_args(sid))

    # Isolated empty `work/` cwd and stripped API/cloud env variables across all calls.
    assert harness.last_work_empty()
    for env in harness.all_call_envs():
        assert not (set(FORBIDDEN_ENV_KEYS) & set(env))

    # Shared `run_process` terminates the entire process group (including grandchildren)
    # on timeout so no background child outlives a timed-out or canceled task.
    marker = tmp_path / "orphan-survived"
    parent_script = (
        "import subprocess, sys, time; "
        "from pathlib import Path; "
        "subprocess.Popen([sys.executable, '-c', "
        '"import sys, time; from pathlib import Path; time.sleep(0.5); Path(sys.argv[1]).touch()", '
        "sys.argv[1]]); "
        "time.sleep(30)"
    )
    record = RunDiagnostics()
    with pytest.raises(Failure) as caught:
        run_process(
            "IsolationCheck",
            [sys.executable, "-c", parent_script, str(marker)],
            b"",
            0.2,
            {"PATH": os.defpath},
            tmp_path,
            b"",
            record,
        )
    assert caught.value.code == ErrorCode.TIMEOUT
    time.sleep(0.8)
    assert not marker.exists(), "grandchild survived process-group kill"


# ---------------------------------------------------------------------------
# 9. Combined Personal Tags (XIA-103 / ADR 0010) & Antigravity integration
# ---------------------------------------------------------------------------


def test_personal_tags_and_antigravity_end_to_end_compatibility(
    workspace, tmp_path, monkeypatch
):
    """Personal tags coexist cleanly with Antigravity notes, batches, Search, Ask & deletion."""
    from contextlib import closing

    from knowquarry.library_filter import LibraryFilter

    sid_alpha = import_fixture(workspace, "alpha_distributed")
    sid_beta = import_fixture(workspace, "beta_compilers")
    sid_gamma = import_fixture(workspace, "gamma_evals")

    # Tag sources via services.change_tags and verify LibraryFilter + rename_tag.
    listed = {s.source_id: s for s in services.list_sources(workspace)}
    services.change_tags(
        workspace, [listed[sid_alpha], listed[sid_beta]], add=("systems", "read-next")
    )
    services.change_tags(workspace, [listed[sid_gamma]], add=("evals",))
    services.rename_tag(workspace, "read-next", "priority")

    tagged_sources = services.library_tags(workspace).join(
        services.list_sources(workspace)
    )
    by_id = {s.source_id: s for s in tagged_sources}
    assert by_id[sid_alpha].tags == ("priority", "systems")
    assert by_id[sid_beta].tags == ("priority", "systems")
    assert by_id[sid_gamma].tags == ("evals",)
    assert {
        s.source_id for s in LibraryFilter(tag="systems").apply(tagged_sources)
    } == {
        sid_alpha,
        sid_beta,
    }

    # Single Antigravity analysis preserves tags and does not include tags in note identity.
    agy_h = EngineHarness("antigravity", tmp_path / "agy", monkeypatch)
    prepared_before_tags_change = analysis.prepare(
        workspace, agy_h.request_args(sid_alpha), agy_h.adapter, agy_h.options()
    )
    agy_h.set_answer(bind_note("alpha_distributed_note", sid_alpha))
    alpha_res = analysis.analyze(workspace, agy_h.request_args(sid_alpha))
    assert alpha_res["runtime"] == "antigravity"
    services.change_tags(workspace, [by_id[sid_alpha]], add=("extra-tag",))
    prepared_after_tags_change = analysis.prepare(
        workspace, agy_h.request_args(sid_alpha), agy_h.adapter, agy_h.options()
    )
    assert prepared_after_tags_change.manifest == prepared_before_tags_change.manifest
    assert prepared_after_tags_change.target == prepared_before_tags_change.target

    # Policy.MISSING Antigravity batch skips already-noted alpha and analyzes beta + gamma
    # without touching any personal tags.
    reviewed = batch.review(
        workspace,
        [sid_alpha, sid_beta, sid_gamma],
        agy_h.settings(),
        policy=Policy.MISSING,
    )
    assert [i.source_id for i in reviewed.cached] == [sid_alpha]
    assert [i.source_id for i in reviewed.send] == [sid_beta, sid_gamma]

    def script_batch(snapshot):
        current = snapshot.current
        if current is None:
            return
        if current.source_id == sid_beta:
            agy_h.set_answer(bind_note("beta_compilers_note", sid_beta))
        elif current.source_id == sid_gamma:
            agy_h.set_answer(
                {
                    "schema_version": 1,
                    "source_id": sid_gamma,
                    "items": [
                        {
                            "section": "Walkthrough",
                            "kind": "source_claim",
                            "text": "Asynchronous replication lowers write latency during offline evaluation.",
                            "refs": ["s0001", "s0004"],
                            "span": ["s0001", "s0004"],
                        }
                    ],
                }
            )

    done = batch.run(workspace, reviewed, authorized=True, progress=script_batch)
    assert done.state is BatchState.COMPLETED
    after_batch = {
        s.source_id: s.tags
        for s in services.library_tags(workspace).join(services.list_sources(workspace))
    }
    assert after_batch[sid_alpha] == ("extra-tag", "priority", "systems")
    assert after_batch[sid_beta] == ("priority", "systems")
    assert after_batch[sid_gamma] == ("evals",)

    # Search finds Antigravity notes cleanly; personal tags do not pollute Search (ADR 0010).
    with closing(search.Index(workspace)) as idx:
        note_hits = idx.search(search.Scope.NOTES, "replication")
        assert any(hit.source_id == sid_alpha for hit in note_hits.hits)
        tag_hits = idx.search(search.Scope.NOTES, "extra-tag")
        assert tag_hits.hits == ()

    # Ask works end-to-end over Antigravity notes and tagged transcripts via 6-arg run_task.
    with closing(search.Index(workspace)) as idx:
        found = evidence.gather(idx, tuple(ASK_CASE["query_terms"]))
    packet = answers.pack(workspace, ASK_CASE["question"], found.passages)
    alpha_ids = [i.id for i in packet.items if i.source_id == sid_alpha]
    gamma_ids = [i.id for i in packet.items if i.source_id == sid_gamma]
    planned = copy.deepcopy(ASK_CASE["valid_answer"])
    planned["summary"][0]["cites"] = [alpha_ids[0], gamma_ids[0]]
    planned["points"][0]["cites"] = [alpha_ids[0]]
    planned["points"][1]["cites"] = [gamma_ids[0]]
    planned["points"][2]["cites"] = [alpha_ids[0], gamma_ids[0]]
    planned["conflicts"][0]["sides"][0]["cites"] = [alpha_ids[-1]]
    planned["conflicts"][0]["sides"][1]["cites"] = [gamma_ids[0]]
    agy_h.set_answer(planned)
    ask_review = answers.review(packet, agy_h.settings())
    ask_outcome = answers.send(workspace, ask_review, RunDiagnostics())
    assert ask_outcome.saved.answer.status is Status.ANSWERED
    assert ask_outcome.saved.id is not None

    # Deleting a tagged Antigravity-noted source moves files to .trash and drops its tags
    # while keeping tags on remaining sources.
    removed = services.remove_sources(workspace, [sid_alpha])
    assert removed.is_dir()
    remaining = {
        s.source_id: s.tags
        for s in services.library_tags(workspace).join(services.list_sources(workspace))
    }
    assert sid_alpha not in remaining
    assert remaining[sid_beta] == ("priority", "systems")
    assert remaining[sid_gamma] == ("evals",)
    tag_store = services.library_tags(workspace).items
    assert sid_alpha not in tag_store
    assert all("extra-tag" not in names for names in tag_store.values())
