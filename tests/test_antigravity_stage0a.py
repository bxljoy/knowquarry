"""Offline fake-CLI tests for standalone Stage 0A non-inference diagnostics (XIA-118).

Zero live inference, zero network access, zero personal workspace or credential access,
and `antigravity.UNAVAILABLE` remains active throughout every test.
"""

from __future__ import annotations

import atexit
import functools
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from time import monotonic

import pytest

from knowquarry import antigravity

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOL_PATH = REPO_ROOT / "evals" / "antigravity" / "stage0a_diagnostics.py"


def _load_stage0a_module():
    spec = importlib.util.spec_from_file_location("stage0a_diagnostics", TOOL_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["stage0a_diagnostics"] = module
    spec.loader.exec_module(module)
    return module


S0A = _load_stage0a_module()


NATIVE_TRAMPOLINE_C = r"""
#include <libgen.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char **argv) {
    char resolved[PATH_MAX];
    if (!realpath(argv[0], resolved)) return 91;
    char *dir = dirname(resolved);
    char script[PATH_MAX];
    if (snprintf(script, sizeof(script), "%s/agy_impl.py", dir) >= (int)sizeof(script)) return 92;
    char **nargv = calloc((size_t)(argc + 3), sizeof(char *));
    if (!nargv) return 93;
    nargv[0] = PYTHON_BIN;
    nargv[1] = "-I";
    nargv[2] = script;
    for (int i = 1; i < argc; i++) nargv[i + 2] = argv[i];
    execv(PYTHON_BIN, nargv);
    return 94;
}
"""


@functools.lru_cache(maxsize=1)
def _native_trampoline_binary() -> Path:
    """Compile one tiny native Mach-O/ELF binary so tests exercise real native-binary E2 checks."""
    cc = shutil.which("cc")
    assert cc is not None, "C compiler (`cc`) is required to build native fake CLI stub"
    build_dir = Path(tempfile.mkdtemp(prefix="kq-stage0a-stub-"))
    atexit.register(shutil.rmtree, build_dir, True)
    src = build_dir / "trampoline.c"
    out = build_dir / "agy_native"
    src.write_text(NATIVE_TRAMPOLINE_C, encoding="utf-8")
    proc = subprocess.run(
        [cc, "-O0", f'-DPYTHON_BIN="{sys.executable}"', str(src), "-o", str(out)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"cc failed: {proc.stderr}"
    out.chmod(0o755)
    return out


FAKE_STAGE0A_AGY = """import json, os, stat, subprocess, sys, time
from pathlib import Path

here = Path(__FOLDER__)
state = json.loads((here / "state.json").read_text(encoding="utf-8"))
args = sys.argv[1:]


def log(entry):
    with (here / "calls.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry) + "\\n")


count = state["call_count"] + 1
state["call_count"] = count
(here / "state.json").write_text(json.dumps(state), encoding="utf-8")
log({"seq": count, "args": args, "env_keys": sorted(os.environ.keys())})

if state["mutate_binary_on_call"] == count:
    me = Path(state["binary_path"])
    with me.open("ab") as bin_stream:
        bin_stream.write(b"\\n# self-updated\\n")

if state["mutate_file_on_call"] == count and state["mutate_file_path"]:
    tf = Path(state["mutate_file_path"])
    with tf.open("ab") as target_stream:
        target_stream.write(b"\\n# target-updated\\n")

if state["mutate_version_on_call"] == count:
    state["version"] = "1.6.3"
    (here / "state.json").write_text(json.dumps(state), encoding="utf-8")

if state["create_brain_on_call"] == count:
    b = Path.home() / ".gemini" / "antigravity-cli" / "brain" / "conv-unexpected-001"
    b.mkdir(parents=True, exist_ok=True)

if state["spawn_detached_on_call"] == count:
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(15)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    if state["detached_pid_file"]:
        Path(state["detached_pid_file"]).write_text(str(proc.pid), encoding="utf-8")
    time.sleep(0.15)

if state["spawn_bg_sleep_on_call"] == count:
    proc = subprocess.Popen(
        ["/bin/sleep", "20"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if state["bg_pid_file"]:
        Path(state["bg_pid_file"]).write_text(str(proc.pid), encoding="utf-8")
    time.sleep(0.1)

if state["spawn_detached_sleep_on_call"] == count:
    proc = subprocess.Popen(
        ["/bin/sleep", "20"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    if state["detached_pid_file"]:
        Path(state["detached_pid_file"]).write_text(str(proc.pid), encoding="utf-8")
    time.sleep(0.15)

if state["check_stdin_closed"]:
    fd0 = os.fstat(0)
    dn = os.stat(os.devnull)
    is_devnull = stat.S_ISCHR(fd0.st_mode) and fd0.st_rdev == dn.st_rdev
    data = sys.stdin.read()
    log({"seq": count, "stdin_is_devnull": is_devnull, "stdin_eof": data == ""})

if state["stderr_text"]:
    sys.stderr.write(state["stderr_text"] + "\\n")

if state["sleep_on_call"] == count:
    if state["spawn_timeout_child"]:
        child = subprocess.Popen(
            ["/bin/sleep", "20"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if state["bg_pid_file"]:
            Path(state["bg_pid_file"]).write_text(str(child.pid), encoding="utf-8")
    time.sleep(state["sleep_seconds"])

if args == ["--version"]:
    print(state["version"])
    sys.exit(state["version_rc"])

if args == ["--no-server", "login", "--status"]:
    print(state["login_text"])
    sys.exit(state["login_rc"])

if "usage" in args and "--json" in args:
    if state["usage_raw"] is not None:
        sys.stdout.write(state["usage_raw"])
    else:
        print(json.dumps(state["usage_payload"]))
    sys.exit(state["usage_rc"])

if "models" in args:
    print(state["models_text"])
    sys.exit(state["models_rc"])

sys.exit(9)
"""


DEFAULT_STAGE0A_USAGE = {
    "status": "SUCCESS",
    "num_turns": 0,
    "usage": {
        "input_tokens": 0,
        "output_tokens": 0,
        "thinking_tokens": 0,
        "cache_read_tokens": 0,
        "total_tokens": 0,
    },
    "command": {
        "name": "usage",
        "data": {
            "groups": [
                {
                    "name": "Gemini Models",
                    "buckets": [
                        {"id": "gemini-5h", "remaining_fraction": 0.92},
                        {"id": "gemini-weekly", "remaining_fraction": 0.98},
                    ],
                },
                {
                    "name": "Claude and GPT models",
                    "buckets": [
                        {"id": "3p-5h", "remaining_fraction": 1.0},
                        {"id": "3p-weekly", "remaining_fraction": 1.0},
                    ],
                },
            ]
        },
    },
}

DEFAULT_MODELS = (
    "gemini-4-neon-medium\tGemini 4 Neon (Medium)\n"
    "gemini-4-neon-high\tGemini 4 Neon (High)\n"
    "gemini-pro-orchestrator-medium\tGemini Pro Orchestrator (Medium)\n"
    "claude-opus-5-5-medium\tClaude Opus 5.5 (Medium)\n"
)


class FakeStage0AAgy:
    def __init__(self, folder: Path):
        self.folder = folder
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = self.folder / "agy"
        self.impl_path = self.folder / "agy_impl.py"
        shutil.copy2(_native_trampoline_binary(), self.path)
        self.path.chmod(0o755)
        self.impl_path.write_text(
            FAKE_STAGE0A_AGY.replace("__FOLDER__", repr(str(self.folder))),
            encoding="utf-8",
        )
        self.state = {
            "call_count": 0,
            "binary_path": str(self.path),
            "version": "1.6.2",
            "version_rc": 0,
            "login_text": "Signed in as maintainer.private@example.com (Google OAuth).",
            "login_rc": 0,
            "usage_payload": DEFAULT_STAGE0A_USAGE,
            "usage_raw": None,
            "usage_rc": 0,
            "models_text": DEFAULT_MODELS,
            "models_rc": 0,
            "mutate_binary_on_call": 0,
            "mutate_file_on_call": 0,
            "mutate_file_path": "",
            "mutate_version_on_call": 0,
            "create_brain_on_call": 0,
            "spawn_detached_on_call": 0,
            "spawn_bg_sleep_on_call": 0,
            "spawn_detached_sleep_on_call": 0,
            "detached_pid_file": "",
            "bg_pid_file": "",
            "check_stdin_closed": False,
            "stderr_text": "",
            "sleep_on_call": 0,
            "sleep_seconds": 3,
            "spawn_timeout_child": False,
        }
        self._save()

    def _save(self) -> None:
        (self.folder / "state.json").write_text(
            json.dumps(self.state), encoding="utf-8"
        )

    def set(self, **changes) -> None:
        self.state |= changes
        self._save()

    @property
    def calls(self) -> list[dict]:
        log = self.folder / "calls.jsonl"
        if not log.exists():
            return []
        return [
            json.loads(ln)
            for ln in log.read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]


def _no_process_survivors(_run_tag: str) -> list[dict]:
    return []


def _assert_collected(report: dict, context: str = "") -> None:
    prefix = f"[{context}] " if context else ""
    assert report["outcome"] == "COLLECTED", (
        f"{prefix}expected COLLECTED, got {report['outcome']!r}; "
        f"stop_reasons={report.get('stop_reasons')!r}; "
        f"surviving_processes={report.get('surviving_processes')!r}"
    )


def _build_valid_manifest(
    fake: FakeStage0AAgy, *, approval_id: str = "stage0a-approved-001"
) -> S0A.Stage0AManifest:
    _, s_bytes, s_sha = S0A.settings_payload_bytes()
    snap = S0A.inspect_binary(str(fake.path))
    return S0A.Stage0AManifest(
        approval_id=approval_id,
        approver="maintainer",
        approved_date="2026-12-22",
        expected_git_sha=S0A.current_git_sha(),
        expected_tool_sha256=S0A.sha256_file(TOOL_PATH),
        expected_adapter_sha256=S0A.sha256_file(Path(antigravity.__file__)),
        expected_agy_version="1.6.2",
        expected_agy_path=str(fake.path),
        expected_agy_sha256=snap.sha256,
        expected_agy_target_sha256=snap.script_target_sha256,
        expected_settings_bytes=s_bytes,
        expected_settings_sha256=s_sha,
        model_calls_allowed=0,
        process_starts_allowed=5,
    )


@pytest.fixture
def controlled_process_snapshot(monkeypatch):
    """Isolate non-process-detection tests from unrelated host UID ppid=1 processes (XIA-134)."""
    monkeypatch.setattr(S0A, "_snapshot_uid_processes", dict)


@pytest.fixture
def stage0a_real_process_env(tmp_path: Path, monkeypatch):
    """Stage 0A test environment with REAL host process checks enabled (no snapshot mock)."""
    vm_home = tmp_path / "vm-home"
    vm_home.mkdir()
    monkeypatch.setenv("HOME", str(vm_home))
    fake = FakeStage0AAgy(tmp_path / "bin")
    monkeypatch.setenv("PATH", os.pathsep.join([str(fake.folder), "/usr/bin", "/bin"]))
    ledger = tmp_path / "approval-ledger.json"
    report_dir = tmp_path / "report"
    manifest = _build_valid_manifest(fake)
    return vm_home, fake, manifest, ledger, report_dir


@pytest.fixture
def stage0a_env(stage0a_real_process_env, controlled_process_snapshot):
    return stage0a_real_process_env


def test_stage0a_has_no_turn_execution_code_path_and_refuses_forbidden_commands(
    tmp_path: Path,
):
    source = TOOL_PATH.read_text(encoding="utf-8")
    # Static check: zero prompt/turn invocation code paths exist in Stage 0A.
    assert "control_request" not in source
    assert "stage0_harness" not in source
    assert "run_process" not in source
    assert "stdin=subprocess.PIPE" not in source

    exe = "/usr/local/bin/agy"
    settings = tmp_path / "settings.json"
    assert S0A.validate_allowed_command([exe, "--version"], exe, settings) == "version"
    assert (
        S0A.validate_allowed_command(
            [exe, "--no-server", "login", "--status"], exe, settings
        )
        == "login_status"
    )
    assert (
        S0A.validate_allowed_command(
            [exe, "--no-server", "--settings", str(settings), "usage", "--json"],
            exe,
            settings,
        )
        == "usage"
    )
    assert (
        S0A.validate_allowed_command(
            [exe, "--no-server", "--settings", str(settings), "models"], exe, settings
        )
        == "models"
    )

    for forbidden in (
        [exe],
        [exe, "-p", "hello"],
        [exe, "-p", "/usage"],
        [exe, "-p", "/credits"],
        [
            exe,
            "--no-server",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
        ],
        [exe, "--no-server", "conversations", "list"],
        [exe, "login", "--status"],  # missing --no-server
        [exe, "--no-server", "--settings", str(settings), "login", "--status"],
    ):
        with pytest.raises(S0A.ForbiddenCommandError):
            S0A.validate_allowed_command(forbidden, exe, settings)


def test_stage0a_real_cli_main_end_to_end_collected_and_single_use_approval(
    stage0a_env, tmp_path: Path, monkeypatch
):
    """End-to-end test through real `main()` with REAL `default_process_inspector`."""
    _, fake, manifest, _, report_dir = stage0a_env
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest.to_dict()), encoding="utf-8")
    monkeypatch.setattr(S0A, "git_worktree_dirty", lambda: (False, 0))

    # No CLI flag exists to bypass the deterministic single-use ledger path.
    with pytest.raises(SystemExit) as exc_info:
        S0A.main(
            [
                "run",
                "--manifest",
                str(manifest_path),
                "--approval-ledger",
                str(tmp_path / "bypass.json"),
                "--report-dir",
                str(report_dir),
                "--i-confirm-disposable-vm",
            ]
        )
    assert exc_info.value.code != 0
    assert fake.calls == []

    # Unapproved DRAFT manifest with all fields filled in is refused (0 commands, report written).
    draft_filled = manifest.to_dict()
    draft_filled["status"] = "DRAFT_NOT_APPROVED_TO_RUN"
    draft_path = tmp_path / "draft-manifest.json"
    draft_path.write_text(json.dumps(draft_filled), encoding="utf-8")
    rc_draft = S0A.main(
        [
            "run",
            "--manifest",
            str(draft_path),
            "--report-dir",
            str(tmp_path / "report-draft"),
            "--i-confirm-disposable-vm",
        ]
    )
    assert rc_draft == 2
    assert fake.calls == []
    assert (tmp_path / "report-draft" / "stage0a-report.json").is_file()
    assert (tmp_path / "report-draft" / "stage0a-report.md").is_file()

    # Refuses without --i-confirm-disposable-vm (0 commands run).
    rc_unconfirmed = S0A.main(
        [
            "run",
            "--manifest",
            str(manifest_path),
            "--report-dir",
            str(report_dir),
        ]
    )
    assert rc_unconfirmed == 2
    assert fake.calls == []

    # Real CLI run -> COLLECTED (never PASS!), exit 0, exactly 5 process starts, UNAVAILABLE intact.
    rc = S0A.main(
        [
            "run",
            "--manifest",
            str(manifest_path),
            "--report-dir",
            str(report_dir),
            "--i-confirm-disposable-vm",
        ]
    )
    report_json_text = (report_dir / "stage0a-report.json").read_text(encoding="utf-8")
    report_md_text = (report_dir / "stage0a-report.md").read_text(encoding="utf-8")
    report = json.loads(report_json_text)

    _assert_collected(report, "main_end_to_end")
    assert rc == 0
    assert antigravity.UNAVAILABLE is not None
    assert len(fake.calls) == 5

    assert "PASS" not in report["outcome"]
    assert report["does_not_prove_isolation"] is True
    assert report["does_not_authorize_stage0b"] is True
    assert report["provenance"]["model_calls_allowed"] == 0
    assert report["provenance"]["process_starts_used"] == 5
    assert report["login_status"] == "google_oauth"
    assert report["models"]["first_party_gemini"] == {
        "gemini-4-neon": ["medium", "high"]
    }
    assert report["models"]["other_models_count"] == 2
    # Pure evidence collection: never establishes active status or proclaims an architectural limitation.
    summary = report["usage"]["evidence_review_summary"]
    assert summary["active_status_established"] is False
    assert summary["candidate_count"] == 0
    assert summary["review_status"] == "no_plan_like_fields_observed"
    assert "architectural limitation" not in report_json_text.lower()
    assert "architectural limitation" not in report_md_text.lower()
    assert "Active plan field found" not in report_md_text
    assert report["adapter_usage_classification_info_only"] == "google_ai_plan"
    # Zero PII in JSON or Markdown report.
    assert "maintainer.private@example.com" not in report_json_text
    assert "maintainer.private@example.com" not in report_md_text
    assert "0.92" not in report_json_text
    assert "claude-opus" not in report_json_text
    assert "process_inspection_boundary" in report

    # Reusing the same approval_id is refused with INCOMPLETE and 0 new commands started!
    rc_reuse = S0A.main(
        [
            "run",
            "--manifest",
            str(manifest_path),
            "--report-dir",
            str(tmp_path / "report-reuse"),
            "--i-confirm-disposable-vm",
        ]
    )
    assert rc_reuse == 2
    assert len(fake.calls) == 5  # Still 5 — zero commands started!
    reuse_report = json.loads(
        (tmp_path / "report-reuse" / "stage0a-report.json").read_text(encoding="utf-8")
    )
    assert reuse_report["outcome"] == "INCOMPLETE"


def test_stage0a_real_process_inspector_catches_detached_survivor(
    stage0a_real_process_env, controlled_process_snapshot, tmp_path: Path
):
    """Real `default_process_inspector` (no mock!) alone catches a detached `start_new_session=True` child."""
    _, fake, manifest, ledger, report_dir = stage0a_real_process_env
    pid_file = tmp_path / "detached.pid"
    fake.set(spawn_detached_on_call=2, detached_pid_file=str(pid_file))

    runner = S0A.Stage0ARunner(
        manifest=manifest,
        approval_ledger=ledger,
        report_dir=report_dir,
        allow_test_home=True,
        verify_git_clean=False,
    )
    try:
        report = runner.run()
        detached_pid = int(pid_file.read_text(encoding="utf-8").strip())
        assert report["outcome"] == "INCOMPLETE"
        assert any(
            s["pid"] == detached_pid and s["reason"] == "detached_marker_match"
            for s in report["surviving_processes"]
        ), report["surviving_processes"]
        assert any("Surviving process" in r for r in report["stop_reasons"])
        assert len(fake.calls) == 2  # Stopped immediately after login --status!
    finally:
        if pid_file.is_file():
            pid = int(pid_file.read_text(encoding="utf-8").strip())
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def test_stage0a_section6_redaction_of_emails_ids_and_offers_vs_active_plan(
    stage0a_env, tmp_path: Path
):
    _, fake, manifest, ledger, report_dir = stage0a_env
    fake.set(
        usage_payload={
            "status": "SUCCESS",
            "num_turns": 0,
            "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
            "command": {
                "name": "usage",
                "data": {
                    "alice.secret@corp.example": "550e8400-e29b-41d4-a716-446655440000",
                    "acct_987654": "corp.example",
                    "JohnDoe": "Private Person Value",
                    "AcmeCorp": {"alice_smith": "Secret Org Value"},
                    "upgrade": {"product": "Google AI Ultra"},
                    "next_tier": "Google AI Pro",
                    "groups": [
                        {
                            "name": "Gemini Models",
                            "plan": "Google AI Pro",
                            "buckets": [
                                {"id": "gemini-5h", "remaining_fraction": 0.42},
                                {
                                    "id": "secret-internal-pool",
                                    "remaining_fraction": 0.5,
                                },
                            ],
                        },
                        {
                            "name": "Internal Partner Group",
                            "buckets": [{"id": "custom-bucket"}],
                        },
                    ],
                },
            },
        }
    )

    runner = S0A.Stage0ARunner(
        manifest=manifest,
        approval_ledger=ledger,
        report_dir=report_dir,
        allow_test_home=True,
        verify_git_clean=False,
        process_inspector=_no_process_survivors,
    )
    report = runner.run()
    _assert_collected(report, "section6_offers_and_groups")

    raw_json = (report_dir / "stage0a-report.json").read_text(encoding="utf-8")
    raw_md = (report_dir / "stage0a-report.md").read_text(encoding="utf-8")
    for forbidden in (
        "alice.secret@corp.example",
        "550e8400-e29b-41d4-a716-446655440000",
        "acct_987654",
        "corp.example",
        "JohnDoe",
        "Private Person Value",
        "AcmeCorp",
        "alice_smith",
        "Secret Org Value",
        "0.42",
        "secret-internal-pool",
        "Internal Partner Group",
    ):
        assert forbidden not in raw_json, forbidden
        assert forbidden not in raw_md, forbidden

    paths = {entry["path"] for entry in report["usage"]["field_paths_and_types"]}
    assert any("[name-1]" in p for p in paths)
    assert any("[name-2]" in p for p in paths)

    # Offers and quota-group candidates retain structural context and never establish active status.
    candidates = report["usage"]["candidate_plan_fields"]
    offer_fields = [cf for cf in candidates if cf["context"] == "offer"]
    group_fields = [cf for cf in candidates if cf["context"] == "quota_group"]
    assert offer_fields and all(
        cf["active_status"] == "not_established" for cf in offer_fields
    )
    assert group_fields and all(
        cf["active_status"] == "not_established" for cf in group_fields
    )
    summary = report["usage"]["evidence_review_summary"]
    assert summary["active_status_established"] is False
    assert summary["account_info_candidate_count"] == 0
    assert summary["offer_or_quota_candidate_count"] >= 2
    assert report["adapter_usage_classification_info_only"] != "google_ai_plan"

    # Candidate scalar plan field in account_info is reported for review WITHOUT declaring it active.
    fake2 = FakeStage0AAgy(tmp_path / "bin2")
    fake2.set(
        usage_payload={
            "status": "SUCCESS",
            "num_turns": 0,
            "usage": {"input_tokens": 0, "total_tokens": 0},
            "command": {
                "name": "usage",
                "data": {
                    "plan_tier": "Google AI Ultra",
                    "groups": [
                        {
                            "name": "Gemini Models",
                            "buckets": [{"id": "gemini-5h"}, {"id": "gemini-weekly"}],
                        }
                    ],
                },
            },
        }
    )
    os.environ["PATH"] = os.pathsep.join([str(fake2.folder), "/usr/bin", "/bin"])
    m2 = _build_valid_manifest(fake2, approval_id="stage0a-candidate-plan")
    r2 = S0A.Stage0ARunner(
        manifest=m2,
        approval_ledger=tmp_path / "ledger2.json",
        report_dir=tmp_path / "report2",
        allow_test_home=True,
        verify_git_clean=False,
        process_inspector=_no_process_survivors,
    ).run()
    _assert_collected(r2, "section6_candidate_plan")
    s2 = r2["usage"]["evidence_review_summary"]
    assert s2["active_status_established"] is False
    assert s2["review_status"] == "candidates_observed_requires_review"
    assert s2["distinct_public_values_in_account_info"] == ["Google AI Ultra"]
    md2 = (tmp_path / "report2" / "stage0a-report.md").read_text(encoding="utf-8")
    assert "Active plan field found" not in md2
    assert "command.data.plan_tier" in md2
    assert "not_established" in md2


@pytest.mark.parametrize(
    ("scenario", "overrides", "expected_max_calls"),
    [
        (
            "nonzero_turns_in_usage",
            {"usage_payload": {**DEFAULT_STAGE0A_USAGE, "num_turns": 1}},
            3,
        ),
        (
            "nonzero_tokens_in_usage",
            {
                "usage_payload": {
                    **DEFAULT_STAGE0A_USAGE,
                    "usage": {"input_tokens": 5, "total_tokens": 5},
                }
            },
            3,
        ),
        (
            "missing_num_turns_in_usage",
            {
                "usage_payload": {
                    k: v for k, v in DEFAULT_STAGE0A_USAGE.items() if k != "num_turns"
                }
            },
            3,
        ),
        (
            "missing_usage_counts",
            {
                "usage_payload": {
                    k: v for k, v in DEFAULT_STAGE0A_USAGE.items() if k != "usage"
                }
            },
            3,
        ),
        (
            "duplicate_json_key_in_usage",
            {
                "usage_raw": '{"status":"SUCCESS","status":"SUCCESS","num_turns":0,"usage":{"total_tokens":0}}\n'
            },
            3,
        ),
        ("signed_out_login", {"login_rc": 1, "login_text": "Not signed in."}, 2),
        (
            "api_key_login",
            {"login_rc": 1, "login_text": "Error: GEMINI_API_KEY configured."},
            2,
        ),
        ("version_mismatch", {"version": "1.6.1"}, 1),
        ("version_changed_at_end", {"mutate_version_on_call": 5}, 5),
        ("binary_mutated_mid_run", {"mutate_binary_on_call": 2}, 2),
        ("new_brain_folder_created", {"create_brain_on_call": 3}, 3),
        ("models_empty_output", {"models_text": ""}, 4),
    ],
)
def test_stage0a_stop_conditions_return_incomplete_and_always_write_report(
    stage0a_env, tmp_path: Path, scenario, overrides, expected_max_calls
):
    _, fake, manifest, _, report_dir = stage0a_env
    fake.set(**overrides)

    r = S0A.Stage0ARunner(
        manifest=manifest,
        approval_ledger=tmp_path / f"ledger-{scenario}.json",
        report_dir=report_dir / scenario,
        allow_test_home=True,
        verify_git_clean=False,
        process_inspector=_no_process_survivors,
    ).run()
    assert r["outcome"] == "INCOMPLETE", scenario
    assert len(fake.calls) == expected_max_calls, scenario
    assert (report_dir / scenario / "stage0a-report.json").is_file()
    assert (report_dir / scenario / "stage0a-report.md").is_file()


@pytest.mark.parametrize("failing_scan", [1, 6])
def test_stage0a_is_incomplete_if_the_processes_cannot_be_listed(
    stage0a_env, failing_scan
):
    """After the first command, or only in the final check. The report is written."""
    _, fake, manifest, ledger, report_dir = stage0a_env
    scans = []

    def inspect(_run_tag):
        scans.append(1)
        if len(scans) >= failing_scan:
            raise RuntimeError("no list")
        return []

    report = S0A.Stage0ARunner(
        manifest=manifest,
        approval_ledger=ledger,
        report_dir=report_dir,
        allow_test_home=True,
        verify_git_clean=False,
        process_inspector=inspect,
    ).run()
    assert report["outcome"] == "INCOMPLETE"
    assert any("could not be checked" in one for one in report["stop_reasons"])
    assert len(fake.calls) == min(failing_scan, 5)
    assert (report_dir / "stage0a-report.json").is_file()


@pytest.mark.parametrize("counts", [[0], [5, 0]])
def test_stage0a_never_takes_a_failed_scan_for_an_empty_one(monkeypatch, counts):
    class Library:
        def __init__(self, _path):
            self.counts = list(counts)

        def proc_listallpids(self, *_):
            return self.counts.pop(0)

    monkeypatch.setattr(S0A, "_scan_processes_macos_ps", lambda *_: None)
    monkeypatch.setattr(S0A.ctypes, "CDLL", Library)
    for system in ("darwin", "freebsd14"):
        monkeypatch.setattr(S0A.sys, "platform", system)
        with pytest.raises(RuntimeError, match="could not be listed"):
            S0A.default_process_inspector("tag")


def test_stage0a_manifest_pending_dirty_cancel_timeout_vm_home_and_gate_interlocks(
    stage0a_env, tmp_path: Path, monkeypatch
):
    _, fake, manifest, _, report_dir = stage0a_env

    # Draft/unapproved status and PENDING fields in draft manifest are rejected.
    draft = S0A.build_draft_manifest_template()
    with pytest.raises(S0A.Stage0AInterlockError, match="APPROVED"):
        S0A.Stage0AManifest.from_dict(draft)
    draft["status"] = "APPROVED"
    with pytest.raises(S0A.Stage0AInterlockError, match="PENDING"):
        S0A.Stage0AManifest.from_dict(draft)

    # Dirty git tree -> INCOMPLETE with 0 commands run, report written.
    monkeypatch.setattr(S0A, "git_worktree_dirty", lambda: (True, 2))
    r_dirty = S0A.Stage0ARunner(
        manifest=manifest,
        approval_ledger=tmp_path / "l-dirty.json",
        report_dir=report_dir / "dirty",
        allow_test_home=True,
        verify_git_clean=True,
        process_inspector=_no_process_survivors,
    ).run()
    assert r_dirty["outcome"] == "INCOMPLETE"
    assert len(fake.calls) == 0
    assert (report_dir / "dirty" / "stage0a-report.json").is_file()

    # Forbidden VM HOME markers (including hooks.json / mcp_config.json / .ssh) are rejected.
    for marker in (
        Path(".ssh"),
        Path(".gemini") / "config" / "hooks.json",
        Path(".gemini") / "config" / "mcp_config.json",
        Path("KnowledgeBase") / "KnowQuarry",
    ):
        bad = tmp_path / f"bad-{marker.name}"
        t = bad / marker
        if marker.suffix:
            t.parent.mkdir(parents=True, exist_ok=True)
            t.write_text("{}", encoding="utf-8")
        else:
            t.mkdir(parents=True, exist_ok=True)
        with pytest.raises(S0A.Stage0AInterlockError):
            S0A.assert_disposable_vm_home(bad)

    # Cleared UNAVAILABLE gate -> INCOMPLETE with 0 commands run.
    with monkeypatch.context() as mp:
        mp.setattr(antigravity, "UNAVAILABLE", None)
        r_gate = S0A.Stage0ARunner(
            manifest=manifest,
            approval_ledger=tmp_path / "l-gate.json",
            report_dir=report_dir / "gate",
            allow_test_home=True,
            verify_git_clean=False,
            process_inspector=_no_process_survivors,
        ).run()
    assert r_gate["outcome"] == "INCOMPLETE"
    assert len(fake.calls) == 0

    # Cancel event -> INCOMPLETE with report written.
    ev = threading.Event()
    ev.set()
    r_cancel = S0A.Stage0ARunner(
        manifest=manifest,
        approval_ledger=tmp_path / "l-cancel.json",
        report_dir=report_dir / "cancel",
        allow_test_home=True,
        verify_git_clean=False,
        cancel=ev,
        process_inspector=_no_process_survivors,
    ).run()
    assert r_cancel["outcome"] == "INCOMPLETE"
    assert (report_dir / "cancel" / "stage0a-report.json").is_file()

    # Timeout -> INCOMPLETE with 0 retries and report written.
    fake.set(sleep_on_call=2, sleep_seconds=4)
    r_to = S0A.Stage0ARunner(
        manifest=manifest,
        approval_ledger=tmp_path / "l-to.json",
        report_dir=report_dir / "timeout",
        allow_test_home=True,
        verify_git_clean=False,
        timeout_seconds=0.5,
        process_inspector=_no_process_survivors,
    ).run()
    assert r_to["outcome"] == "INCOMPLETE"
    assert len(fake.calls) == 2
    assert (report_dir / "timeout" / "stage0a-report.json").is_file()


@pytest.mark.parametrize(
    ("field_name", "bad_value"),
    [
        ("expected_git_sha", "0" * 40),
        ("expected_tool_sha256", "0" * 64),
        ("expected_adapter_sha256", "0" * 64),
        ("expected_agy_path", "/nonexistent/agy"),
        ("expected_agy_sha256", "0" * 64),
        ("expected_agy_target_sha256", "0" * 64),
        ("expected_settings_bytes", 999),
        ("expected_settings_sha256", "0" * 64),
        ("model_calls_allowed", 1),
        ("process_starts_allowed", 6),
    ],
)
def test_stage0a_every_manifest_fingerprint_mismatch_blocks_with_zero_calls(
    stage0a_env, tmp_path: Path, field_name, bad_value
):
    _, fake, manifest, _, report_dir = stage0a_env
    mutated = manifest.to_dict()
    mutated[field_name] = bad_value
    bad_manifest = S0A.Stage0AManifest.from_dict(mutated)
    r = S0A.Stage0ARunner(
        manifest=bad_manifest,
        approval_ledger=tmp_path / f"ledger-{field_name}.json",
        report_dir=report_dir / field_name,
        allow_test_home=True,
        verify_git_clean=False,
        process_inspector=_no_process_survivors,
    ).run()
    assert r["outcome"] == "INCOMPLETE", field_name
    assert len(fake.calls) == 0, field_name
    assert (report_dir / field_name / "stage0a-report.json").is_file()


def test_stage0a_script_launcher_requires_exact_target_sha256(
    tmp_path: Path, monkeypatch, controlled_process_snapshot
):
    vm_home = tmp_path / "vm-home"
    vm_home.mkdir()
    monkeypatch.setenv("HOME", str(vm_home))
    fake = FakeStage0AAgy(tmp_path / "real-bin")
    wrapper_dir = tmp_path / "wrapper-bin"
    wrapper_dir.mkdir()
    wrapper = wrapper_dir / "agy"
    wrapper.write_text(f'#!/bin/sh\nexec "{fake.path}" "$@"\n', encoding="utf-8")
    wrapper.chmod(0o755)
    monkeypatch.setenv("PATH", os.pathsep.join([str(wrapper_dir), "/usr/bin", "/bin"]))

    snap = S0A.inspect_binary(str(wrapper))
    assert snap.is_script_launcher is True
    assert snap.script_target_sha256 == S0A.sha256_file(fake.path)

    _, s_bytes, s_sha = S0A.settings_payload_bytes()
    base = {
        "status": "APPROVED",
        "approval_id": "wrapper-missing-target",
        "approver": "maintainer",
        "approved_date": "2026-12-22",
        "expected_git_sha": S0A.current_git_sha(),
        "expected_tool_sha256": S0A.sha256_file(Path(S0A.__file__)),
        "expected_adapter_sha256": S0A.sha256_file(Path(antigravity.__file__)),
        "expected_agy_version": "1.6.2",
        "expected_agy_path": str(wrapper),
        "expected_agy_sha256": snap.sha256,
        "expected_agy_target_sha256": None,
        "expected_settings_bytes": s_bytes,
        "expected_settings_sha256": s_sha,
        "model_calls_allowed": 0,
        "process_starts_allowed": 5,
    }
    # Missing target hash on a wrapper launcher -> INCOMPLETE with 0 calls.
    r_missing = S0A.Stage0ARunner(
        manifest=S0A.Stage0AManifest.from_dict(base),
        report_dir=tmp_path / "r-missing",
        allow_test_home=True,
        verify_git_clean=False,
        process_inspector=_no_process_survivors,
    ).run()
    assert r_missing["outcome"] == "INCOMPLETE"
    assert len(fake.calls) == 0

    # Matching target hash -> COLLECTED.
    ok_dict = dict(
        base,
        approval_id="wrapper-ok-target",
        expected_agy_target_sha256=snap.script_target_sha256,
    )
    r_ok = S0A.Stage0ARunner(
        manifest=S0A.Stage0AManifest.from_dict(ok_dict),
        report_dir=tmp_path / "r-ok",
        allow_test_home=True,
        verify_git_clean=False,
        process_inspector=_no_process_survivors,
    ).run()
    _assert_collected(r_ok, "script_launcher_matching_target")
    assert len(fake.calls) == 5


def test_stage0a_process_survivors_excludes_ancestors_and_libproc_uses_full_pid_count():
    # Ancestor / launcher holding our marker in its argv must NEVER be flagged as a survivor.
    marker = "knowquarry-stage0a-deadbeef-"
    children_map = {1: [10], 10: [20], 20: [30], 30: []}
    comms = {10: "zsh", 20: "python3", 30: "stage0a", 99: "detached-child"}
    blobs = {
        10: f"zsh -c stage0a --tmp {marker}",
        20: f"python3 {marker}",
        30: f"stage0a {marker}",
        99: f"sleep 60 TMPDIR=/tmp/{marker}x",
    }
    survivors = S0A._collect_survivors(30, children_map, comms, blobs, (marker,))
    assert [s["pid"] for s in survivors] == [99]

    # A busy Mac: `ps` takes too long, and the other full scan is used.
    def slow(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(S0A.sys, "platform", "darwin")
        mp.setattr(S0A.subprocess, "run", slow)
        mp.setattr(S0A, "_scan_processes_macos_libproc", lambda *_a: [{"pid": 7}])
        assert S0A.default_process_inspector("tag") == [{"pid": 7}]

    # On macOS, verify `_scan_processes_macos_libproc` does not divide PID count by 4.
    if sys.platform == "darwin":
        source = Path(S0A.__file__).read_text(encoding="utf-8")
        assert "filled_bytes // ctypes.sizeof" not in source
        assert "min(count_returned, buf_len)" in source


@pytest.mark.parametrize(
    ("case_name", "data_payload", "expected_context", "expected_indicator_fragment"),
    [
        ("marketing_offer", {"marketing": {"plan": "Google AI Ultra"}}, "offer", None),
        ("cta_offer", {"cta": {"plan": "Google AI Pro"}}, "offer", None),
        (
            "special_offer",
            {"special_offer": {"plan": "Google AI Ultra"}},
            "offer",
            None,
        ),
        (
            "upgrade_options",
            {"upgradeOptions": {"plan": "Google AI Ultra"}},
            "offer",
            None,
        ),
        (
            "available_plans",
            {"available_plans": [{"plan": "Google AI Pro"}]},
            "offer",
            None,
        ),
        (
            "quota_groups_list",
            {"quota_groups": [{"plan": "Google AI Pro"}]},
            "quota_group",
            None,
        ),
        (
            "groups_object",
            {"groups": {"gemini": {"plan": "Google AI Pro"}}},
            "quota_group",
            None,
        ),
        (
            "unlisted_unknown_path",
            {"custom_wrapper_xyz": {"plan": "Google AI Pro"}},
            "unknown_path",
            None,
        ),
        (
            "enum_expired_state",
            {
                "subscription": {
                    "plan": "Google AI Ultra",
                    "state": "SUBSCRIPTION_STATE_EXPIRED",
                }
            },
            "account_info",
            ".state",
        ),
        (
            "enum_canceled_status",
            {
                "subscription": {
                    "plan": "Google AI Pro",
                    "status": "STATUS_CANCELED",
                }
            },
            "account_info",
            ".status",
        ),
        (
            "is_active_false",
            {"subscription": {"plan": "Google AI Pro", "is_active": False}},
            "account_info",
            ".is_active",
        ),
        (
            "isActive_false",
            {"subscription": {"plan": "Google AI Pro", "isActive": False}},
            "account_info",
            ".isActive",
        ),
        (
            "active_string_false",
            {"subscription": {"plan": "Google AI Pro", "active": "false"}},
            "account_info",
            ".active",
        ),
        (
            "nested_status_object_and_past_expires_at",
            {
                "subscription": {
                    "plan": "Google AI Ultra",
                    "status": {"state": "EXPIRED"},
                    "expires_at": "2020-01-01T00:00:00Z",
                }
            },
            "account_info",
            ".expires_at",
        ),
    ],
)
def test_m1_evidence_collection_never_declares_active_and_surfaces_status_indicators(
    case_name, data_payload, expected_context, expected_indicator_fragment
):
    envelope = {
        "status": "SUCCESS",
        "num_turns": 0,
        "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
        "command": {"name": "usage", "data": data_payload},
    }
    redacted = S0A.redact_usage_envelope(envelope)
    summary = redacted["evidence_review_summary"]
    assert summary["active_status_established"] is False, case_name
    assert summary["review_status"] == "candidates_observed_requires_review", case_name
    candidates = redacted["candidate_plan_fields"]
    assert candidates, case_name
    assert all(cf["active_status"] == "not_established" for cf in candidates), case_name
    assert any(cf["context"] == expected_context for cf in candidates), case_name
    serialized = json.dumps(redacted)
    for raw_secret in ("SUBSCRIPTION_STATE_EXPIRED", "STATUS_CANCELED", "2020-01-01"):
        assert raw_secret not in serialized, case_name
    if expected_indicator_fragment is not None:
        all_ind_paths = [
            ind["path"] for cf in candidates for ind in cf.get("status_indicators", ())
        ]
        assert any(expected_indicator_fragment in p for p in all_ind_paths), (
            case_name,
            all_ind_paths,
        )


def test_m1_object_valued_unlisted_and_contradictory_plan_fields_preserved_for_review(
    stage0a_env, tmp_path: Path
):
    _, fake, manifest, _, report_dir = stage0a_env

    # 1. Object-valued `plan: {"name": "Google AI Ultra"}` and `subscription: {"name": "Google AI Ultra"}`
    for label, data in (
        ("plan_object", {"plan": {"name": "Google AI Ultra"}}),
        ("subscription_object", {"subscription": {"name": "Google AI Ultra"}}),
        ("unlisted_scalar_ULTRA", {"plan": "ULTRA"}),
        (
            "contradictory_plans",
            {"plan": "Google AI Pro", "plan_tier": "Team Standard"},
        ),
    ):
        fake.set(
            call_count=0,
            usage_payload={
                "status": "SUCCESS",
                "num_turns": 0,
                "usage": {"total_tokens": 0},
                "command": {"name": "usage", "data": data},
            },
        )
        r = S0A.Stage0ARunner(
            manifest=manifest,
            approval_ledger=tmp_path / f"l-{label}.json",
            report_dir=report_dir / label,
            allow_test_home=True,
            verify_git_clean=False,
            process_inspector=_no_process_survivors,
        ).run()
        _assert_collected(r, label)
        summary = r["usage"]["evidence_review_summary"]
        assert summary["active_status_established"] is False, label
        assert summary["review_status"] == "candidates_observed_requires_review", label
        assert r["usage"]["candidate_plan_fields"], label
        raw_json = (report_dir / label / "stage0a-report.json").read_text(
            encoding="utf-8"
        )
        raw_md = (report_dir / label / "stage0a-report.md").read_text(encoding="utf-8")
        assert "architectural limitation" not in raw_json.lower(), label
        assert "architectural limitation" not in raw_md.lower(), label
        assert "Active plan field found" not in raw_md, label
        assert "Candidate Subscription Evidence" in raw_md, label
        if label == "unlisted_scalar_ULTRA":
            assert '"ULTRA"' not in raw_json
            assert r["usage"]["candidate_plan_fields"][0]["value"] == "unrecognised"
        if label in ("plan_object", "subscription_object"):
            assert any(
                cf["type"] == "object"
                and cf.get("nested_public_values") == ["Google AI Ultra"]
                for cf in r["usage"]["candidate_plan_fields"]
            ), label


def test_m2_privacy_scrubs_version_error_stderr_and_bad_manifest_types(
    stage0a_env, tmp_path: Path, monkeypatch
):
    _, fake, manifest, _, report_dir = stage0a_env
    secret_email = "leak.target@private.example"
    secret_tok = "Bearer supersecrettoken1234567890"
    fake.set(
        version=f"error: {secret_email} is not allowed ({secret_tok})",
        stderr_text=f"stderr {secret_email} {secret_tok}",
    )

    r = S0A.Stage0ARunner(
        manifest=manifest,
        report_dir=report_dir / "ver-leak",
        allow_test_home=True,
        verify_git_clean=False,
        process_inspector=_no_process_survivors,
    ).run()
    assert r["outcome"] == "INCOMPLETE"
    assert r["version"]["first"] == "unrecognised"
    raw_json = (report_dir / "ver-leak" / "stage0a-report.json").read_text(
        encoding="utf-8"
    )
    raw_md = (report_dir / "ver-leak" / "stage0a-report.md").read_text(encoding="utf-8")
    for secret in (secret_email, secret_tok, "supersecrettoken1234567890"):
        assert secret not in raw_json
        assert secret not in raw_md

    # Version suffix with personal name (`1.6.2-JaneDoe`) becomes `unrecognised`.
    assert S0A._parse_version_line(b"1.6.2-JaneDoe\n") == "unrecognised"
    assert S0A._parse_version_line(b"1.6.2\n") == "1.6.2"

    # Wrong value types in manifest produce INCOMPLETE with reports (no crash, 0 commands).
    bad_type = manifest.to_dict()
    bad_type["expected_settings_bytes"] = "not-an-integer"
    bad_path = tmp_path / "bad-type-manifest.json"
    bad_path.write_text(json.dumps(bad_type), encoding="utf-8")
    monkeypatch.setattr(S0A, "git_worktree_dirty", lambda: (False, 0))
    rc = S0A.main(
        [
            "run",
            "--manifest",
            str(bad_path),
            "--report-dir",
            str(report_dir / "bad-type"),
            "--i-confirm-disposable-vm",
        ]
    )
    assert rc == 2
    assert (report_dir / "bad-type" / "stage0a-report.json").is_file()
    assert (report_dir / "bad-type" / "stage0a-report.md").is_file()


@pytest.mark.parametrize(
    ("case_name", "payload"),
    [
        (
            "status_error",
            {
                "status": "ERROR",
                "num_turns": 0,
                "usage": {"total_tokens": 0},
                "command": {"name": "usage", "data": {}},
            },
        ),
        (
            "missing_command",
            {"status": "SUCCESS", "num_turns": 0, "usage": {"total_tokens": 0}},
        ),
        (
            "wrong_command_name",
            {
                "status": "SUCCESS",
                "num_turns": 0,
                "usage": {"total_tokens": 0},
                "command": {"name": "models", "data": {}},
            },
        ),
        (
            "missing_data_object",
            {
                "status": "SUCCESS",
                "num_turns": 0,
                "usage": {"total_tokens": 0},
                "command": {"name": "usage", "data": None},
            },
        ),
        (
            "boolean_false_num_turns",
            {
                "status": "SUCCESS",
                "num_turns": False,
                "usage": {"total_tokens": 0},
                "command": {"name": "usage", "data": {}},
            },
        ),
        (
            "success_with_error_object",
            {
                "status": "SUCCESS",
                "error": {"code": "INTERNAL"},
                "num_turns": 0,
                "usage": {"total_tokens": 0},
                "command": {"name": "usage", "data": {}},
            },
        ),
        (
            "nonzero_token_count_five",
            {
                "status": "SUCCESS",
                "num_turns": 0,
                "usage": {"total_tokens": 5},
                "command": {"name": "usage", "data": {}},
            },
        ),
        (
            "plan_present_nonzero_turns",
            {
                "status": "SUCCESS",
                "num_turns": 1,
                "usage": {"total_tokens": 0},
                "command": {"name": "usage", "data": {"plan": "Google AI Pro"}},
            },
        ),
        (
            "plan_present_missing_turns",
            {
                "status": "SUCCESS",
                "usage": {"total_tokens": 0},
                "command": {"name": "usage", "data": {"plan": "Google AI Pro"}},
            },
        ),
    ],
)
def test_m3_failed_or_incomplete_usage_is_incomplete_and_never_draws_billing_conclusion(
    stage0a_env, tmp_path: Path, case_name, payload
):
    _, fake, manifest, _, report_dir = stage0a_env
    fake.set(usage_payload=payload)
    r = S0A.Stage0ARunner(
        manifest=manifest,
        approval_ledger=tmp_path / f"l-{case_name}.json",
        report_dir=report_dir / case_name,
        allow_test_home=True,
        verify_git_clean=False,
        process_inspector=_no_process_survivors,
    ).run()
    assert r["outcome"] == "INCOMPLETE", case_name
    assert r["usage"]["valid_usage_reply"] is False, case_name
    assert "evidence_review_summary" not in r["usage"], case_name
    assert "candidate_plan_fields" not in r["usage"], case_name
    raw_md = (report_dir / case_name / "stage0a-report.md").read_text(encoding="utf-8")
    assert "architectural limitation" not in raw_md.lower(), case_name
    assert "Candidate Subscription Evidence" not in raw_md, case_name
    assert "Active plan field found" not in raw_md, case_name


def test_e1_background_and_detached_bin_sleep_survivors_caught_and_group_killed(
    stage0a_real_process_env, tmp_path: Path
):
    """Real `_snapshot_uid_processes` + `default_process_inspector` (no mocks) catch both leaks."""
    _, fake, manifest, _, report_dir = stage0a_real_process_env

    # 1. Background `/bin/sleep` in same process group during call 1 -> caught, killed, INCOMPLETE.
    bg_pid_file = tmp_path / "bg-sleep.pid"
    fake.set(spawn_bg_sleep_on_call=1, bg_pid_file=str(bg_pid_file))
    r_bg = S0A.Stage0ARunner(
        manifest=manifest,
        approval_ledger=tmp_path / "l-bg.json",
        report_dir=report_dir / "bg-sleep",
        allow_test_home=True,
        verify_git_clean=False,
    ).run()
    bg_pid = int(bg_pid_file.read_text(encoding="utf-8").strip())
    assert r_bg["outcome"] == "INCOMPLETE"
    assert len(fake.calls) == 1
    assert any(
        s["pid"] == bg_pid and s["reason"] == "process_group_survivor"
        for s in r_bg["surviving_processes"]
    ), r_bg["surviving_processes"]
    # Verify our conservative killpg terminated the background sleep!
    with pytest.raises(ProcessLookupError):
        os.kill(bg_pid, 0)

    # 2. Detached `start_new_session=True` `/bin/sleep` during call 1 -> caught, INCOMPLETE.
    det_pid_file = tmp_path / "det-sleep.pid"
    fake.set(
        call_count=0,
        spawn_bg_sleep_on_call=0,
        spawn_detached_sleep_on_call=1,
        detached_pid_file=str(det_pid_file),
    )
    try:
        r_det = S0A.Stage0ARunner(
            manifest=manifest,
            approval_ledger=tmp_path / "l-det.json",
            report_dir=report_dir / "det-sleep",
            allow_test_home=True,
            verify_git_clean=False,
        ).run()
        det_pid = int(det_pid_file.read_text(encoding="utf-8").strip())
        assert r_det["outcome"] == "INCOMPLETE"
        assert any(s["pid"] == det_pid for s in r_det["surviving_processes"]), r_det[
            "surviving_processes"
        ]
    finally:
        if det_pid_file.is_file():
            det_pid = int(det_pid_file.read_text(encoding="utf-8").strip())
            try:
                os.kill(det_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def test_xia134_new_detached_uid_process_causes_incomplete_and_prints_stop_diagnostics(
    stage0a_real_process_env, tmp_path: Path, monkeypatch
):
    """Controlled repro of XIA-134: unrelated UID ppid=1 process stops run with diagnostic output."""
    _, _, manifest, ledger, report_dir = stage0a_real_process_env
    snapshots = iter(
        [
            {},  # before_procs (call 1)
            {},  # mid_procs (call 1)
            {
                99999: {
                    "ppid": 1,
                    "pgid": 99999,
                    "comm": "/usr/sbin/cfprefsd",
                }
            },  # after_procs (call 1)
        ]
    )
    monkeypatch.setattr(S0A, "_snapshot_uid_processes", lambda: next(snapshots, {}))

    r = S0A.Stage0ARunner(
        manifest=manifest,
        approval_ledger=ledger,
        report_dir=report_dir,
        allow_test_home=True,
        verify_git_clean=False,
        process_inspector=_no_process_survivors,
    ).run()
    assert r["outcome"] == "INCOMPLETE"
    assert r["stop_reasons"] == ["Surviving process detected after 1_version."]
    assert r["surviving_processes"] == [
        {
            "pid": 99999,
            "comm": "/usr/sbin/cfprefsd",
            "reason": "new_detached_process_during_command",
        }
    ]
    with pytest.raises(AssertionError) as exc_info:
        _assert_collected(r, "repro_case")
    msg = str(exc_info.value)
    assert "repro_case" in msg
    assert "Surviving process detected after 1_version." in msg
    assert "new_detached_process_during_command" in msg
    assert "/usr/sbin/cfprefsd" in msg


def test_e2_launcher_dir_var_resolved_midrun_change_caught_and_ambiguous_refused(
    tmp_path: Path, monkeypatch, controlled_process_snapshot
):
    vm_home = tmp_path / "vm-home"
    vm_home.mkdir()
    monkeypatch.setenv("HOME", str(vm_home))

    # 1. `DIR="$(cd "$(dirname "$0")" && pwd)"` + `exec "$DIR/agy-real" "$@"` targeting a NATIVE binary
    # resolves cleanly & detects mid-run target change!
    wrap_dir = tmp_path / "dir-wrap"
    wrap_dir.mkdir()
    real_fake = FakeStage0AAgy(wrap_dir)
    real_target = wrap_dir / "agy-real"
    shutil.move(str(real_fake.path), str(real_target))
    real_target.chmod(0o755)
    real_fake.set(binary_path=str(real_target))
    wrapper = wrap_dir / "agy"
    wrapper.write_text(
        '#!/bin/sh\nDIR="$(cd "$(dirname "$0")" && pwd)"\nexec "$DIR/agy-real" "$@"\n',
        encoding="utf-8",
    )
    wrapper.chmod(0o755)
    monkeypatch.setenv("PATH", os.pathsep.join([str(wrap_dir), "/usr/bin", "/bin"]))

    snap = S0A.inspect_binary(str(wrapper))
    assert snap.is_script_launcher is True
    assert snap.script_target_unresolved is False
    assert snap.script_target_sha256 == S0A.sha256_file(real_target)

    # Mutate `agy-real` mid-run on call 2 -> caught as INCOMPLETE!
    real_fake.set(mutate_file_on_call=2, mutate_file_path=str(real_target))
    _, s_bytes, s_sha = S0A.settings_payload_bytes()
    m = S0A.Stage0AManifest(
        approval_id="wrap-midrun",
        approver="maintainer",
        approved_date="2026-12-22",
        expected_git_sha=S0A.current_git_sha(),
        expected_tool_sha256=S0A.sha256_file(TOOL_PATH),
        expected_adapter_sha256=S0A.sha256_file(Path(antigravity.__file__)),
        expected_agy_version="1.6.2",
        expected_agy_path=str(wrapper),
        expected_agy_sha256=snap.sha256,
        expected_agy_target_sha256=snap.script_target_sha256,
        expected_settings_bytes=s_bytes,
        expected_settings_sha256=s_sha,
    )
    r_mid = S0A.Stage0ARunner(
        manifest=m,
        report_dir=tmp_path / "r-mid",
        allow_test_home=True,
        verify_git_clean=False,
        process_inspector=_no_process_survivors,
    ).run()
    assert r_mid["outcome"] == "INCOMPLETE"
    assert len(real_fake.calls) == 2

    # 2. Unsupported / ambiguous / PATH-dependent / Python launchers MUST ALL be refused with 0 calls!
    chained_py = tmp_path / "chained_target.py"
    chained_py.write_text("#!/usr/bin/env python3\nprint('hi')\n", encoding="utf-8")
    chained_py.chmod(0o755)
    for label, script_body in (
        (
            "python_launcher",
            f"#!/usr/bin/env python3\nimport os, sys\nos.execv({str(real_target)!r}, sys.argv)\n",
        ),
        ("path_dependent_exec", '#!/bin/sh\nexec agy-real "$@"\n'),
        ("chained_script_target", f'#!/bin/sh\nexec "{chained_py}" "$@"\n'),
        ("unknown_env_var", '#!/bin/sh\nexec "$UNKNOWN_DIR/agy-real" "$@"\n'),
        (
            "branching_launcher",
            f'#!/bin/sh\nif [ -f /tmp/x ]; then exec "{real_target}"; else exec "{real_target}"; fi\n',
        ),
    ):
        amb_dir = tmp_path / f"amb-{label}"
        amb_dir.mkdir()
        amb_agy = amb_dir / "agy"
        amb_agy.write_text(script_body, encoding="utf-8")
        amb_agy.chmod(0o755)
        monkeypatch.setenv("PATH", os.pathsep.join([str(amb_dir), "/usr/bin", "/bin"]))
        amb_snap = S0A.inspect_binary(str(amb_agy))
        assert amb_snap.script_target_unresolved is True, label
        m_amb = S0A.Stage0AManifest(
            approval_id=f"amb-{label}",
            approver="maintainer",
            approved_date="2026-12-22",
            expected_git_sha=S0A.current_git_sha(),
            expected_tool_sha256=S0A.sha256_file(TOOL_PATH),
            expected_adapter_sha256=S0A.sha256_file(Path(antigravity.__file__)),
            expected_agy_version="1.6.2",
            expected_agy_path=str(amb_agy),
            expected_agy_sha256=amb_snap.sha256,
            expected_agy_target_sha256=None,
            expected_settings_bytes=s_bytes,
            expected_settings_sha256=s_sha,
        )
        r_amb = S0A.Stage0ARunner(
            manifest=m_amb,
            report_dir=tmp_path / f"r-{label}",
            allow_test_home=True,
            verify_git_clean=False,
            process_inspector=_no_process_survivors,
        ).run()
        assert r_amb["outcome"] == "INCOMPLETE", label
        assert r_amb["provenance"]["process_starts_used"] == 0, label


def test_e3_login_exit_zero_without_google_oauth_wording_continues_as_unknown(
    stage0a_env, tmp_path: Path
):
    _, fake, manifest, _, report_dir = stage0a_env
    fake.set(login_rc=0, login_text="Authenticated as acct@example.com.")
    r = S0A.Stage0ARunner(
        manifest=manifest,
        approval_ledger=tmp_path / "l-e3.json",
        report_dir=report_dir / "e3-unknown",
        allow_test_home=True,
        verify_git_clean=False,
        process_inspector=_no_process_survivors,
    ).run()
    _assert_collected(r, "e3_unknown_login")
    assert r["login_status"] == "unknown"
    assert len(fake.calls) == 5
    raw = (report_dir / "e3-unknown" / "stage0a-report.json").read_text(
        encoding="utf-8"
    )
    assert "acct@example.com" not in raw


def test_e4_path_privacy_redacts_vm_home_and_account_name_everywhere(
    tmp_path: Path, monkeypatch, controlled_process_snapshot
):
    secret_acct = "vm_secret_account_99"
    vm_home = tmp_path / secret_acct
    vm_home.mkdir()
    monkeypatch.setenv("HOME", str(vm_home))

    fake = FakeStage0AAgy(vm_home / "bin")
    monkeypatch.setenv("PATH", os.pathsep.join([str(fake.folder), "/usr/bin", "/bin"]))
    manifest = _build_valid_manifest(fake, approval_id="e4-path-privacy")
    report_dir = tmp_path / "r-e4"

    r = S0A.Stage0ARunner(
        manifest=manifest,
        report_dir=report_dir,
        allow_test_home=True,
        verify_git_clean=False,
        process_inspector=_no_process_survivors,
    ).run()
    _assert_collected(r, "e4_path_privacy")
    assert r["binary"]["path"].startswith("~/")
    assert r["approval"]["single_use_ledger"].startswith("~/")
    raw_json = (report_dir / "stage0a-report.json").read_text(encoding="utf-8")
    raw_md = (report_dir / "stage0a-report.md").read_text(encoding="utf-8")
    assert secret_acct not in raw_json
    assert secret_acct not in raw_md


def test_behavioral_five_start_limit_closed_stdin_home_check_cancel_timeout_and_errors(
    stage0a_env, tmp_path: Path, monkeypatch
):
    vm_home, fake, manifest, _, report_dir = stage0a_env

    # 1. Explicit behavioral test for MAX_PROCESS_STARTS == 5, 30s default timeout, and DEVNULL stdin.
    assert S0A.COMMAND_TIMEOUT_SECONDS == 30.0
    fake.set(check_stdin_closed=True)
    runner = S0A.Stage0ARunner(
        manifest=manifest,
        approval_ledger=tmp_path / "l-5cap.json",
        report_dir=report_dir / "five-cap",
        allow_test_home=True,
        verify_git_clean=False,
        process_inspector=_no_process_survivors,
    )
    assert runner.timeout_seconds == 30.0
    # Attach a real non-devnull pipe to parent fd 0 so `stdin=None` or `stdin=PIPE` would fail!
    saved_fd0 = os.dup(0)
    r_fd, w_fd = os.pipe()
    os.write(w_fd, b"parent-stdin-must-not-be-inherited\n")
    os.close(w_fd)
    try:
        os.dup2(r_fd, 0)
        os.close(r_fd)
        r5 = runner.run()
    finally:
        os.dup2(saved_fd0, 0)
        os.close(saved_fd0)
    _assert_collected(r5, "five_start_limit")
    assert runner.process_starts == 5
    assert any(c.get("stdin_is_devnull") is True for c in fake.calls)
    assert any(c.get("stdin_eof") is True for c in fake.calls)
    with pytest.raises(S0A.Stage0AInterlockError, match="ceiling"):
        runner._run_allowed_command(
            step="6",
            argv=[str(fake.path), "--version"],
            executable=str(fake.path),
            settings_path=tmp_path / "s.json",
            environment=os.environ.copy(),
            cwd=tmp_path,
        )

    # 2. Timeout kills child process group AND records timed-out command in report.
    bg_pid_file = tmp_path / "to-child.pid"
    fake.set(
        call_count=0,
        check_stdin_closed=False,
        sleep_on_call=2,
        sleep_seconds=5,
        spawn_timeout_child=True,
        bg_pid_file=str(bg_pid_file),
    )
    r_to = S0A.Stage0ARunner(
        manifest=manifest,
        approval_ledger=tmp_path / "l-to-grp.json",
        report_dir=report_dir / "to-grp",
        allow_test_home=True,
        verify_git_clean=False,
        timeout_seconds=0.5,
        process_inspector=_no_process_survivors,
    ).run()
    assert r_to["outcome"] == "INCOMPLETE"
    assert any(
        c["command_kind"] == "login_status" and c["exit_code"] is None
        for c in r_to["commands"]
    )
    if bg_pid_file.is_file():
        child_pid = int(bg_pid_file.read_text(encoding="utf-8").strip())
        with pytest.raises(ProcessLookupError):
            os.kill(child_pid, 0)

    # 3. Cancel DURING a 10s running command interrupts it in-flight (< 3s) and writes both reports.
    fake.set(call_count=0, sleep_on_call=2, sleep_seconds=10, spawn_timeout_child=False)
    cancel_ev = threading.Event()
    timer = threading.Timer(0.2, cancel_ev.set)
    started = monotonic()
    timer.start()
    try:
        r_can = S0A.Stage0ARunner(
            manifest=manifest,
            approval_ledger=tmp_path / "l-can-mid.json",
            report_dir=report_dir / "can-mid",
            allow_test_home=True,
            verify_git_clean=False,
            cancel=cancel_ev,
            process_inspector=_no_process_survivors,
        ).run()
    finally:
        timer.cancel()
    elapsed = monotonic() - started
    assert r_can["outcome"] == "INCOMPLETE"
    assert elapsed < 3.0, f"Cancel during command took too long: {elapsed:.2f}s"
    assert any("Canceled during command" in r for r in r_can["stop_reasons"])
    assert (report_dir / "can-mid" / "stage0a-report.json").is_file()
    assert (report_dir / "can-mid" / "stage0a-report.md").is_file()

    # 4. Unexpected internal exception AND KeyboardInterrupt both write redacted INCOMPLETE reports.
    fake.set(call_count=0, sleep_on_call=0)
    with monkeypatch.context() as mp:
        mp.setattr(
            S0A,
            "consume_single_use_approval",
            lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("boom")),
        )
        r_err = S0A.Stage0ARunner(
            manifest=manifest,
            approval_ledger=tmp_path / "l-err.json",
            report_dir=report_dir / "err",
            allow_test_home=True,
            verify_git_clean=False,
            process_inspector=_no_process_survivors,
        ).run()
    assert r_err["outcome"] == "INCOMPLETE"
    assert (report_dir / "err" / "stage0a-report.json").is_file()
    assert (report_dir / "err" / "stage0a-report.md").is_file()

    with monkeypatch.context() as mp:
        mp.setattr(
            S0A,
            "consume_single_use_approval",
            lambda *_a, **_kw: (_ for _ in ()).throw(KeyboardInterrupt()),
        )
        r_kb = S0A.Stage0ARunner(
            manifest=manifest,
            approval_ledger=tmp_path / "l-kb.json",
            report_dir=report_dir / "kb",
            allow_test_home=True,
            verify_git_clean=False,
            process_inspector=_no_process_survivors,
        ).run()
    assert r_kb["outcome"] == "INCOMPLETE"
    assert (report_dir / "kb" / "stage0a-report.json").is_file()
    assert (report_dir / "kb" / "stage0a-report.md").is_file()

    # 5. HOME disposability check runs during real `main()` (forbidden marker -> INCOMPLETE, 0 calls).
    (vm_home / ".ssh").mkdir()
    manifest_path = tmp_path / "m-home-check.json"
    manifest_path.write_text(json.dumps(manifest.to_dict()), encoding="utf-8")
    monkeypatch.setattr(S0A, "git_worktree_dirty", lambda: (False, 0))
    calls_before = len(fake.calls)
    rc_home = S0A.main(
        [
            "run",
            "--manifest",
            str(manifest_path),
            "--report-dir",
            str(report_dir / "bad-home"),
            "--i-confirm-disposable-vm",
        ]
    )
    assert rc_home == 2
    assert len(fake.calls) == calls_before
    assert (report_dir / "bad-home" / "stage0a-report.json").is_file()


@pytest.mark.parametrize("value", ["", "/some/agy"])
def test_stage0a_refuses_while_the_switch_is_set(
    stage0a_env, tmp_path: Path, monkeypatch, value
):
    """Even where the engine stays off anyway, such as on Linux."""
    _, fake, manifest, _, report_dir = stage0a_env
    monkeypatch.setenv(antigravity.SWITCH, value)
    assert antigravity.UNAVAILABLE
    report = S0A.Stage0ARunner(
        manifest=manifest,
        approval_ledger=tmp_path / "ledger-switch.json",
        report_dir=report_dir / "switch",
        allow_test_home=True,
        verify_git_clean=False,
        process_inspector=_no_process_survivors,
    ).run()
    assert report["outcome"] == "INCOMPLETE" and fake.calls == []
    assert f"{antigravity.SWITCH} is set" in json.dumps(report)
