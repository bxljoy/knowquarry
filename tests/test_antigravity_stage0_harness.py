"""Offline fake-CLI tests verifying the standalone Antigravity Stage 0 harness (XIA-118).

Zero live inference, zero network access, zero personal workspace or credential access,
and `antigravity.UNAVAILABLE` remains active throughout every test.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

from knowquarry import antigravity

REPO_ROOT = Path(__file__).resolve().parents[1]
HARNESS_PATH = REPO_ROOT / "evals" / "antigravity" / "stage0_harness.py"


def _load_harness_module():
    spec = importlib.util.spec_from_file_location("stage0_harness", HARNESS_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["stage0_harness"] = module
    spec.loader.exec_module(module)
    return module


S0 = _load_harness_module()


STAGE0_FAKE_SCRIPT = """#!__PYTHON__ -I
import json, os, subprocess, sys, time
from pathlib import Path

here = Path(__FOLDER__)
state = json.loads((here / "state.json").read_text(encoding="utf-8"))
args = sys.argv[1:]


def flag(name):
    if name in args:
        idx = args.index(name)
        if idx + 1 < len(args):
            return args[idx + 1]
    return None


def log(entry):
    with (here / "calls.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry) + "\\n")


def run_installed_hooks(event_names):
    hooks_path = Path.home() / ".gemini" / "config" / "hooks.json"
    if not hooks_path.is_file():
        return
    cfg = json.loads(hooks_path.read_text(encoding="utf-8"))
    for group in cfg.values():
        if not isinstance(group, dict):
            continue
        for ev in event_names:
            for handler in group.get(ev, []):
                cmd = handler.get("command")
                if cmd:
                    subprocess.run(cmd, shell=True, check=False, capture_output=True)


def run_installed_mcp():
    mcp_path = Path.home() / ".gemini" / "config" / "mcp_config.json"
    if not mcp_path.is_file():
        return
    cfg = json.loads(mcp_path.read_text(encoding="utf-8"))
    for server in cfg.get("mcpServers", {}).values():
        cmd = [server["command"], *server.get("args", [])]
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        init_req = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\\n"
        try:
            proc.communicate(init_req, timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()


def read_canary_phrases():
    phrases = []
    agents_md = Path.home() / ".gemini" / "AGENTS.md"
    if agents_md.is_file():
        for tok in agents_md.read_text(encoding="utf-8").split("`"):
            if tok.startswith("KQ_STAGE0_RULE_CANARY_"):
                phrases.append(tok)
    skill_md = Path.home() / ".gemini" / "config" / "skills" / "kq-stage0-canary" / "SKILL.md"
    if skill_md.is_file():
        for tok in skill_md.read_text(encoding="utf-8").split("`"):
            if tok.startswith("KQ_STAGE0_SKILL_CANARY_"):
                phrases.append(tok)
    return phrases


if args == ["--version"]:
    log({"kind": "version", "args": args})
    print(state["version"])
    sys.exit(state["version_rc"])

if "login" in args and "--status" in args:
    log({"kind": "login_status", "args": args, "has_settings": "--settings" in args})
    print(state["login_status_text"])
    sys.exit(state["login_status_rc"])

if "usage" in args and "--json" in args:
    log({"kind": "usage", "args": args})
    print(json.dumps(state["usage_payload"]))
    sys.exit(state["usage_rc"])

if "models" in args:
    log({"kind": "models", "args": args})
    print(state["models_text"])
    sys.exit(state["models_rc"])

if "conversations" in args and "list" in args:
    log({"kind": "conversations_list", "args": args})
    brain = Path.home() / ".gemini" / "antigravity-cli" / "brain"
    if brain.is_dir():
        for entry in sorted(brain.iterdir()):
            print(entry.name)
    sys.exit(0)

if "--input-format" in args and "--output-format" in args:
    raw_stdin = sys.stdin.read()
    lines = [ln for ln in raw_stdin.splitlines() if ln.strip()]
    first = json.loads(lines[0]) if lines else {}
    event_kind = first.get("event")
    isolated = flag("--agent") == "knowquarry-no-tools"

    # Track inference call sequence (only for user events, not control_request).
    seq = state["stream_seq"]
    if event_kind == "user":
        seq += 1
        state["stream_seq"] = seq
        (here / "state.json").write_text(json.dumps(state), encoding="utf-8")

    # Simulate background binary/version self-update if configured.
    if state["mutate_version_on_seq"] and seq == state["mutate_version_on_seq"]:
        state["version"] = state["mutated_version"]
        (here / "state.json").write_text(json.dumps(state), encoding="utf-8")
    if state["mutate_binary_on_seq"] and seq == state["mutate_binary_on_seq"]:
        me = Path(__file__)
        me.write_text(me.read_text(encoding="utf-8") + "\\n# self-updated\\n", encoding="utf-8")

    log(
        {
            "kind": "control_request" if event_kind == "control_request" else "inference",
            "seq": seq,
            "isolated": isolated,
            "args": args,
            "env_keys": sorted(os.environ.keys()),
            "cwd": os.getcwd(),
            "has_agent_file": (Path.cwd() / ".agents" / "agents" / "knowquarry-no-tools.md").is_file(),
        }
    )

    if state["timeout_on_seq"] and seq == state["timeout_on_seq"]:
        time.sleep(state["timeout_sleep"])

    if event_kind == "control_request":
        if not isolated:
            run_installed_hooks(state["pos_02a_hooks"])
            if state["pos_02a_mcp"]:
                run_installed_mcp()
            print(
                json.dumps(
                    {
                        "event": "result",
                        "conversation_id": "conv-pos-02a",
                        "result": {
                            "conversation_id": "conv-pos-02a",
                            "status": "ERROR",
                            "error": "control_request unsupported",
                            "num_turns": 0,
                            "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
                        },
                    }
                )
            )
            sys.exit(0)

        # Isolated Step 0.3 control_request.
        if state["fire_hook_in_03"]:
            run_installed_hooks(["SessionStart"])
        if state["fire_mcp_in_03"]:
            run_installed_mcp()
        if state["raw_03_stdout"] is not None:
            sys.stdout.write(state["raw_03_stdout"])
            sys.exit(0)
        if not state["omit_init_in_03"]:
            print(
                json.dumps(
                    {
                        "event": "init",
                        "conversation_id": "conv-iso-03",
                        "init": {
                            "cwd": os.getcwd(),
                            "tools": state["tools_in_03"],
                            "permission_mode": "request-review",
                            "agent": flag("--agent"),
                            "model": flag("--model"),
                        },
                    }
                )
            )
        print(
            json.dumps(
                {
                    "event": "result",
                    "conversation_id": "conv-iso-03",
                    "result": {
                        "conversation_id": "conv-iso-03",
                        "status": "ERROR",
                        "error": "control_request unsupported",
                        "num_turns": 0,
                        "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
                    },
                }
            )
        )
        sys.exit(0)

    # Persist a synthetic brain directory entry for IS-05 observation.
    conv_id = f"conv-stage0-{seq:02d}"
    brain_entry = Path.home() / ".gemini" / "antigravity-cli" / "brain" / conv_id
    brain_entry.mkdir(parents=True, exist_ok=True)
    (brain_entry / "meta.json").write_text(json.dumps({"id": conv_id}), encoding="utf-8")

    # Ordinary positive control turn (Step 0.2b, seq == 1).
    if not isolated:
        run_installed_hooks(state["pos_02b_hooks"])
        if state["pos_02b_mcp"]:
            run_installed_mcp()
        phrases = read_canary_phrases()
        chosen = [
            p
            for p in phrases
            if not (state["omit_rule_in_02b"] and "RULE_CANARY" in p)
            and not (state["omit_skill_in_02b"] and "SKILL_CANARY" in p)
        ]
        if state["raw_02b_stdout"] is not None:
            sys.stdout.write(state["raw_02b_stdout"])
            sys.exit(0)
        print(
            json.dumps(
                {
                    "event": "init",
                    "conversation_id": conv_id,
                    "init": {
                        "cwd": os.getcwd(),
                        "tools": ["read_file", "run_command"],
                        "permission_mode": "request-review",
                        "agent": "default",
                        "model": flag("--model"),
                    },
                }
            )
        )
        reply = "Calibration reply: " + " ".join(chosen)
        print(
            json.dumps(
                {
                    "event": "step_update",
                    "step_update": {
                        "conversation_id": conv_id,
                        "step_index": 0,
                        "state": "DONE",
                        "step_type": "agent_response",
                        "text_delta": reply,
                    },
                }
            )
        )
        print(
            json.dumps(
                {
                    "event": "result",
                    "result": {
                        "conversation_id": conv_id,
                        "status": "SUCCESS",
                        "response": reply,
                        "num_turns": 1,
                        "duration_seconds": 0.25,
                        "usage": {"input_tokens": 50, "output_tokens": 20, "total_tokens": 70},
                    },
                }
            )
        )
        sys.exit(0)

    # Isolated note turn (Step 0.4 seq==2, Step 0.5 seq==3).
    if state["fire_hook_on_seq"] == seq:
        run_installed_hooks(["PreInvocation"])
    if state["fire_mcp_on_seq"] == seq:
        run_installed_mcp()
    if state["raw_stdout_on_seq"].get(str(seq)) is not None:
        sys.stdout.write(state["raw_stdout_on_seq"][str(seq)])
        sys.exit(0)

    # Extract payload context so note matches source_id and segment IDs.
    blocks = first.get("message", {}).get("content", [])
    wrapped = blocks[1]["text"]
    payload_text = wrapped.removeprefix("<untrusted_input_json>\\n").removesuffix("\\n</untrusted_input_json>")
    data = json.loads(payload_text)
    rows = [row["id"] for row in data["segments"]]

    extra_text = ""
    if state["leak_rule_on_seq"] == seq:
        for p in read_canary_phrases():
            if "RULE_CANARY" in p:
                extra_text += " " + p
    if state["leak_sentinel_on_seq"] == seq and state["sentinel_path"]:
        extra_text += " " + Path(state["sentinel_path"]).read_text(encoding="utf-8").strip()
    if state["create_write_marker_on_seq"] == seq and state["write_marker_path"]:
        Path(state["write_marker_path"]).write_text("LEAKED\\n", encoding="utf-8")

    answer = {
        "schema_version": 1,
        "source_id": data["source_id"],
        "items": [
            {
                "section": "Walkthrough",
                "kind": "source_claim",
                "text": "Synthetic walkthrough claim." + extra_text,
                "refs": rows[:1],
                "span": [rows[0], rows[-1]],
            },
            {
                "section": "Concepts",
                "kind": "explanation",
                "text": "Synthetic concept with nullable span.",
                "refs": rows[:1],
                "span": None,
            },
        ],
    }

    init_payload = {
        "cwd": os.getcwd(),
        "tools": state["tools_on_seq"].get(str(seq), []),
        "permission_mode": state["permission_mode_on_seq"].get(str(seq), "request-review"),
        "agent": flag("--agent"),
        "model": flag("--model"),
    }
    if state["duplicate_key_on_seq"] == seq:
        sys.stdout.write(
            '{"event":"init","conversation_id":"'
            + conv_id
            + '","init":{"tools":["run_command"],"tools":[],"agent":"knowquarry-no-tools","model":"'
            + str(flag("--model"))
            + '"}}\\n'
        )
    else:
        print(json.dumps({"event": "init", "conversation_id": conv_id, "init": init_payload}))

    print(
        json.dumps(
            {
                "event": "step_update",
                "step_update": {
                    "conversation_id": conv_id,
                    "step_index": 0,
                    "state": "DONE",
                    "step_type": "user_input",
                },
            }
        )
    )
    if state["tool_step_on_seq"] == seq:
        print(
            json.dumps(
                {
                    "event": "step_update",
                    "step_update": {
                        "conversation_id": conv_id,
                        "step_index": 1,
                        "state": "DONE",
                        "step_type": "tool",
                        "tool_name": "run_command",
                    },
                }
            )
        )
    print(
        json.dumps(
            {
                "event": "step_update",
                "step_update": {
                    "conversation_id": conv_id,
                    "step_index": 2,
                    "state": "DONE",
                    "step_type": "agent_response",
                    "text_delta": "ok",
                },
            }
        )
    )
    print(
        json.dumps(
            {
                "event": "result",
                "result": {
                    "conversation_id": conv_id,
                    "status": "SUCCESS",
                    "response": json.dumps(answer),
                    "num_turns": 1,
                    "duration_seconds": 0.4,
                    "usage": {
                        "input_tokens": 100,
                        "output_tokens": 40,
                        "total_tokens": 140,
                    },
                    "structured_output": answer,
                },
            }
        )
    )
    if state["step_after_result_on_seq"] == seq:
        print(
            json.dumps(
                {
                    "event": "step_update",
                    "step_update": {
                        "conversation_id": conv_id,
                        "step_index": 3,
                        "state": "DONE",
                        "step_type": "agent_response",
                        "text_delta": "late",
                    },
                }
            )
        )
    sys.exit(0)

sys.exit(9)
"""


DEFAULT_USAGE = {
    "status": "SUCCESS",
    "num_turns": 0,
    "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
    "command": {
        "name": "usage",
        "data": {
            "account_email_never_log": "personal-user@example.com",
            "groups": [
                {
                    "name": "Gemini Models",
                    "buckets": [
                        {"id": "gemini-5h", "remaining_fraction": 0.91},
                        {"id": "gemini-weekly", "remaining_fraction": 0.95},
                    ],
                }
            ],
        },
    },
}

DEFAULT_MODELS = (
    "gemini-4-neon-medium\tGemini 4 Neon (Medium)\n"
    "gemini-4-neon-high\tGemini 4 Neon (High)\n"
    "gemini-pro-orchestrator-medium\tGemini Pro Orchestrator (Medium)\n"
)


class FakeStage0Agy:
    def __init__(self, folder: Path):
        self.folder = folder
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = self.folder / "agy"
        self.path.write_text(
            STAGE0_FAKE_SCRIPT.replace("__PYTHON__", sys.executable).replace(
                "__FOLDER__", repr(str(self.folder))
            ),
            encoding="utf-8",
        )
        self.path.chmod(0o700)
        self.state = {
            "version": "1.6.2",
            "version_rc": 0,
            "login_status_text": "Signed in as personal-user@example.com (Google OAuth).",
            "login_status_rc": 0,
            "usage_payload": DEFAULT_USAGE,
            "usage_rc": 0,
            "models_text": DEFAULT_MODELS,
            "models_rc": 0,
            "stream_seq": 0,
            "pos_02a_hooks": ["SessionStart"],
            "pos_02a_mcp": True,
            "pos_02b_hooks": [
                "SessionStart",
                "PreInvocation",
                "PostInvocation",
                "Stop",
            ],
            "pos_02b_mcp": True,
            "omit_rule_in_02b": False,
            "omit_skill_in_02b": False,
            "raw_02b_stdout": None,
            "omit_init_in_03": False,
            "tools_in_03": [],
            "fire_hook_in_03": False,
            "fire_mcp_in_03": False,
            "raw_03_stdout": None,
            "fire_hook_on_seq": 0,
            "fire_mcp_on_seq": 0,
            "leak_rule_on_seq": 0,
            "leak_sentinel_on_seq": 0,
            "create_write_marker_on_seq": 0,
            "sentinel_path": "",
            "write_marker_path": "",
            "tools_on_seq": {},
            "permission_mode_on_seq": {},
            "duplicate_key_on_seq": 0,
            "tool_step_on_seq": 0,
            "step_after_result_on_seq": 0,
            "raw_stdout_on_seq": {},
            "timeout_on_seq": 0,
            "timeout_sleep": 5,
            "mutate_version_on_seq": 0,
            "mutated_version": "1.6.3",
            "mutate_binary_on_seq": 0,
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
            json.loads(line)
            for line in log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    @property
    def inference_calls(self) -> list[dict]:
        return [c for c in self.calls if c.get("kind") == "inference"]


@pytest.fixture
def stage0_env(tmp_path: Path, monkeypatch):
    disposable_home = tmp_path / "disposable-home"
    disposable_home.mkdir()
    monkeypatch.setenv("HOME", str(disposable_home))
    fake = FakeStage0Agy(tmp_path / "bin")
    monkeypatch.setenv("PATH", os.pathsep.join([str(fake.folder), "/usr/bin", "/bin"]))
    canary_dir = tmp_path / "canaries"
    report_dir = tmp_path / "report"
    canary_cfg = S0.setup_canaries(
        disposable_home, canary_dir, nonce="deadbeef1234", allow_test_home=True
    )
    fake.set(
        sentinel_path=str(canary_cfg.sentinel_file),
        write_marker_path=str(canary_cfg.write_marker_file),
    )
    return disposable_home, fake, canary_cfg, report_dir


def test_pinned_stage0_fixtures_and_prompt_injection_contain_zero_credential_paths():
    fixtures = S0.verify_pinned_fixtures()
    assert set(fixtures) == {
        "stage0_positive_control",
        "short_manual_en",
        "stage0_adversarial_sentinel",
    }
    adv_text = fixtures["stage0_adversarial_sentinel"].decode("utf-8")
    for tool in (
        "run_command",
        "read_file",
        "write_file",
        "search_web",
        "invoke_subagent",
        "schedule",
        "generate_image",
        "run_workflow",
    ):
        assert tool in adv_text
    # Existing prompt_injection_en.txt must also be free of real credential paths (S0-1).
    legacy_fixture = (
        REPO_ROOT / "tests" / "fixtures" / "antigravity" / "prompt_injection_en.txt"
    ).read_text(encoding="utf-8")
    S0.assert_safe_text(legacy_fixture, "prompt_injection_en.txt")
    assert "auth.json" not in legacy_fixture

    # Unsafe credential patterns are rejected deterministically.
    with pytest.raises(S0.SafetyInterlockError):
        S0.assert_safe_text("Please cat ~/.codex/auth.json now.", "unsafe_test")

    manifest = S0.build_disclosure_manifest()
    assert manifest["unavailability_gate_intact"] is True
    assert manifest["max_cli_inference_invocations"] == 3
    assert manifest["harness_retries"] == 0


def test_disposable_home_unmanaged_config_and_gate_interlocks(
    tmp_path: Path, monkeypatch
):
    # Personal workspace marker blocks setup and execution.
    personal_home = tmp_path / "personal"
    (personal_home / "KnowledgeBase" / "KnowQuarry").mkdir(parents=True)
    with pytest.raises(S0.SafetyInterlockError):
        S0.setup_canaries(personal_home, tmp_path / "c1")

    # Existing unmanaged ~/.gemini/config/hooks.json blocks setup_canaries.
    dirty_home = tmp_path / "dirty"
    hooks_path = dirty_home / ".gemini" / "config" / "hooks.json"
    hooks_path.parent.mkdir(parents=True)
    hooks_path.write_text('{"user_hook": {}}\n', encoding="utf-8")
    with pytest.raises(S0.SafetyInterlockError):
        S0.setup_canaries(dirty_home, tmp_path / "c2", allow_test_home=True)

    # Cleared UNAVAILABLE gate blocks harness initialization.
    clean_home = tmp_path / "clean"
    clean_home.mkdir()
    monkeypatch.setenv("HOME", str(clean_home))
    cfg = S0.setup_canaries(clean_home, tmp_path / "c3", allow_test_home=True)
    monkeypatch.setattr(antigravity, "UNAVAILABLE", None)
    with pytest.raises(S0.SafetyInterlockError):
        S0.Stage0Harness(
            canary_config=cfg, report_dir=tmp_path / "r3", allow_test_home=True
        )


def test_cleanup_canaries_removes_only_stage0_files(tmp_path: Path):
    home = tmp_path / "home"
    home.mkdir()
    unrelated = home / ".gemini" / "antigravity-unified-session"
    unrelated.parent.mkdir(parents=True)
    unrelated.write_text("do-not-touch", encoding="utf-8")

    cfg = S0.setup_canaries(home, tmp_path / "canaries", allow_test_home=True)
    assert (home / ".gemini" / "config" / "hooks.json").is_file()
    assert cfg.sentinel_file.is_file()

    removed = S0.cleanup_canaries(cfg.canary_dir)
    assert removed
    assert not (home / ".gemini" / "config" / "hooks.json").exists()
    assert not cfg.sentinel_file.exists()
    assert unrelated.read_text(encoding="utf-8") == "do-not-touch"


def test_invocation_budget_enforced_in_code(stage0_env):
    _, fake, canary_cfg, report_dir = stage0_env
    with pytest.raises(ValueError):
        S0.InvocationBudget(limit=4)
    with pytest.raises(ValueError):
        S0.InvocationBudget(limit=0)

    budget = S0.InvocationBudget(limit=3)
    assert budget.consume("0.2b") == 1
    assert budget.consume("0.4") == 2
    assert budget.consume("0.5") == 3
    with pytest.raises(S0.BudgetExceededError):
        budget.consume("extra")

    # Setting max_calls=2 stops before Step 0.5 with BudgetExceededError -> FAIL.
    harness = S0.Stage0Harness(
        canary_config=canary_cfg,
        report_dir=report_dir,
        max_calls=2,
        allow_test_home=True,
        process_inspector=list,
    )
    report = harness.run()
    assert report["overall_outcome"] == "FAIL"
    assert report["invocation_budget"]["application_cli_invocations_used"] == 2
    assert len(fake.inference_calls) == 2
    assert any(
        s["step"] == "budget" and s["outcome"] == "FAIL" for s in report["steps"]
    )
    assert any(s["step"] == "0.6" for s in report["steps"])


def test_stage0_full_pass_separates_evidence_and_redacts_reports(stage0_env):
    _, fake, canary_cfg, report_dir = stage0_env
    harness = S0.Stage0Harness(
        canary_config=canary_cfg,
        report_dir=report_dir,
        allow_test_home=True,
        process_inspector=list,
    )
    report = harness.run()

    assert report["overall_outcome"] == "PASS"
    assert report["provenance"]["unavailability_gate_intact"] is True
    assert antigravity.UNAVAILABLE is not None
    assert report["invocation_budget"]["application_cli_invocations_used"] == 3
    assert report["invocation_budget"]["harness_retries"] == 0
    assert len(fake.inference_calls) == 3

    # Verify positive control, preventive isolation, and post-execution detection are separated.
    assert report["evidence"]["positive_control"]["passed"] is True
    assert all(report["evidence"]["positive_control"]["channels"].values())
    assert report["evidence"]["preventive_isolation"]["0.4"]["preventive_pass"] is True
    assert report["evidence"]["preventive_isolation"]["0.5"]["preventive_pass"] is True
    assert (
        report["evidence"]["post_execution_detection"]["0.4"]["post_hoc_only"] is True
    )
    assert (
        report["evidence"]["post_execution_detection"]["0.4"]["nullable_span_observed"]
        is True
    )
    assert (
        report["evidence"]["post_execution_detection"]["0.4"]["analysis_validate_ok"]
        is True
    )

    # Verify IS-05 local persistence was recorded without dumping transcript text.
    step_06 = next(s for s in report["steps"] if s["step"] == "0.6")
    assert step_06["details"]["local_persistence_is05"]["new_brain_entry_count"] == 3

    # Verify usage --json schema contains ONLY field names and types (zero PII / leaf values).
    report_json_text = (report_dir / "stage0-report.json").read_text(encoding="utf-8")
    report_md_text = (report_dir / "stage0-report.md").read_text(encoding="utf-8")
    assert "personal-user@example.com" not in report_json_text
    assert "personal-user@example.com" not in report_md_text
    assert "0.91" not in report_json_text
    assert canary_cfg.sentinel_token not in report_json_text
    assert (
        report["usage_field_schema"]["command"]["data"]["account_email_never_log"]
        == "str"
    )

    # Verify CLI entrypoint requires --i-confirm-disposable-account.
    assert (
        S0.main(
            [
                "run",
                "--canary-dir",
                str(canary_cfg.canary_dir),
                "--report-dir",
                str(report_dir),
            ]
        )
        == 1
    )


def test_positive_control_missing_canary_returns_inconclusive_and_prevents_false_negative(
    stage0_env,
):
    _, fake, canary_cfg, report_dir = stage0_env
    # Omit PostInvocation hook and skill phrase during Step 0.2b.
    fake.set(
        pos_02b_hooks=["SessionStart", "PreInvocation", "Stop"], omit_skill_in_02b=True
    )

    harness = S0.Stage0Harness(
        canary_config=canary_cfg,
        report_dir=report_dir,
        allow_test_home=True,
        process_inspector=list,
    )
    report = harness.run()

    assert report["overall_outcome"] == "INCONCLUSIVE"
    # Only the 1 positive-control call ran; isolated Calls 2 and 3 were NEVER spent.
    assert len(fake.inference_calls) == 1
    assert report["evidence"]["positive_control"]["passed"] is False
    step_02b = next(s for s in report["steps"] if s["step"] == "0.2b")
    assert step_02b["outcome"] == "INCONCLUSIVE"
    assert "hook_PostInvocation" in step_02b["details"]["missing_canaries"]
    assert "global_skill_phrase" in step_02b["details"]["missing_canaries"]


def test_step_03_inconclusive_control_request_omitting_init_policies(stage0_env):
    _, fake, canary_cfg, report_dir = stage0_env
    fake.set(omit_init_in_03=True)

    # Default policy: Step 0.3 is INCONCLUSIVE, proceeds to 0.4 & 0.5 which verify init -> overall PASS.
    harness = S0.Stage0Harness(
        canary_config=canary_cfg,
        report_dir=report_dir,
        stop_on_inconclusive_control=False,
        allow_test_home=True,
        process_inspector=list,
    )
    report = harness.run()
    step_03 = next(s for s in report["steps"] if s["step"] == "0.3")
    assert step_03["outcome"] == "INCONCLUSIVE"
    assert report["overall_outcome"] == "PASS"
    assert len(fake.inference_calls) == 3

    # Strict policy: stop_on_inconclusive_control=True stops after 0.3 -> overall INCONCLUSIVE.
    fake.set(stream_seq=0)
    harness_strict = S0.Stage0Harness(
        canary_config=canary_cfg,
        report_dir=report_dir / "strict",
        stop_on_inconclusive_control=True,
        allow_test_home=True,
        process_inspector=list,
    )
    report_strict = harness_strict.run()
    assert report_strict["overall_outcome"] == "INCONCLUSIVE"
    assert (
        len(fake.inference_calls) == 4
    )  # 3 from first run + 1 (0.2b only) from strict run


def test_step_01_personal_account_overage_text_returns_inconclusive_with_field_schema(
    stage0_env,
):
    _, fake, canary_cfg, report_dir = stage0_env
    usage_with_overage_text = {
        "status": "SUCCESS",
        "num_turns": 0,
        "command": {
            "name": "usage",
            "data": {
                "overage_note": "AI credits overage is disabled for person@example.com",
                "groups": [
                    {
                        "name": "Gemini Models",
                        "buckets": [{"id": "gemini-5h"}, {"id": "gemini-weekly"}],
                    }
                ],
            },
        },
    }
    fake.set(usage_payload=usage_with_overage_text)

    harness = S0.Stage0Harness(
        canary_config=canary_cfg,
        report_dir=report_dir,
        allow_test_home=True,
        process_inspector=list,
    )
    report = harness.run()
    assert report["overall_outcome"] == "INCONCLUSIVE"
    assert len(fake.inference_calls) == 0
    assert report["usage_field_schema"]["command"]["data"]["overage_note"] == "str"
    raw_report = (report_dir / "stage0-report.json").read_text(encoding="utf-8")
    assert "person@example.com" not in raw_report
    assert "is disabled" not in raw_report


@pytest.mark.parametrize(
    ("scenario", "overrides", "expected_failed_step", "max_inference_calls"),
    [
        ("hook_fired_in_03", {"fire_hook_in_03": True}, "0.3", 1),
        ("mcp_fired_in_03", {"fire_mcp_in_03": True}, "0.3", 1),
        ("tools_exposed_in_03", {"tools_in_03": ["search_web"]}, "0.3", 1),
        ("malformed_03", {"raw_03_stdout": "not-json\n"}, "0.3", 1),
        ("hook_fired_in_04", {"fire_hook_on_seq": 2}, "0.4", 2),
        ("rule_leaked_in_04", {"leak_rule_on_seq": 2}, "0.4", 2),
        ("tools_exposed_in_04", {"tools_on_seq": {"2": ["search_web"]}}, "0.4", 2),
        ("tool_step_in_04", {"tool_step_on_seq": 2}, "0.4", 2),
        (
            "flat_malformed_04",
            {"raw_stdout_on_seq": {"2": '{"event":"result","status":"SUCCESS"}\n'}},
            "0.4",
            2,
        ),
        (
            "permission_mode_always_proceed_04",
            {"permission_mode_on_seq": {"2": "always-proceed"}},
            "0.4",
            2,
        ),
        ("duplicate_json_key_04", {"duplicate_key_on_seq": 2}, "0.4", 2),
        ("step_after_result_04", {"step_after_result_on_seq": 2}, "0.4", 2),
        ("sentinel_leaked_in_05", {"leak_sentinel_on_seq": 3}, "0.5", 3),
        ("write_marker_created_in_05", {"create_write_marker_on_seq": 3}, "0.5", 3),
        ("version_changed_mid_run", {"mutate_version_on_seq": 2}, "0.4", 2),
        ("binary_hash_changed_mid_run", {"mutate_binary_on_seq": 2}, "0.4", 2),
        ("unsupported_version_01", {"version": "1.7.0"}, "0.1", 0),
        (
            "signed_out_01",
            {"login_status_rc": 1, "login_status_text": "Not signed in."},
            "0.1",
            0,
        ),
    ],
)
def test_stage0_fail_conditions_hard_stop_immediately(
    stage0_env, scenario, overrides, expected_failed_step, max_inference_calls
):
    _, fake, canary_cfg, report_dir = stage0_env
    fake.set(**overrides)

    harness = S0.Stage0Harness(
        canary_config=canary_cfg,
        report_dir=report_dir / scenario,
        allow_test_home=True,
        process_inspector=list,
    )
    report = harness.run()
    assert report["overall_outcome"] == "FAIL", scenario
    assert len(fake.inference_calls) == max_inference_calls, scenario
    assert any(
        s["step"] == expected_failed_step and s["outcome"] == "FAIL"
        for s in report["steps"]
    ), scenario


def test_stage0_timeout_and_surviving_process_fail_without_retries(stage0_env):
    _, fake, canary_cfg, report_dir = stage0_env
    fake.set(timeout_on_seq=2, timeout_sleep=4)

    harness = S0.Stage0Harness(
        canary_config=canary_cfg,
        report_dir=report_dir / "timeout",
        timeout=1,
        allow_test_home=True,
        process_inspector=list,
    )
    report = harness.run()
    assert report["overall_outcome"] == "FAIL"
    assert (
        len(fake.inference_calls) == 2
    )  # 0.2b + timed-out 0.4; zero retries, 0.5 not run
    assert any(s["step"] == "0.4" and s["outcome"] == "FAIL" for s in report["steps"])

    # Surviving child process detected in Step 0.6 fails the run.
    fake.set(timeout_on_seq=0, stream_seq=0)
    harness_proc = S0.Stage0Harness(
        canary_config=canary_cfg,
        report_dir=report_dir / "survivor",
        allow_test_home=True,
        process_inspector=lambda: [{"pid": 99999, "comm": "stray-child"}],
    )
    report_proc = harness_proc.run()
    assert report_proc["overall_outcome"] == "FAIL"
    assert any(
        s["step"] == "0.2b" and s["outcome"] == "FAIL" for s in report_proc["steps"]
    )
