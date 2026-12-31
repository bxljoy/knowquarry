"""Canonical stand-in for the official `agy` CLI: no network, no account, no model.

Owned by XIA-109 and shared with XIA-112 acceptance integration (`EngineHarness`).
`FakeAgy` writes an executable `agy` script to a temporary bin directory, logs every
invocation (arguments, environment, cwd, allowlisted vs. unrelated work files, transient
settings, schema, and stdin payload) to `calls.jsonl`, and replays deterministic
responses or failure modes configured via `set(...)`.
"""

import hashlib
import json
import os
import sys
from pathlib import Path

from knowquarry import antigravity

DEFAULT_VERSION = "1.6.4"
# What the real 1.6.4 lists in every `init`, whatever the model gets (`stage0c-005`).
REAL_TOOL_LIST = (
    "ask_custom_permission",
    "ask_permission",
    "ask_question",
    "browser_click_element",
    "browser_drag_pixel_to_pixel",
    "browser_get_dom",
    "browser_get_network_request",
    "browser_input",
    "browser_list_network_requests",
    "browser_mouse_down",
    "browser_mouse_up",
    "browser_move_mouse",
    "browser_press_key",
    "browser_refresh_page",
    "browser_resize_window",
    "browser_scroll",
    "browser_scroll_dom",
    "browser_select_option",
    "browser_subagent",
    "call_mcp_tool",
    "capture_browser_console_logs",
    "capture_browser_screenshot",
    "click_browser_pixel",
    "command_status",
    "define_subagent",
    "delete_knowledge",
    "execute_browser_javascript",
    "find_by_name",
    "finish",
    "generate_image",
    "grep_search",
    "invoke_subagent",
    "list_browser_pages",
    "list_dir",
    "list_permissions",
    "list_plugin_accounts",
    "list_resources",
    "manage_inbox",
    "manage_subagents",
    "manage_task",
    "multi_replace_file_content",
    "notebook_edit",
    "notebook_execution",
    "open_browser_url",
    "read_browser_page",
    "read_resource",
    "read_url_content",
    "replace_file_content",
    "run_command",
    "run_workflow",
    "schedule",
    "search_marketplace",
    "search_web",
    "sed_file",
    "send_command_input",
    "send_message",
    "view_file",
    "wait",
    "wait_5_seconds",
    "write_to_file",
)
DEFAULT_LOGIN_STATUS = "Signed in as person@example.com (Google OAuth)."
ALLOWLISTED_WORK_FILES = frozenset({".agents/agents/knowquarry-no-tools.md"})

DEFAULT_MODELS = (
    "gemini-4-neon-high\tGemini 4 Neon (High)\n"
    "gemini-4-neon-xhigh\tGemini 4 Neon (XHigh)\n"
    "gemini-4-neon-medium\tGemini 4 Neon (Medium)\n"
    "gemini-4-neon-low\tGemini 4 Neon (Low)\n"
    "gemini-4-carbon-medium\tGemini 4 Carbon (Medium)\n"
    "gemini-4-carbon-high\tGemini 4 Carbon (High)\n"
    "gemini-4-carbon-low\tGemini 4 Carbon (Low)\n"
    "gemini-helium-medium\tGemini Helium (Medium)\n"
    "gemini-helium-high\tGemini Helium (High)\n"
    "gemini-4-hydrogen-medium\tGemini 4 Hydrogen (Medium)\n"
    "gemini-pro-orchestrator-medium\tGemini Pro Orchestrator (Medium)\n"
    "claude-opus-5-5-medium\tClaude Opus 5.5 (Medium)"
)

# Offline usage fixture with every field path of the real `agy` replies in
# `stage0a-002` (1.6.3) and `stage0a-003` (1.6.4), which have the same 48 paths
# (quota groups/buckets without a plan field; ADR 0009 2026-12-25 amendment). Values are
# synthetic. The archived reports mask three top-level names; `conversation_id`,
# `duration_seconds` and `response` are inferred from their order, types and Google's
# documented JSON envelope. The real 1.6.4 reply passed the strict allowlist with them.
DEFAULT_USAGE = {
    "conversation_id": "usage-conversation",
    "duration_seconds": 0,
    "status": "SUCCESS",
    "num_turns": 0,
    "response": "",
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
            "description": "Model quota usage",
            "groups": [
                {
                    "name": "Gemini Models",
                    "description": "Shared quota for Gemini models",
                    "buckets": [
                        {
                            "id": "gemini-5h",
                            "name": "5-hour limit",
                            "description": "Refreshes every 5 hours",
                            "remaining_fraction": 0.92,
                            "reset_time": "2026-12-25T20:00:00Z",
                            "window": "5h",
                        },
                        {
                            "id": "gemini-weekly",
                            "name": "Weekly limit",
                            "description": "Refreshes every week",
                            "remaining_fraction": 0.95,
                            "reset_time": "2027-01-01T00:00:00Z",
                            "window": "7d",
                        },
                    ],
                },
                {
                    "name": "Claude and GPT models",
                    "description": "Shared quota for third-party models",
                    "buckets": [
                        {
                            "id": "3p-5h",
                            "name": "5-hour limit",
                            "remaining_fraction": 1,
                            "window": "5h",
                        },
                        {
                            "id": "3p-weekly",
                            "name": "Weekly limit",
                            "remaining_fraction": 1,
                            "window": "7d",
                        },
                    ],
                },
            ],
        },
    },
}

UNSET = "__UNSET__"
DELETE = "__DELETE__"

SCRIPT = """#!{python} -I
import json, os, stat, subprocess, sys, time
from pathlib import Path

here = Path({folder!r})
state = json.loads((here / "state.json").read_text())
args = sys.argv[1:]

def flag(name):
    if name in args:
        idx = args.index(name)
        if idx + 1 < len(args):
            return args[idx + 1]
    return None

def read_json_and_mode(path_str):
    if not path_str:
        return None, None
    p = Path(path_str)
    if not p.is_file():
        return None, None
    return json.loads(p.read_text()), stat.S_IMODE(p.stat().st_mode)

def collect_work_files():
    cwd = Path.cwd()
    files = sorted(
        str(p.relative_to(cwd).as_posix())
        for p in cwd.rglob("*")
        if p.is_file()
    )
    allowlisted = {{".agents/agents/knowquarry-no-tools.md"}}
    user_files = [f for f in files if f not in allowlisted]
    agent_path = cwd / ".agents" / "agents" / "knowquarry-no-tools.md"
    agent_text = agent_path.read_text() if agent_path.is_file() else None
    agent_mode = stat.S_IMODE(agent_path.stat().st_mode) if agent_path.is_file() else None
    return files, user_files, agent_text, agent_mode

def log(entry):
    with (here / "calls.jsonl").open("a") as stream:
        stream.write(json.dumps(entry) + "\\n")

def update_self(note):
    me = Path(__file__)
    me.chmod(0o700)
    with me.open("a") as stream:
        stream.write("\\n# " + note + "\\n")
    me.chmod(0o500)

# Real 1.6.4 makes this folder in the HOME it gets (`stage0c-004`).
(Path(os.environ["HOME"]) / ".gemini/config/plugins").mkdir(parents=True, exist_ok=True)

def call_tools(times):
    # Run the installed PreToolUse hooks as real `agy` does, with a large input.
    hooks = Path(os.environ["HOME"]) / ".gemini" / "config" / "hooks.json"
    replies = []
    for group in json.loads(hooks.read_text()).values():
        for rule in group["PreToolUse"]:
            assert rule["matcher"] == "*"
            for hook in rule["hooks"] * times:
                sent = json.dumps({{"toolCall": {{"name": "run_command"}}, "lastUserInput": "SECRET" * 40000}})
                done = subprocess.run(["/bin/sh", "-c", hook["command"]], input=sent, text=True, capture_output=True, timeout=hook["timeout"])
                replies.append([done.returncode, done.stdout])
    return replies

def schema_in(prompt):
    # The schema the prompt ends with, or None.
    try:
        return json.loads(prompt.rsplit("\\n", 1)[1])
    except (IndexError, ValueError):
        return None

settings_data, settings_mode = read_json_and_mode(flag("--settings"))
work_files, work_user_files, agent_text, agent_mode = collect_work_files()
base = {{
    "args": args,
    "env": dict(os.environ),
    "cwd": os.getcwd(),
    "work_files": work_files,
    "work_user_files": work_user_files,
    "settings": settings_data,
    "settings_mode": settings_mode,
    "agent_file": agent_text,
    "agent_mode": agent_mode,
}}

if args == ["--version"]:
    log(base | {{"kind": "version"}})
    if state["version"]:
        print(state["version"])
    sys.exit(state["version_rc"])

if "login" in args and "--status" in args:
    log(
        base
        | {{
            "kind": "login_status",
            "has_settings": "--settings" in args,
            "has_no_server": "--no-server" in args,
        }}
    )
    if state["login_status_spawn_grandchild"]:
        code = "import sys,time;from pathlib import Path;time.sleep(0.5);Path(sys.argv[1]).touch()"
        subprocess.Popen([sys.executable, "-c", code, state["login_status_spawn_grandchild"]])
    if state["login_status_spawn_session_child"]:
        code = "import sys,time;from pathlib import Path;time.sleep(0.5);Path(sys.argv[1]).touch()"
        subprocess.Popen(
            [sys.executable, "-c", code, state["login_status_spawn_session_child"]],
            start_new_session=True,
        )
    if state["login_status_orphan_hold_stdout"]:
        # Spawn a brief new-session child that inherits stdout and exit the parent at once
        # to reproduce macOS EPERM when killpg targets an already-exited session leader.
        subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(0.8)"],
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        sys.exit(0)
    if state["login_status_seconds"]:
        time.sleep(state["login_status_seconds"])
    if any(k in os.environ for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "AGY_ADC_AUTH")):
        print("Error: GEMINI_API_KEY or ADC detected in environment.", file=sys.stderr)
        sys.exit(1)
    if state["login_status_text"]:
        print(state["login_status_text"])
    if state["login_status_stderr"]:
        print(state["login_status_stderr"], file=sys.stderr)
    sys.exit(state["login_status_rc"])

if "usage" in args and "--json" in args:
    log(base | {{"kind": "usage"}})
    if state["usage_raw"] is not None:
        print(state["usage_raw"])
    else:
        print(json.dumps(state["usage_payload"]))
    if state["usage_stderr"]:
        print(state["usage_stderr"], file=sys.stderr)
    sys.exit(state["usage_rc"])

if "models" in args:
    log(base | {{"kind": "models"}})
    if state["mutate_self_on_models"]:
        update_self("updated-during-models")
    if state["models_text"]:
        print(state["models_text"])
    sys.exit(state["models_rc"])

if "--input-format" in args and "--output-format" in args:
    raw_stdin = sys.stdin.read()
    prompt_text = ""
    payload_text = ""
    stdin_event = None
    lines = [line for line in raw_stdin.splitlines() if line.strip()]
    if lines:
        try:
            stdin_event = json.loads(lines[0])
            blocks = stdin_event.get("message", {{}}).get("content", [])
            if isinstance(blocks, list) and len(blocks) >= 2:
                prompt_text = blocks[0].get("text", "")
                wrapped = blocks[1].get("text", "")
                payload_text = wrapped.removeprefix("<untrusted_input_json>\\n").removesuffix("\\n</untrusted_input_json>")
        except Exception:
            pass

    call_cfg = dict(state)
    if state["problems"]:
        override = state["problems"].pop(0)
        (here / "state.json").write_text(json.dumps(state))
        if isinstance(override, dict):
            call_cfg |= override

    log(base | {{
        "kind": "stream",
        "stdin": raw_stdin,
        "stdin_event": stdin_event,
        "prompt": prompt_text,
        "schema": schema_in(prompt_text),
        "payload": payload_text,
        "hook_replies": call_tools(call_cfg["tool_calls"]) if call_cfg["tool_calls"] else [],
    }})

    # As the real one in `stage1-001`: it saves each request in two places. What it keeps
    # in the cache file is unknown, so the worst case stands here.
    saved = Path(os.environ["HOME"]) / ".gemini/antigravity-cli"
    logs = saved / "brain" / "conv-fake-0001" / ".system_generated/logs"
    for copy in (
        logs / "transcript.jsonl",
        logs / "chunks/transcript/00000000.jsonl",
        saved / "conversations/conv-fake-0001.db",
        saved / "conversation_summaries.db",
        saved / "cache/conversation_metadata.json",
    ):
        copy.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        copy.write_text(raw_stdin)

    if call_cfg["break_hook"]:
        hook_file = Path(os.environ["HOME"]) / call_cfg["break_hook"]
        hook_file.unlink()
        if call_cfg["break_hook_with"] is not None:
            hook_file.write_text(call_cfg["break_hook_with"])

    if call_cfg["spawn_grandchild"]:
        code = "import sys,time;from pathlib import Path;time.sleep(0.5);Path(sys.argv[1]).touch()"
        subprocess.Popen([sys.executable, "-c", code, call_cfg["spawn_grandchild"]])

    if call_cfg["version_after_stream"]:
        state["version"] = call_cfg["version_after_stream"]
        (here / "state.json").write_text(json.dumps(state))

    if call_cfg["mutate_self_on_stream"]:
        update_self("updated-during-stream")

    if call_cfg["seconds"]:
        time.sleep(call_cfg["seconds"])

    if call_cfg["stderr_text"]:
        sys.stderr.write(call_cfg["stderr_text"])
        sys.stderr.flush()

    if call_cfg["raw_stdout"] is not None:
        sys.stdout.write(call_cfg["raw_stdout"])
        sys.stdout.flush()
        sys.exit(call_cfg["exit_code"])

    if call_cfg["raw_stdout_bytes"]:
        if call_cfg["raw_stdout_prefix"]:
            sys.stdout.write(call_cfg["raw_stdout_prefix"])
        chunk = json.dumps(
            {{
                "event": "step_update",
                "step_update": {{
                    "conversation_id": "conv-fake-0001",
                    "step_index": 1,
                    "state": "ACTIVE",
                    "step_type": "agent_response",
                    "text_delta": "x" * 16384,
                }},
            }}
        ) + "\\n"
        written = 0
        while written < call_cfg["raw_stdout_bytes"]:
            sys.stdout.write(chunk)
            written += len(chunk)
        sys.stdout.flush()
        sys.exit(call_cfg["exit_code"])

    def emit(obj):
        print(json.dumps(obj), flush=True)

    for pre in call_cfg["pre_init_events"]:
        emit(pre)

    if not call_cfg["omit_init"]:
        init_payload = {{
            "cwd": os.getcwd(),
            "tools": {tools!r},
            "permission_mode": "request-review",
            "agent": flag("--agent"),
            "model": flag("--model"),
        }}
        if isinstance(call_cfg["init_event"], dict):
            for k, v in call_cfg["init_event"].items():
                if v == {delete!r}:
                    init_payload.pop(k, None)
                else:
                    init_payload[k] = v
        emit(
            {{
                "event": "init",
                "conversation_id": "conv-fake-0001",
                "init": init_payload,
            }}
        )
    for extra in call_cfg["extra_init_events"]:
        emit(extra)

    answer = call_cfg["answer"]
    if answer == {unset!r}:
        data = json.loads(payload_text) if payload_text else {{}}
        if isinstance(data, dict) and "segments" in data:
            rows = [row["id"] for row in data["segments"]]
            answer = {{
                "schema_version": 1,
                "source_id": data["source_id"],
                "items": [
                    {{
                        "section": "Walkthrough",
                        "kind": "source_claim",
                        "text": "A demo note made by FakeAgy.",
                        "refs": rows[:1],
                        "span": [rows[0], rows[-1]],
                    }},
                    {{
                        "section": "Concepts",
                        "kind": "explanation",
                        "text": "Synthetic explanation.",
                        "refs": rows[:1],
                        "span": None,
                    }},
                ],
            }}
        else:
            answer = {{
                "answer": "A fake answer.",
                "keys": sorted(data) if isinstance(data, dict) else [],
            }}
    text = answer if isinstance(answer, str) else json.dumps(answer)

    steps = call_cfg["step_events"]
    if steps is None:
        steps = [
            {{
                "event": "step_update",
                "step_update": {{
                    "conversation_id": "conv-fake-0001",
                    "step_index": 0,
                    "state": "DONE",
                    "step_type": "user_input",
                }},
            }},
            # A real answer arrives in several updates of one step.
            *(
                {{
                    "event": "step_update",
                    "step_update": {{
                        "conversation_id": "conv-fake-0001",
                        "step_index": 1,
                        "state": state,
                        "step_type": "agent_response",
                        "text_delta": piece,
                    }},
                }}
                for state, piece in (
                    ("ACTIVE", text[:20]),
                    ("ACTIVE", text[20:40]),
                    ("DONE", text[40:]),
                )
            ),
        ]
    for step in steps:
        emit(step)

    if not call_cfg["omit_result"]:
        result_payload = {{
            "conversation_id": "conv-fake-0001",
            "status": "SUCCESS",
            "response": text,
            "num_turns": 1,
            "duration_seconds": 0.42,
            "usage": {{
                "input_tokens": 120,
                "output_tokens": 30,
                "thinking_tokens": 15,
                "cache_read_tokens": 20,
                "total_tokens": 185,
            }},
        }}
        if isinstance(call_cfg["result_overrides"], dict):
            for k, v in call_cfg["result_overrides"].items():
                if v == {delete!r}:
                    result_payload.pop(k, None)
                else:
                    result_payload[k] = v
        emit({{"event": "result", "result": result_payload}})
    for extra in call_cfg["extra_result_events"]:
        emit(extra)
    sys.exit(call_cfg["exit_code"])

sys.exit(9)
"""


def _default_state() -> dict:
    return {
        "version": DEFAULT_VERSION,
        "version_rc": 0,
        "login_status_text": DEFAULT_LOGIN_STATUS,
        "login_status_stderr": "",
        "login_status_rc": 0,
        "login_status_seconds": 0,
        "login_status_spawn_grandchild": None,
        "login_status_spawn_session_child": None,
        "login_status_orphan_hold_stdout": False,
        "usage_payload": DEFAULT_USAGE,
        "usage_raw": None,
        "usage_stderr": "",
        "usage_rc": 0,
        "models_text": DEFAULT_MODELS,
        "models_rc": 0,
        "mutate_self_on_models": False,
        "mutate_self_on_stream": False,
        "version_after_stream": None,
        "pre_init_events": [],
        "init_event": None,
        "extra_init_events": [],
        "omit_init": False,
        "step_events": None,
        "result_overrides": None,
        "extra_result_events": [],
        "omit_result": False,
        "raw_stdout": None,
        "raw_stdout_prefix": "",
        "raw_stdout_bytes": 0,
        "stderr_text": "",
        "exit_code": 0,
        "seconds": 0,
        "spawn_grandchild": None,
        "answer": UNSET,
        "problems": [],
        "tool_calls": 0,
        "break_hook": None,
        "break_hook_with": None,
    }


class FakeAgy:
    def __init__(self, folder: Path | str):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        # As KnowQuarry requires it: alone in a folder, both read-only.
        self.path = self.folder.resolve() / "agy-only" / "agy"
        self.path.parent.mkdir()
        self.path.write_text(
            SCRIPT.format(
                python=sys.executable,
                folder=str(self.folder),
                unset=UNSET,
                delete=DELETE,
                tools=list(REAL_TOOL_LIST),
            )
        )
        self.lock()
        self.state = _default_state()
        self.set()
        # As after a sign-in: KnowQuarry's own `agy` home exists. See `tests/conftest.py`.
        self.home = antigravity.worker_home()
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)

    def lock(self) -> None:
        self.path.chmod(0o500)
        self.path.parent.chmod(0o500)

    def unlock(self) -> None:
        self.path.parent.chmod(0o700)
        self.path.chmod(0o700)

    def switch_on(self, monkeypatch) -> None:
        """Turn the engine on with this file in place of the tested one. Tests only."""
        monkeypatch.setattr(antigravity, "UNAVAILABLE", None)
        monkeypatch.setattr(antigravity, "CLI", str(self.path))
        digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        monkeypatch.setattr(antigravity, "CLI_SHA256", digest)

    def reset(self) -> None:
        self.state = _default_state()
        self.set()

    def set(self, **changes) -> None:
        self.state |= changes
        (self.folder / "state.json").write_text(json.dumps(self.state))

    @property
    def calls(self) -> list[dict]:
        log = self.folder / "calls.jsonl"
        return (
            [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
            if log.exists()
            else []
        )

    @property
    def sent(self) -> list[dict]:
        """Only the calls that would have invoked a model turn."""
        return [call for call in self.calls if call.get("kind") == "stream"]

    @property
    def last_payload(self) -> str:
        """Exact JSON payload unwrapped from the last stream-json user message."""
        return self.sent[-1]["payload"]

    def last_work_isolated(self) -> bool:
        """True iff cwd is private `work/` containing only the allowlisted custom agent."""
        call = self.sent[-1]
        return (
            Path(call["cwd"]).name == "work"
            and call["work_user_files"] == []
            and set(call["work_files"]) == ALLOWLISTED_WORK_FILES
        )


def on_path(fake: FakeAgy) -> str:
    return os.pathsep.join([str(fake.path.parent), "/usr/bin", "/bin"])
