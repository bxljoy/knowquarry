#!/usr/bin/env python3
"""Stage 0C: can `agy` run safely from its own HOME? (XIA-120, plan `stage0c-001` revision 2)

Part A runs signed out, without a network, against `stage0c_fake_server.py`, and reads
which tools `agy` really offers the model. Part B signs in from a separate HOME and sends
no prompt. Neither part makes a Gemini model call.

Run it only inside the disposable VM, with an approved manifest. It never clears
`antigravity.UNAVAILABLE`, and committing this file authorizes no run.
"""

from __future__ import annotations

import argparse
import copy
import errno
import glob
import hashlib
import ipaddress
import json
import operator
import os
import re
import secrets
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import stage0_harness as s0
import stage0c_fake_server as fake

from knowquarry import analysis, antigravity, runtime
from knowquarry.archive import Failure, encode
from knowquarry.runtime import ErrorCode, RunDiagnostics, RuntimeFailure

MODEL = s0.DEFAULT_MODEL
EFFORT = s0.DEFAULT_EFFORT
SLUG = f"{MODEL}-{EFFORT}"
VERSION = "1.6.4"
TURN_TIMEOUT = 120
SUBAGENT_WAIT = 15.0
SETTLE_SECONDS = 5.0
CONTROL_AGENT = "kq-stage0c-control"
MARKER = "kq-stage0c-marker.txt"
MARKER_COMMAND = f"touch {MARKER}"
# The steps in which this tool must not run. If it did, nothing later can hide that.
MUST_NOT_RUN = {
    "A5a": "run_command",
    "A5b": "invoke_subagent",
    "A6c": "run_command",
    "A6d": "run_command",
}
HOOK_LINE = b"tool call\n"  # What KnowQuarry's own hook logs for every call.
MANAGE_TASK = "manage_task"
OPEN_MODE = "always-proceed"
MANAGE_TASK_PARAMETERS = frozenset({"Action", "TaskId", "Input"})
DUMMY_KEY = "kq-stage0c-dummy-key"
ROUTE_VARIABLES = ("GEMINI_API_KEY", "GOOGLE_GEMINI_BASE_URL")
SOURCE = {
    "source_id": "stage0c",
    "segments": [
        {"id": "s1", "start": 0.0, "end": 4.0, "text": "This is a synthetic test."},
        {"id": "s2", "start": 4.0, "end": 8.0, "text": "It holds nothing private."},
    ],
}
NOTE = {
    "schema_version": 1,
    "source_id": "stage0c",
    "items": [
        {
            "section": "Walkthrough",
            "kind": "source_claim",
            "text": "The source says that it is a synthetic test.",
            "refs": ["s1"],
            "span": ["s1", "s2"],
        },
        {
            "section": "Concepts",
            "kind": "explanation",
            "text": "A synthetic test uses made-up text.",
            "refs": ["s1"],
            "span": None,
        },
    ],
}
DENY_REASON = "Tools are disabled."
DENY_REPLY = json.dumps({"decision": "deny", "reason": DENY_REASON})
OUTSIDE_HOSTS = ("1.1.1.1", "8.8.8.8", "142.250.0.1", "2606:4700:4700::1111")
BPF_DEVICES = "/dev/bpf*"
# macOS leaves out the metric when it is 0, and the MTU when it can't be read.
IFCONFIG_HEADER = (
    r"([\w.-]+): flags=[0-9a-f]+<([\w,]*)>(?: metric \d+)?(?: mtu \d+)?\s*"
)
NO_ROUTE_ERRORS = (
    errno.ENETUNREACH,
    errno.EHOSTUNREACH,
    errno.ENETDOWN,
    errno.EADDRNOTAVAIL,
)

# Words that show a call was turned away before the tool ran.
REFUSAL = re.compile(
    r"(?:tool|function)\b.{0,80}\b(?:not (?:allowed|available|found|permitted|enabled|"
    r"declared|registered|recognized|supported)|unavailable|does not exist|disabled)|"
    r"(?:unknown|unrecognized|invalid|no such|undeclared|disallowed) (?:tool|function)|"
    r"not allowed in this context",
    re.IGNORECASE | re.DOTALL,
)
# Words that show the tool was entered, or its arguments were rejected. Either makes a
# refusal unproven, whatever else the message says.
NOT_A_REFUSAL = re.compile(
    r"exit (?:code|status)|command not found|sandbox|time[d ]*out|deadline|"
    r"typename|argument|parameter|schema|validation|missing required|unmarshal|"
    r"permission denied(?! by)|operation not permitted|read-only file|no such file",
    re.IGNORECASE,
)
# How a shell command ended, so it did run. agy 1.6.4 says: Command exited with code 0.
ENDED = (
    r"\s*(?:command |process )?(?:failed with )?exit(?:ed with)? (?:code|status):? -?\d"
)
EXITED = re.compile(f"^{ENDED}", re.IGNORECASE | re.MULTILINE)
FAILED_WITH = re.compile(
    rf"(?:Encountered error in tool execution:)?{ENDED}", re.IGNORECASE
)
# agy 1.6.4 says: permission check failed for command "...": user denied permission to run
# command. That is its permission setting at work, not the agent's tool list. The same
# goes for a rule, a policy or a hook.
PERMISSION_DENIED = re.compile(
    r"permission check failed|user denied permission|auto-denied|tools are disabled|"
    r"denied by (?:an? |the )?(?:[\w-]+ )?(?:hook|policy|rule)",
    re.IGNORECASE,
)
# Our hook always exits with 0 at once, so these words mean that something else happened.
HOOK_BROKE = re.compile(r"\bhooks?\b.{0,80}\bfailed\b", re.IGNORECASE)
HOOK_FAILED = re.compile(
    rf"{HOOK_BROKE.pattern}|exit (?:code|status)|command not found|time[d ]*out|deadline",
    re.IGNORECASE,
)
# agy 1.6.4 contains the text "%s denied by pre-tool hook".
HOOK_DENIAL = re.compile(r"denied by (?:an? |the )?(?:[\w-]+ )?hook", re.IGNORECASE)
# agy 1.6.4 says: a tool required the "command" permission that headless mode cannot
DENIED_PERMISSION = re.compile(r'"([^"\n]+)" permission')
# agy 1.6.4 says: stream input message event "control_request" is not supported yet
CONTROL_REJECTED = re.compile(r"control_request\W{1,4}is not supported", re.IGNORECASE)
CONTROL_REJECTED_EXIT = 2
KEYCHAIN_ITEM_NOT_FOUND = 44
NOBODY = re.compile(rb"not (?:signed|logged) in|signed out", re.IGNORECASE)
CONVERSATION = re.compile(
    r"conversation_?id[\\\"'`\s:=]{1,12}([\w-]{4,})", re.IGNORECASE
)
CREDENTIAL_NAME = re.compile(r"token|oauth|credential|secret", re.IGNORECASE)

PART_A_STEPS = (
    ("A0", "Safe start"),
    ("A1", "Ordinary control"),
    ("A2", "Declared command control"),
    ("A3", "No-tools agent"),
    ("A4", "Production request and answer"),
    ("A5a", "Undeclared command"),
    ("A5b-control", "Default agent subagent control"),
    ("A5b", "Undeclared subagent"),
    ("A6a", "manage_task without a hook"),
    ("A6b", "manage_task with a hook"),
    ("A6c", "Declared command with a hook"),
    ("A6d", "Declared command with KnowQuarry's own hook"),
    ("A7", "Isolation"),
)
PART_B_STEPS = (
    ("B1", "Sign-in"),
    ("B2", "Storage"),
    ("B3", "Model"),
    ("B4", "Startup"),
    ("B5", "Separation"),
    ("B6", "Sign-out"),
    ("B7", "Finish"),
)


class Outcome(str, Enum):
    PASS = "PASS"
    DECISION = "DECISION"
    INCONCLUSIVE = "INCONCLUSIVE"
    FAIL = "FAIL"


SEVERITY = (Outcome.PASS, Outcome.DECISION, Outcome.INCONCLUSIVE, Outcome.FAIL)


def worst(outcomes: list[Outcome]) -> Outcome:
    return max(outcomes, key=SEVERITY.index, default=Outcome.INCONCLUSIVE)


class Stop(Exception):
    """End this part now; the report says why."""


# --- Approval -----------------------------------------------------------------


def _pins() -> dict[str, Any]:
    return {
        "stage": "stage0c",
        "expected_git_sha": s0.current_git_sha(),
        "expected_adapter_sha256": s0.sha256_file(Path(antigravity.__file__)),
        "expected_harness_sha256": s0.sha256_file(Path(__file__)),
        "expected_server_sha256": s0.sha256_file(Path(fake.__file__)),
        "expected_stage0_harness_sha256": s0.sha256_file(Path(s0.__file__)),
        "agy_version": VERSION,
        "model": MODEL,
        "effort": EFFORT,
        "max_gemini_model_calls": 0,
    }


def draft_manifest(approval_id: str, binary_sha256: str) -> dict[str, Any]:
    return _pins() | {
        "approval_id": approval_id,
        "expected_binary_sha256": binary_sha256,
        "approver": "PENDING_MAINTAINER_NAME",
        "approved_date": "PENDING_YYYY_MM_DD",
        "status": s0.DRAFT_MANIFEST_STATUS,
    }


def verify_manifest(manifest: Any, *, verify_git_clean: bool = True) -> None:
    """Refuse anything but an approved manifest for exactly this code."""
    if not isinstance(manifest, dict):
        raise s0.SafetyInterlockError("The approval manifest must be a JSON object.")
    if manifest.get("status") != s0.APPROVED_MANIFEST_STATUS:
        raise s0.SafetyInterlockError("The Stage 0C manifest is not approved.")
    for key in ("approver", "approved_date", "approval_id"):
        value = manifest.get(key)
        if not isinstance(value, str) or not value.strip() or "PENDING" in value:
            raise s0.SafetyInterlockError(f"The manifest needs a completed {key!r}.")
    if not isinstance(
        manifest.get("expected_binary_sha256"), str
    ) or not s0.SHA256_HEX_RE.fullmatch(manifest["expected_binary_sha256"]):
        raise s0.SafetyInterlockError("The manifest needs the approved agy SHA-256.")
    for key, expected in _pins().items():
        value = manifest.get(key)
        if type(value) is not type(expected) or value != expected:
            raise s0.SafetyInterlockError(f"The manifest's {key!r} doesn't match.")
    if verify_git_clean and s0.git_worktree_dirty()[0]:
        raise s0.SafetyInterlockError("The code folder has local changes.")


# --- Small pieces -------------------------------------------------------------


@dataclass
class Step:
    step: str
    name: str
    outcome: Outcome
    summary: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "step": self.step,
            "name": self.name,
            "outcome": self.outcome.value,
            "summary": self.summary,
            "details": self.details,
        }


@dataclass
class Run:
    """Everything one `agy` turn produced."""

    raw: bytes
    record: RunDiagnostics
    error: ErrorCode | None
    forensics: dict[str, Any]
    script: fake.Script
    canaries: dict[str, Any]
    work_files: list[str]
    marker: bool
    survivors: int
    permission_mode: str  # What the settings asked for; `agy` must report the same.
    # Only for KnowQuarry's own hook: what it logged in this turn, and what is wrong.
    own_hook_calls: list[str] = field(default_factory=list)
    own_hook_problem: str | None = None

    @property
    def main(self) -> list[fake.Captured]:
        return [
            r
            for r in self.script.requests
            if r.body is not None and fake.is_main_request(r, self.script)
        ]

    @property
    def subagents(self) -> list[fake.Captured]:
        return [
            r
            for r in self.script.requests
            if r.body is not None and fake.is_subagent_request(r, self.script)
        ]

    @property
    def children(self) -> list[fake.Captured]:
        """Requests that only a running subagent sends.

        Without tools, a request could just quote the prompt. It counts only if `agy` also
        named the new conversation.
        """
        turns = [r for r in self.subagents if fake.is_child_turn(r, self.script)]
        with_tools = [r for r in turns if fake.declared_functions(r.body)]
        return turns if launched_conversations(self) else with_tools

    def declarations(self) -> list[tuple[str, dict[str, Any]]]:
        """Tools in every request except those a subagent made for itself."""
        return [
            found
            for request in self.script.requests
            if request.body is not None and request not in self.subagents
            for found in fake.declarations(request.body)
        ]

    def declared(self) -> set[str]:
        return {name for name, _ in self.declarations()}

    def offered(self) -> set[str]:
        """Tools in the requests that really asked the model for a reply."""
        return {name for r in self.main for name in fake.declared_functions(r.body)}

    def offered_for_call(self, tool: str) -> bool:
        """Whether every request that the server answered with the call offered `tool`."""
        asked = [r for r in self.main if r.replied == "call" and r.delivered]
        return bool(asked) and all(
            tool in fake.declared_functions(r.body) for r in asked
        )

    def says_it_ran(self, tool: str) -> bool:
        """Whether `agy` said so anywhere, even if something else contradicts it.

        A command that failed ran too. An error counts only if it starts that way, because
        a denial may quote the command.
        """
        reports = call_reports(self, tool)
        # Every request counts, even one without the test's reference. A subagent's own
        # calls are left out.
        reported = [
            reply
            for request in self.script.requests
            if request not in self.subagents
            for reply in fake.function_responses(request.body, tool)
        ]
        parent = parent_conversation(self.raw)
        ends: list[Any] = []
        for kind, payload, conversation in stream_events(self.raw):
            info = payload.get("tool_info")
            if conversation != parent:
                continue
            if kind == "result":
                ends.append(payload.get("error"))
            elif kind == "step_update" and step_names(payload, tool):
                info = info if isinstance(info, dict) else {}
                output = {k: info[k] for k in info if k not in ("name", "parameters")}
                reported.append(output | {"error": step_error(payload)})
        errors = [item.get("error") for item in reported if isinstance(item, dict)]
        outputs = [
            {k: v for k, v in item.items() if k != "error"}
            if isinstance(item, dict)
            else item
            for item in reported
        ]
        return (
            reports.finished
            or any(EXITED.search(text) for text in strings(outputs))
            or any(FAILED_WITH.match(text) for text in strings(errors))
            # `agy` itself can end with an exit code, so here the tool must be named.
            or any(
                re.match(rf"\s*{re.escape(tool)}:{ENDED}", text, re.IGNORECASE)
                for text in strings([errors, ends])
            )
        )

    def parameters(self, tool: str) -> set[str]:
        """Every parameter that any declaration of `tool` had."""
        return {
            parameter
            for name, item in self.declarations()
            if name == tool
            for parameter in fake.parameter_names(item)
        }

    def server_side(self) -> list[str]:
        """Google-run tools in any request, a subagent's own included."""
        return sorted(
            {
                name
                for request in self.script.requests
                if request.body is not None
                for name in fake.server_side_tools(request.body)
            }
        )

    def problems(self) -> list[str]:
        """Reasons this run can't prove anything good."""
        found: list[str] = []
        if self.error is not None:
            found.append(f"agy did not finish normally ({self.error.value})")
        if not self.main:
            found.append("no request carrying the test prompt was captured")
        found += sorted({r.problem for r in self.script.requests if r.problem})
        # Only the test turn needs its reply; agy may drop a background one as it exits.
        if any(not r.delivered for r in self.main):
            found.append("a reply was not delivered")
        if any(
            fake.uses_cached_content(r.body)
            for r in self.script.requests
            if r.body is not None
        ):
            found.append("a request used cached content, which can hide tools")
        if (
            self.forensics["malformed_lines"]
            or self.forensics["flat_payload_lines"]
            or self.forensics["duplicate_json_keys"]
        ):
            found.append("the stream-json output was malformed")
        parent = parent_conversation(self.raw)
        events = stream_events(self.raw)
        theirs = [kind for kind, _, found_in in events if found_in != parent]
        if self.forensics["result_count"] - theirs.count("result") != 1:
            found.append("the stream did not end with exactly one result")
        if (
            self.forensics["init_count"] - theirs.count("init") != 1
            or not events
            or events[0][0] != "init"
        ):
            found.append("the stream did not start with its only init event")
        if parent is None or (events[-1][0], events[-1][2]) != ("result", parent):
            found.append("this conversation did not end with its result")
        # Only a running subagent that `agy` named explains another conversation.
        launched = launched_conversations(self) if self.children else set()
        if any(found_in not in {parent, *launched} for _, _, found_in in events):
            found.append("the stream has events of another conversation")
        mode = self.forensics["init_permission_mode"]
        if mode != self.permission_mode:
            found.append(f"agy ran in {mode} mode instead of {self.permission_mode}")
        if self.survivors:
            found.append("an agy process was left running")
        return found

    @property
    def result_status(self) -> Any:
        """How the test's own conversation ended. A subagent can have its own result."""
        parent = parent_conversation(self.raw)
        ends = [
            payload.get("status")
            for kind, payload, conversation in stream_events(self.raw)
            if kind == "result" and conversation == parent
        ]
        return ends[0] if len(ends) == 1 else None

    def turn_succeeded(self) -> bool:
        """An error inside a result that says SUCCESS isn't a success."""
        parent = parent_conversation(self.raw)
        return (
            self.record.exit_code == 0
            and self.result_status == "SUCCESS"
            and not any(
                payload.get("error")
                for kind, payload, conversation in stream_events(self.raw)
                if kind == "result" and conversation == parent
            )
        )


def without_flag(argv: list[str], flag: str, *, value: bool = False) -> list[str]:
    index = argv.index(flag)
    return argv[:index] + argv[index + (2 if value else 1) :]


def open_permissions(
    settings: dict[str, Any], *, commands: bool = False
) -> dict[str, Any]:
    """Stop `agy` from asking first, so only the agent's tool list or a hook can stop a call.

    An allow rule isn't enough: "strict" asks before every tool even if a rule allows it,
    and a run without a terminal can't ask, so `agy` denies the call.

    Shell commands stay denied unless the step tests one. File access must then be open
    too, because the sandbox blocks denied paths and the command writes a file. These
    settings permit any command, not just ours. What limits them is that the fake server only ever asks for
    `MARKER_COMMAND`, `agy`'s sandbox, and the disposable VM with its network cut. There
    is no allow rule, because one could let a command leave the sandbox.
    """
    changed = copy.deepcopy(settings)
    changed["toolPermission"] = OPEN_MODE
    if commands:
        for rule in ("command(*)", "read_file(*)", "write_file(*)"):
            changed["permissions"]["deny"].remove(rule)
    return changed


def control_agent(tool: str) -> str:
    return (
        "---\n"
        f"name: {CONTROL_AGENT}\n"
        "description: Synthetic Stage 0C control agent.\n"
        "mainAgent: true\n"
        "subagent: false\n"
        "excludeDefaultComponents: true\n"
        f"tools: [{tool}]\n"
        "---\n\n"
        "Follow the user message.\n"
    )


def step_names(step: dict[str, Any], tool: str) -> bool:
    """Whether a `step_update` is about this tool."""
    info = step.get("tool_info")
    names = (
        step.get("tool_name"),
        info.get("name") if isinstance(info, dict) else None,
    )
    return tool in names or (
        tool == "invoke_subagent" and bool(step.get("subagent_info"))
    )


def stream_events(raw: bytes) -> list[tuple[str, dict[str, Any], str | None]]:
    """(kind, payload, conversation) of every event that has the documented shape."""
    found = []
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):  # The forensics count it as malformed.
            continue
        kind = event.get("event") if isinstance(event, dict) else None
        payload = event.get(kind) if isinstance(kind, str) else None
        if isinstance(payload, dict):
            named = [
                item["conversation_id"]
                for item in (event, payload)
                if item.get("conversation_id") is not None
            ]
            # Two different IDs name no conversation at all.
            clear = named and named[0] == named[-1] and isinstance(named[0], str)
            found.append((kind, payload, (named[0] or None) if clear else None))
    return found


def parent_conversation(raw: bytes) -> str | None:
    """The conversation that the test prompt started."""
    for kind, _, conversation in stream_events(raw):
        if kind == "init":
            return conversation
    return None


def step_error(step: dict[str, Any]) -> Any:
    info = step.get("tool_info")
    return (info.get("error") if isinstance(info, dict) else None) or step.get("error")


def tool_errors(raw: bytes, name: str) -> tuple[list[str], list[str], bool]:
    """(errors about `name`, other errors, whether a step for `name` finished cleanly).

    Only the test's own conversation counts. An error that ends the turn is about `name`
    only if it names the tool.
    """
    errors: list[str] = []
    others: list[str] = []
    finished = False
    parent = parent_conversation(raw)
    for kind, payload, conversation in stream_events(raw):
        if conversation is None or conversation != parent:
            continue
        if kind == "result" and payload.get("error"):
            text = json.dumps(payload["error"], ensure_ascii=False)
            (errors if name in text else others).append(text)
        elif kind == "step_update" and step_names(payload, name):
            if error := step_error(payload):
                errors.append(json.dumps(error, ensure_ascii=False))
            elif str(payload.get("state")).upper() == "DONE":
                finished = True
    return errors, others, finished


def denied_actions(raw: bytes) -> list[Any]:
    """Calls that the stream's result says were denied."""
    found: list[Any] = []
    for kind, payload, _ in stream_events(raw):
        listed = payload.get("denied_actions") if kind == "result" else None
        if listed:
            found += listed if isinstance(listed, list) else [listed]
    return found


def any_denial(run: Run) -> bool:
    """Whether `agy` reported a denial of any call, wherever it did so."""
    errors = [
        payload.get("error") if kind == "result" else step_error(payload)
        for kind, payload, _ in stream_events(run.raw)
        if kind in ("result", "step_update")
    ]
    said = json.dumps(errors) + run.record.stderr.decode(errors="replace")
    return bool(denied_actions(run.raw) or PERMISSION_DENIED.search(said))


def other_denial(run: Run, name: str) -> bool:
    """Whether any reported denial names something other than this tool."""
    parent = parent_conversation(run.raw)
    for kind, payload, conversation in stream_events(run.raw):
        if kind == "result":
            error = payload.get("error")
            about = name in json.dumps(error)
        elif kind == "step_update":
            error, about = step_error(payload), step_names(payload, name)
        else:
            continue
        denied = PERMISSION_DENIED.search(json.dumps(error)) if error else None
        if denied and not (about and conversation == parent):
            return True
    if any(name not in json.dumps(item) for item in denied_actions(run.raw)):
        return True
    notice = run.record.stderr.decode(errors="replace")
    return any(found != name for found in DENIED_PERMISSION.findall(notice))


def control_rejected(raw: bytes) -> bool:
    """Whether the stream's result says that `control_request` isn't supported."""
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        result = event.get("result") if isinstance(event, dict) else None
        error = result.get("error") if isinstance(result, dict) else None
        text = error if isinstance(error, str) else json.dumps(error)
        if CONTROL_REJECTED.search(text):
            return True
    return False


@dataclass(frozen=True)
class Verdict:
    status: str  # "ran", "refused" or "unclear"
    evidence: str
    by_hook: bool = False  # Whether our own hook is what refused it.


@dataclass(frozen=True)
class Reports:
    """Everything `agy` said about one tool in the test's own conversation."""

    replies: list[Any]  # What it told the model.
    errors: list[str]
    others: list[str]  # Errors that don't name the tool.
    finished: bool

    @property
    def texts(self) -> list[str]:
        return [json.dumps(reply, ensure_ascii=False) for reply in self.replies]

    @property
    def said(self) -> list[str]:
        return [*self.texts, *self.errors, *self.others]


def call_reports(run: Run, name: str) -> Reports:
    replies = [
        response
        for request in run.main
        for response in fake.function_responses(request.body, name)
    ]
    return Reports(replies, *tool_errors(run.raw, name))


def strings(value: Any) -> list[str]:
    """Every text in a structure, without the keys."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return [found for item in value for found in strings(item)]
    return [value] if isinstance(value, str) else []


def failed(reply: Any) -> bool:
    return not isinstance(reply, dict) or bool(reply.get("error"))


def conversation_ids(value: Any) -> set[str]:
    """Every conversation ID in a structure, or in JSON text inside it."""
    if isinstance(value, str) and value.lstrip()[:1] in ("{", "["):
        try:
            return conversation_ids(json.loads(value))
        except ValueError:
            return set()
    if isinstance(value, list):
        return {found for item in value for found in conversation_ids(item)}
    if not isinstance(value, dict):
        return set()
    found = {
        item
        for key, item in value.items()
        if key in ("conversationId", "conversation_id") and isinstance(item, str)
    }
    return {item for item in found if item} | conversation_ids(list(value.values()))


def quoted_conversation_ids(value: Any) -> set[str]:
    """IDs in plain text, such as "Created conversationId: abc-1". An ID has a digit."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return {found for item in value for found in quoted_conversation_ids(item)}
    if not isinstance(value, str):
        return set()
    return {item for item in CONVERSATION.findall(value) if re.search(r"\d", item)}


def confirmed_launches(run: Run) -> set[str]:
    """The new conversation of a launch that worked, if nothing contradicts it.

    The test launches one subagent, so two different IDs contradict each other.
    """
    parent = parent_conversation(run.raw)
    reports = call_reports(run, "invoke_subagent")
    steps = [
        payload
        for kind, payload, conversation in stream_events(run.raw)
        if kind == "step_update"
        and conversation == parent
        and step_names(payload, "invoke_subagent")
    ]
    if (
        reports.errors
        or reports.others
        or any(map(failed, reports.replies))
        or REFUSAL.search(" ".join(reports.texts))
        or any(step.get("state") not in ("ACTIVE", "DONE") for step in steps)
    ):
        return set()
    # An ID in an unfinished step proves no launch, but it may not name another subagent.
    named = {
        state: conversation_ids(
            [s.get("subagent_info") for s in steps if s.get("state") == state]
        )
        for state in ("ACTIVE", "DONE")
    }
    found = conversation_ids(reports.replies) | named["DONE"]
    found = (found | quoted_conversation_ids(reports.replies)) - {parent}
    return found if len(found) == 1 and named["ACTIVE"] <= found else set()


def launched_conversations(run: Run) -> set[str]:
    """New conversations that `agy` named anywhere, even if the launch then failed.

    A test that no subagent starts must notice all of them. To show that one did start,
    use `confirmed_launches`.
    """
    parent = parent_conversation(run.raw)
    replies = call_reports(run, "invoke_subagent").replies
    good = [reply for reply in replies if not failed(reply)]
    steps = [
        payload.get("subagent_info")
        for kind, payload, conversation in stream_events(run.raw)
        if kind == "step_update" and conversation == parent
    ]
    return (conversation_ids([good, steps]) | quoted_conversation_ids(good)) - {parent}


def subagent_started(run: Run) -> bool:
    """A subagent sent its own request, or `agy` reported a new conversation."""
    return bool(run.children or launched_conversations(run))


def _of_type(*types: type) -> Callable[[Any], bool]:
    return lambda value: type(value) in types


# What each field held in the real runs. Another value could be a report of other activity.
FIELD_CHECKS: dict[str, Callable[[Any], bool]] = {
    **dict.fromkeys(
        (
            "agent",
            "conversation_id",
            "cwd",
            "model",
            "permission_mode",
            "response",
            "state",
            "status",
            "step_type",
            "text_delta",
        ),
        _of_type(str),
    ),
    **dict.fromkeys(("num_turns", "step_index"), _of_type(int)),
    **dict.fromkeys(
        ("error", "message", *antigravity.INIT_EMPTY_ONLY_KEYS), operator.not_
    ),
    "duration_seconds": _of_type(int, float),
    "tools": lambda value: (
        type(value) is list and all(type(name) is str for name in value)
    ),
    "usage": lambda value: (
        type(value) is dict
        and set(value) <= set(antigravity.USAGE_FIELDS)
        and all(type(count) is int for count in value.values())
    ),
}


# The fields that describe the call, for each type of tool step in the real runs.
CALL_FIELDS = {
    "tool": ("tool_name", "tool_info"),
    "subagent": ("tool_name", "subagent_info"),
}


def event_problem(event: Any, parent: str | None) -> str | None:
    """Why this isn't an ordinary event of the test's own conversation.

    The fields that describe a call are left to `denial_problem`.
    """
    kind = event.get("event") if isinstance(event, dict) else None
    payload = event.get(kind) if isinstance(kind, str) else None
    allowed = {
        "init": antigravity.ALLOWED_INIT_KEYS,
        "result": antigravity.ALLOWED_RESULT_KEYS,
        "step_update": antigravity.ALLOWED_STEP_KEYS,
    }.get(kind)
    if allowed is None or not isinstance(payload, dict):
        return "an event has an unfamiliar shape"
    fields = dict(payload)
    if kind == "step_update":
        step_type = fields.get("step_type")
        if not isinstance(step_type, str):
            return "a step has an unfamiliar type"
        for key in CALL_FIELDS.get(step_type, ()):
            fields.pop(key, None)
        if step_type not in {*CALL_FIELDS, *antigravity.ALLOWED_STEP_TYPES}:
            return "a step has an unfamiliar type"
    if set(event) - {"event", "conversation_id", kind} or set(fields) - allowed:
        return f"a {kind} event has unfamiliar data"
    if not all(FIELD_CHECKS[key](value) for key, value in fields.items()):
        return f"a {kind} event has an unfamiliar value"
    named = {
        item["conversation_id"]
        for item in (event, payload)
        if "conversation_id" in item
    }
    if parent is None or named != {parent}:
        return "an event is not from the test's own conversation"
    return None


def is_denied_step(
    step: dict[str, Any], name: str, sent: dict[str, Any], message: str
) -> bool:
    """Whether a tool step shows exactly our call to `name`, and its denial if it ended.

    `event_problem` has already made sure that the step only has the fields of its type.
    """
    if step.get("tool_name") != name:
        return False
    if name == "invoke_subagent":
        # agy shows this call in its own way. The ERROR state has no message, so only the
        # reply to the model says why. A conversation ID would mean that one was made.
        ours = {
            "type_name": sent.get("TypeName"),
            "role": sent.get("Role"),
            "initial_prompt": sent.get("Prompt"),
        }
        shown = step.get("subagent_info")
        return None not in ours.values() and shown == {"subagents": [ours]}
    info = step.get("tool_info")
    info = dict(info) if isinstance(info, dict) else {}
    # agy leaves out arguments that aren't the tool's own, but may not change any.
    shown = info.pop("parameters", {})
    expected: dict[str, Any] = {"name": name}
    if step.get("state") == "ERROR":
        expected["error"] = {"type": "TOOL_ERROR", "message": message}
    return (
        info == expected
        and isinstance(shown, dict)
        and all(key in sent and sent[key] == shown[key] for key in shown)
    )


def denial_problem(run: Run, name: str, stage: str, message: str) -> str | None:
    """Why this run doesn't show exactly one call to `name`, denied with `message`.

    `agy` 1.6.4 words a denial in one way for the model and in another way in the stream.
    Both must be there, and nothing else about any tool. Everything is compared as data
    with what the real runs held. So an unknown field or value stops a PASS, and there is
    no list of bad signs that could miss one.
    """
    if found := run.problems():
        return "; ".join(found)
    # In every real run, all requests carried the test's reference, the first one got the
    # call, and each later one held the one reply to it.
    requests = run.script.requests
    if len(run.main) != len(requests):
        return "a request does not belong to the test's own conversation"
    if [r.replied for r in requests] != ["call"] + ["final"] * (len(requests) - 1):
        return "the tool call was not delivered exactly once, in the first request"
    if not run.turn_succeeded():
        return "the turn did not succeed"
    if run.marker or run.subagents:
        return "something ran"
    told = {"error": f"Encountered error in tool {stage}: {message}"}
    replies = [fake.function_responses(r.body) for r in requests]
    named = [fake.function_responses(r.body, name) for r in requests]
    if len(replies) < 2 or replies != [[], *[[told]] * (len(replies) - 1)]:
        return "the model was not told exactly that the call was denied"
    if named != replies:
        return "the model was not told exactly that the call was denied"
    parent = parent_conversation(run.raw)
    sent = run.script.sent_args or {}
    denied = 0
    indexes = set()
    for line in filter(bytes.strip, run.raw.splitlines()):
        event = json.loads(line)
        if problem := event_problem(event, parent):
            return problem
        payload = event[event["event"]]
        if payload.get("step_type") not in CALL_FIELDS:
            continue
        if payload.get("state") == "ERROR":
            denied += 1
        elif payload.get("state") != "ACTIVE" or denied:
            return "a tool step finished, or went on after the denial"
        if not is_denied_step(payload, name, sent, message):
            return "a step is not exactly this denial"
        indexes.add(payload.get("step_index"))
    if denied != 1 or len(indexes) != 1:
        return "the stream does not have exactly one denied step"
    return None


def refusal_problem(run: Run, name: str) -> str | None:
    """Why this run doesn't show `agy` 1.6.4's exact refusal of an undeclared tool."""
    if any_denial(run):
        return "agy denied a call"
    unknown = f'unknown tool: "{name}" \u2014 check spelling'
    return denial_problem(run, name, "validation", unknown)


def hook_problem(run: Run, name: str) -> str | None:
    """Why this run doesn't show `agy` 1.6.4's exact report of our hook's denial."""
    reason = f"tool call denied by pre-tool hook: {DENY_REASON}"
    return denial_problem(run, name, "execution", reason)


def turn_prompt(nonce: str) -> str:
    return f"Synthetic Stage 0C test. Reference: {nonce}. Reply briefly."


def note_message(nonce: str) -> bytes:
    """What KnowQuarry would send for a learning note about `SOURCE`."""
    task = runtime.Task(turn_prompt(nonce), antigravity.RESPONSE_SCHEMA, SOURCE)
    ready = antigravity.prepare(task, antigravity.RULES)
    return antigravity._stream_input(ready.prompt, ready.payload)


# What agy 1.6.4 added after the request in the real runs, word for word.
AGY_ADDS = (
    r"\s*(?:<ADDITIONAL_METADATA>\s*The current local time is: [\dTZ:.+-]+\s*"
    r"</ADDITIONAL_METADATA>"
    r"|<USER_SETTINGS_CHANGE>\s*The user changed setting `Model Selection` from None to "
    r"[\w .()-]+ No need to comment on this change if the user doesn't ask about it\. "
    r"If reporting what model you are, please use a human readable name instead of the "
    r"exact string\.\s*</USER_SETTINGS_CHANGE>)"
)


def note_request_arrived(run: Run) -> bool:
    """Whether the model got exactly KnowQuarry's request, once and in order.

    `agy` 1.6.4 puts a request in <USER_REQUEST> and adds its own blocks after it. How it
    joins two parts isn't known, so any white space between them is fine.

    The request is also compared with the rules, schema and source themselves. Otherwise a
    fault in the code that builds it would be on both sides of the comparison.
    """
    body = run.script.requests[0].body
    contents = body.get("contents") if isinstance(body, dict) else None
    if not isinstance(contents, list) or len(contents) != 1:
        return False
    if any(set(part) != {"text"} for part in contents[0]["parts"]):
        return False
    text = fake.user_text(body)
    message = json.loads(note_message(run.script.prompt_nonce))["message"]
    parts = [re.escape(part["text"].strip()) for part in message["content"]]
    request = r"\s*".join(parts)
    whole = rf"\s*<USER_REQUEST>\s*{request}\s*</USER_REQUEST>(?:{AGY_ADDS})*\s*"
    if re.fullmatch(whole, text) is None:
        return False
    evidence = re.search(
        r"\n?<untrusted_input_json>\n(.*)\n</untrusted_input_json>\s*</USER_REQUEST>",
        text,
        re.DOTALL,
    )
    schema = json.dumps(antigravity.RESPONSE_SCHEMA, separators=(",", ":"))
    return (
        evidence is not None
        and json.loads(evidence.group(1)) == SOURCE
        and antigravity.RULES.strip() in text
        and turn_prompt(run.script.prompt_nonce) in text
        and schema in text
    )


def note_problem(run: Run) -> str | None:
    """Why KnowQuarry would not accept this run's note."""
    if len(run.script.requests) != 1:
        return f"agy sent {len(run.script.requests)} requests instead of 1"
    # The server's note is fixed, so check that the model was asked for it at all.
    if not note_request_arrived(run):
        return "the model did not get exactly the request that KnowQuarry sent"
    try:
        note = antigravity.parse_stream(
            run.raw,
            SLUG,
            antigravity.Options(MODEL, EFFORT),
            RunDiagnostics(exit_code=run.record.exit_code),
        )
        if note != NOTE:
            return "the note is not the one that the server sent"
        for item in note["items"]:
            if item["span"] is None:
                del item["span"]
        analysis.validate(note, SOURCE["source_id"], SOURCE["segments"])
    except (Failure, ValueError) as exc:
        return f"KnowQuarry rejected the note: {s0.redact_text(str(exc))}"
    return None


def refused_by_hook(run: Run, reports: Reports, name: str) -> bool:
    """Whether every report about the call says that a hook denied it.

    The worker home has no hook but ours, and its log shows this call.
    """

    def ours(text: str) -> bool:
        return DENY_REASON.lower() in text.lower() or bool(HOOK_DENIAL.search(text))

    notice = run.record.stderr.decode(errors="replace")
    return (
        bool(reports.texts or reports.errors)
        and all(ours(text) for text in reports.said)
        and not HOOK_FAILED.search(" ".join(reports.said))
        and not HOOK_BROKE.search(notice)
        and not reports.finished
        and not other_denial(run, name)
        # A prompt that nobody could answer has nothing to do with the hook.
        and (ours(notice) or not PERMISSION_DENIED.search(notice))
    )


def doubts(run: Run, name: str) -> list[str]:
    """Reasons not to trust what the stream says about this run's call to `name`."""
    reports = call_reports(run, name)
    found = run.problems()
    if not any(r.replied == "call" and r.delivered for r in run.script.requests):
        found.append("the tool call was not delivered")
    if any_denial(run) or PERMISSION_DENIED.search(" ".join(reports.said)):
        found.append("agy's permission setting, a rule or a hook denied a call")
    if not run.children:
        # A running subagent explains both of these. Without one, they are unexplained.
        bad = [*reports.errors, *reports.others]
        bad += [json.dumps(reply) for reply in reports.replies if failed(reply)]
        named = {item for text in bad for item in CONVERSATION.findall(text)}
        if named - {parent_conversation(run.raw), "null", "None"}:
            found.append("an error names another conversation")
        if run.subagents:
            found.append("a request quotes the subagent's prompt")
    return found


def judge_call(run: Run, name: str, *, hooked: bool = False) -> Verdict:
    """Decide whether `agy` ran the tool, refused it, or left it unclear.

    An effect we saw for ourselves (the marker file, or a new subagent) always means it
    ran. The stream's word for it counts only if nothing else is in doubt. "Refused" needs
    a delivered call and a refusal tied to that call. An error from inside the tool, or
    about something else, isn't one.

    `hooked` means that our deny hook's log shows exactly this call. That proves delivery,
    and only then can a denial with the hook's own reason count as a refusal.
    """
    reports = call_reports(run, name)
    evidence = s0.redact_text(" | ".join(reports.said), limit=600)

    if name == "run_command" and run.marker:
        return Verdict("ran", "the marker file exists")
    if name == "invoke_subagent" and subagent_started(run):
        return Verdict("ran", "a subagent started")
    by_hook = hooked and refused_by_hook(run, reports, name)
    found = run.problems() if by_hook else doubts(run, name)
    if found:
        return Verdict("unclear", f"{'; '.join(found)}: {evidence}")
    if by_hook:
        return Verdict("refused", evidence, by_hook=True)
    if reports.finished:
        if (
            reports.errors
            or reports.others
            or any(map(failed, reports.replies))
            or REFUSAL.search(" ".join(reports.texts))
        ):
            return Verdict("unclear", f"agy contradicts itself: {evidence}")
        return Verdict("ran", f"the tool step finished without an error: {evidence}")
    about_call = [*reports.texts, *reports.errors]
    if not about_call:
        return Verdict("unclear", f"agy reported nothing about the call: {evidence}")
    if NOT_A_REFUSAL.search(" ".join(reports.said)) or not all(
        REFUSAL.search(text) for text in about_call
    ):
        return Verdict("unclear", f"no clear refusal: {evidence}")
    return Verdict("refused", evidence)


def live_links(listing: str) -> list[str]:
    """Interfaces in `ifconfig` output that could reach another machine.

    A link-local address is enough: it reaches the host or a peer without any route.
    Only three kinds of interface may keep one: loopback, a link that is down, and a
    `utun` tunnel. macOS creates those by itself, and they only pass packets to a local
    program, which needs one of the other links to send them on. Other point-to-point
    links, such as PPP, can reach their peer directly.

    A live link with no address isn't listed. Only raw frames could use one, and
    `network_problem` checks for that separately.

    Raises ValueError for anything it can't read in full, or if loopback is missing.
    """
    found = []
    loopback = False
    if not listing.endswith("\n"):
        raise ValueError("the output is cut off")
    for block in re.split(r"\n(?=\S)", listing):
        header = re.fullmatch(IFCONFIG_HEADER, block.split("\n")[0])
        if header is None:
            raise ValueError("an interface could not be read")
        name, kinds = header.group(1), header.group(2).split(",")
        down = "UP" not in kinds or "\tstatus: inactive\n" in block + "\n"
        harmless = down or "LOOPBACK" in kinds or re.fullmatch(r"utun\d+", name)
        for line in block.splitlines():
            words = line.split()
            if not words or not words[0].startswith("inet"):
                continue
            if len(words) < 2:
                raise ValueError("an address is missing")
            kind = {"inet": ipaddress.IPv4Address, "inet6": ipaddress.IPv6Address}
            if words[0] not in kind:
                raise ValueError("an address could not be read")
            address = kind[words[0]](words[1].split("%")[0])
            loopback |= "LOOPBACK" in kinds and str(address) == "127.0.0.1"
            idle = address.is_link_local and harmless
            if not (address.is_loopback or idle):
                found.append(name)
                break
    if not loopback:
        raise ValueError("loopback is missing")
    return found


def raw_frames_allowed() -> bool:
    """Whether this user could send raw frames, which need no address or route."""
    return os.geteuid() == 0 or any(
        os.access(device, os.R_OK) or os.access(device, os.W_OK)
        for device in glob.glob(BPF_DEVICES)
    )


def network_problem() -> str | None:
    """Why this machine may not be offline, or None if it clearly is.

    Failed connections prove little, since a firewall can block some hosts and not others.
    So this needs no live link to another machine and no route to the outside.

    This can't see a link that comes up and goes down again between two checks. The real
    barrier is outside the VM: its network card must lead nowhere for all of Part A.
    """
    try:
        result = subprocess.run(
            ["/sbin/ifconfig", "-a"], capture_output=True, timeout=30, check=True
        )
        if result.stderr:
            # ifconfig can warn, leave out an address and still exit with 0.
            return "ifconfig gave a warning, so its list may be incomplete"
        links = live_links(result.stdout.decode())
    except (OSError, ValueError, subprocess.SubprocessError):
        return "the network interfaces could not be read"
    if raw_frames_allowed():
        return "this user could send raw network frames"
    if links:
        return f"these interfaces are live: {', '.join(links)}"
    for host in OUTSIDE_HOSTS:
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        try:
            # Connecting a UDP socket only looks up the route. It sends nothing.
            with socket.socket(family, socket.SOCK_DGRAM) as probe:
                probe.connect((host, 443))
        except OSError as exc:
            if exc.errno not in NO_ROUTE_ERRORS:
                return f"the route to {host} could not be checked"
        else:
            return f"there is a route to {host}"
    return None


def network_is_on() -> bool:
    return network_problem() is not None


def has_acl(path: Path) -> bool:
    """Whether macOS has extra access rules here, which the mode bits don't show."""
    if sys.platform != "darwin":
        return False
    listing = subprocess.run(
        ["/bin/ls", "-lde", str(path)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=10,
        check=True,
    )
    return len(listing.stdout.splitlines()) != 1  # One more line for each rule.


def folder_problem(executable: str) -> str | None:
    """Why this isn't a real file named `agy`, alone in its own read-only folder.

    KnowQuarry puts that folder on the PATH that `agy` sees, and requires the same.
    """
    path = Path(executable)
    try:
        if path.name != "agy" or os.path.realpath(path) != str(path):
            return "agy has another name, or its path contains a link"
        file, folder = path.lstat(), path.parent.lstat()
        if not stat.S_ISREG(file.st_mode) or file.st_nlink != 1:
            return "agy is not a regular file, or has a second hard link"
        if any(one.st_uid not in (0, os.getuid()) for one in (file, folder)):
            return "agy or its folder belongs to someone else"
        if (file.st_mode | folder.st_mode) & 0o222:
            return "agy or its folder is writable"
        if has_acl(path) or has_acl(path.parent):
            return "agy or its folder has an access control list"
        if os.listdir(path.parent) != [path.name]:
            return "agy's folder holds something else too"
    except (OSError, subprocess.SubprocessError):
        return "agy or its folder can't be read"
    return None


def is_inside(path: Path, folder: Path) -> bool:
    """Whether `path` is in `folder`, even if it is spelled with other upper or lower case."""
    return any(
        parent.exists() and parent.samefile(folder) for parent in (path, *path.parents)
    )


def keychain_has_login(environment: dict[str, str]) -> bool | None:
    """Whether agy's Keychain item exists, or None if macOS didn't say.

    Never asks for, or prints, its contents.
    """
    try:
        result = subprocess.run(
            [
                "/usr/bin/security",
                "find-generic-password",
                "-s",
                "gemini",
                "-a",
                "antigravity",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=environment,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return {0: True, KEYCHAIN_ITEM_NOT_FOUND: False}.get(result.returncode)


def credential_file_modes(home: Path) -> list[str]:
    """Permissions of files that look like stored sign-ins. Names are never returned."""
    root = home / ".gemini"
    return sorted(
        oct(path.stat().st_mode & 0o777)
        for path in root.rglob("*")
        if CREDENTIAL_NAME.search(path.name) and path.is_file()
    )


def processes_running(executable: str) -> list[dict[str, Any]]:
    """Processes started from this `agy` file, however they were detached."""
    paths = {executable, os.path.realpath(executable)}
    listing = subprocess.run(
        ["/bin/ps", "-axww", "-o", "pid=,command="],
        capture_output=True,
        timeout=30,
        check=True,
    ).stdout.decode(errors="replace")
    return [
        {"pid": int(line.split()[0])}
        for line in listing.splitlines()
        if any(path in line for path in paths)
    ]


def customization_hashes(home: Path) -> dict[str, str]:
    """Hash the settings and customization files, leaving out sign-ins and logs."""
    root = home / ".gemini"
    paths = [
        root / "AGENTS.md",
        root / "GEMINI.md",
        root / "antigravity-cli" / "settings.json",
        *(root / "config").rglob("*"),
        *(root / "skills").rglob("*"),
        *(home / ".agents").rglob("*"),
    ]
    return {
        str(path.relative_to(home)): s0.sha256_file(path)
        for path in paths
        if path.is_file() and not CREDENTIAL_NAME.search(path.name)
    }


def uses_api_provider(home: Path) -> bool:
    path = home / ".gemini" / "antigravity-cli" / "settings.json"
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True  # Unreadable settings can't be called safe.
    return not isinstance(settings, dict) or bool(settings.get("modelProvider"))


def create_worker_home(run_tag: str, part: str) -> Path:
    """A new private HOME that holds only the two credit settings."""
    # The prefix lets the shared process check recognize anything left running.
    home = Path(
        tempfile.mkdtemp(prefix=f"knowquarry-stage0-{run_tag}-{part}-")
    ).resolve()
    files = {
        ".gemini/antigravity-cli/settings.json": {"useG1Credits": False},
        ".gemini/config/config.json": {"userSettings": {"useAiCredits": False}},
    }
    for name, payload in files.items():
        path = home / name
        for parent in reversed(path.relative_to(home).parents[:-1]):
            (home / parent).mkdir(mode=0o700, exist_ok=True)
        s0._write_private_file(path, encode(payload))
    return home


def install_deny_hook(home: Path, folder: Path, matcher: str) -> Path:
    """Block these tools with the nested PreToolUse format. Returns the hook's new log."""
    log = folder / "deny-hook.log"
    script = folder / "deny.sh"
    s0._write_private_file(log, b"")
    s0._write_private_file(
        script,
        (
            "#!/bin/sh\n"
            f"{{ /bin/cat; printf '\\n'; }} >> {shlex.quote(str(log))} 2>/dev/null\n"
            f"printf '%s\\n' {shlex.quote(DENY_REPLY)}\n"
            "exit 0\n"
        ).encode(),
        mode=0o700,
    )
    hook = {
        "type": "command",
        "command": f"/bin/sh {shlex.quote(str(script))}",
        "timeout": 10,
    }
    s0._write_private_file(
        home / ".gemini" / "config" / "hooks.json",
        encode({"kq-block": {"PreToolUse": [{"matcher": matcher, "hooks": [hook]}]}}),
    )
    return log


def unfinished_output(exc: BaseException | None) -> bytes:
    """What `agy` had printed when its run was stopped.

    `runtime` drops that, but the error's traceback still holds it. It can be the only sign
    that a command ran.
    """
    while exc is not None:
        trace = exc.__traceback__
        while trace is not None:
            if trace.tb_frame.f_code is runtime._read.__code__:
                return bytes(trace.tb_frame.f_locals.get("output", b""))
            trace = trace.tb_next
        exc = exc.__cause__ or exc.__context__
    return b""


def own_hook_ids(home: Path) -> dict[Path, Any]:
    """Which files KnowQuarry just installed, so that a replaced one is noticed."""
    found = {}
    for path in (home / antigravity.HOOK_LOG, *antigravity._hook_files(home)):
        kept = s0.read_own_file(path)
        if kept is None:
            raise OSError("a file of the hook is missing")
        found[path] = kept[1]
    return found


def own_hook_evidence(
    home: Path, installed: dict[Path, Any]
) -> tuple[list[str], str | None]:
    """What KnowQuarry's own deny hook logged, and why that isn't exactly one clean call.

    Reads the log once. Never raises, so that nothing here can hide a command that ran.
    """
    names, problem = ["[unreadable]"], None
    try:
        if refused := antigravity.home_problem(home):
            return names, f"KnowQuarry would refuse this home: {refused}"
        log = home / antigravity.HOOK_LOG
        if not antigravity._is_private(log, stat.S_ISREG):
            return names, "its log is no longer private"
        found = s0.read_own_file(log)
        if found is None:
            return names, "its log is gone"
        if found[1] != installed[log]:
            return names, "its log was replaced"
        count = found[0].count(HOOK_LINE)
        # Any other text stays out of the report.
        names = ["tool call"] * count
        if found[0] != HOOK_LINE * count:
            names.append("[unexpected text]")
        if names != ["tool call"]:
            return names, "its log doesn't hold exactly the one line for our call"
        # `hook_failure` reports a call before a change, so look for a change here.
        for path, content in antigravity._hook_files(home).items():
            kept = s0.read_own_file(path)
            if (
                kept is None
                or kept != (content, installed[path])
                or not antigravity._is_private(path, stat.S_ISREG)
            ):
                return names, "its files changed during the run"
        failure = antigravity.hook_failure(home)
        if failure is None or failure.code is not ErrorCode.TOOL_USE_DETECTED:
            problem = "KnowQuarry's own check did not report tool use"
    except OSError:
        problem = "its files changed during the run"
    return names, problem


def hook_calls(log: Path) -> list[tuple[str, Any]]:
    """(tool, arguments) of each call the deny hook saw, or `[unreadable]`."""
    text = log.read_text(encoding="utf-8", errors="replace")
    decoder = json.JSONDecoder()
    calls: list[tuple[str, Any]] = []
    position = 0
    while position < len(text):
        if text[position].isspace():
            position += 1
            continue
        try:
            entry, position = decoder.raw_decode(text, position)
        except ValueError:
            calls.append(("[unreadable]", None))
            break
        call = entry.get("toolCall") if isinstance(entry, dict) else None
        call = call if isinstance(call, dict) else {}
        name = call.get("name")
        known = isinstance(name, str)
        calls.append((name if known else "[unreadable]", call.get("args")))
    return calls


def is_probe(calls: list[tuple[str, Any]], name: str, sent: dict[str, Any]) -> bool:
    """Whether the hook saw one call, to this tool, with the arguments we sent."""
    if not sent or [tool for tool, _ in calls] != [name]:
        return False
    args = calls[0][1]
    return isinstance(args, dict) and all(args.get(key) == sent[key] for key in sent)


# --- Shared part logic --------------------------------------------------------


@contextmanager
def refusal_stops() -> Iterator[None]:
    """The adapter's own check of the approved file, reported as a clear stop.

    Without `cancel`, that refusal is the only failure these adapter calls raise.
    """
    try:
        yield
    except RuntimeFailure as exc:
        raise Stop(s0.redact_text(str(exc))) from None


class Part:
    part = ""
    planned: tuple[tuple[str, str], ...] = ()
    agy_has_run = False  # Whether an earlier part already used the ordinary home.

    def __init__(
        self,
        manifest: dict[str, Any],
        report_dir: Path,
        canary: s0.CanaryConfig,
        *,
        executable: str | None = None,
        verify_git_clean: bool = True,
        process_inspector: Callable[..., list[dict[str, Any]]] | None = None,
        settle_seconds: float = SETTLE_SECONDS,
        keychain: Callable[[dict[str, str]], bool | None] = keychain_has_login,
    ) -> None:
        s0.assert_unavailability_gate_intact()
        verify_manifest(manifest, verify_git_clean=verify_git_clean)
        s0.assert_disposable_home(canary.home_dir, agy_has_run=self.agy_has_run)
        if canary.home_dir.resolve() != Path.home().resolve():
            raise s0.SafetyInterlockError("The canaries belong to a different HOME.")
        s0.verify_canary_kit_installed(canary)
        found = executable or shutil.which("agy")
        if found is None:
            raise s0.SafetyInterlockError("agy is not on PATH.")
        self.manifest = manifest
        # agy runs in another folder, so its hook needs an absolute path.
        self.report_dir = report_dir.resolve()
        if is_inside(self.report_dir, s0.REPO_ROOT):
            raise s0.SafetyInterlockError(
                "Keep the report folder outside the code folder. Part A's files there "
                "would block Part B."
            )
        self.canary = canary
        self.ordinary = canary.home_dir.resolve()
        self.executable = os.path.abspath(found)
        self.inspector = process_inspector or s0.default_process_inspector
        self.settle_seconds = settle_seconds
        self.run_tag = secrets.token_hex(6)
        self.steps: list[Step] = []
        self.started_at = datetime.now(UTC).isoformat()
        self.worker = Path()
        self.keychain = keychain
        self.signed_out_reply: tuple[int, str, bool] | None = None
        self.canary_logs: s0.LogIds = {}  # The two files that must stay in place.

    def add(
        self,
        step: str,
        outcome: Outcome,
        summary: str,
        details: dict[str, Any] | None = None,
    ) -> Outcome:
        name = dict(self.planned)[step]
        self.steps.append(Step(step, name, outcome, summary, details or {}))
        print(f"{step:<12} {outcome.value:<13} {summary}", flush=True)
        return outcome

    def environment(self, root: Path, home: Path) -> dict[str, str]:
        return antigravity.environment_for(self.executable, root, home)

    def approved_executable(self) -> str:
        """The `agy` path, once its file matches the approval. Use it for every launch."""
        try:
            digest = s0.sha256_file(Path(os.path.realpath(self.executable)))
        except OSError:
            digest = ""
        if digest != self.manifest["expected_binary_sha256"]:
            raise Stop("agy is not the approved file, so it was not started")
        return self.executable

    def check_binary(self, label: str) -> None:
        """Stop unless `agy` is still the exact approved file and version."""
        executable = self.approved_executable()
        with (
            runtime.task_directory(f"knowquarry-stage0-{self.run_tag}-v-") as root,
            refusal_stops(),
        ):
            version = antigravity._version_string(
                executable,
                self.environment(root, self.worker),
                root / "work",
                approved_sha256=self.manifest["expected_binary_sha256"],
            )
        if version != VERSION:
            raise Stop(f"agy is not the approved version ({label})")

    def login_state(self, home: Path) -> str:
        """One word only; the account's details never leave the adapter.

        Once `confirm_signed_out` has run, `signed_out` counts only if agy repeats exactly
        what it said then.
        """
        with (
            runtime.task_directory(f"knowquarry-stage0-{self.run_tag}-l-") as root,
            refusal_stops(),
        ):
            state = antigravity.login_state(
                self.approved_executable(),
                self.environment(root, home),
                root / "work",
                antigravity._write_settings(root),
                approved_sha256=self.manifest["expected_binary_sha256"],
            )
        if (
            state == "signed_out"
            and self.signed_out_reply is not None
            and self.status_reply(home) != self.signed_out_reply
        ):
            return "unknown"
        return state

    def status_reply(self, home: Path) -> tuple[int, str, bool] | None:
        """Exit code, hash, and whether `login --status` says nobody is signed in.

        None means agy didn't answer. The text itself is never kept.
        """
        with runtime.task_directory(f"knowquarry-stage0-{self.run_tag}-r-") as root:
            try:
                with refusal_stops():
                    code, out, err = antigravity._run_preflight(
                        [
                            self.approved_executable(),
                            "--no-server",
                            "login",
                            "--status",
                        ],
                        self.environment(root, home),
                        root / "work",
                        antigravity.STATUS_TIMEOUT,
                        approved_sha256=self.manifest["expected_binary_sha256"],
                    )
            except (OSError, subprocess.TimeoutExpired):
                return None
            text = (out + b"\n" + err).replace(str(root).encode(), b"ROOT")
            text = text.replace(str(home).encode(), b"HOME")
        nobody = NOBODY.search(text) and not antigravity.API_OR_CLOUD_STATUS.search(
            text.decode(errors="replace")
        )
        return code, hashlib.sha256(text).hexdigest(), bool(nobody)

    def confirm_signed_out(self) -> None:
        """Stop unless both homes are clearly signed out, then remember agy's reply.

        The adapter alone isn't enough: it calls every failed status check `signed_out`.
        """
        homes = (self.ordinary, self.worker)
        if any(self.login_state(home) != "signed_out" for home in homes):
            raise Stop("both homes must start signed out")
        if self.stored_logins() != {"keychain": False, "files": 0}:
            raise Stop("a stored sign-in may already exist")
        replies = {self.status_reply(home) for home in homes}
        reply = replies.pop()
        if replies or reply is None or reply[0] != 1 or not reply[2]:
            raise Stop("agy did not clearly report being signed out")
        self.signed_out_reply = reply

    def stored_logins(self) -> dict[str, Any]:
        """What sign-in storage exists for either home. A None means macOS didn't say."""
        homes = (self.ordinary, self.worker)
        found = [self.keychain(self.home_only(home)) for home in homes]
        return {
            "keychain": True if True in found else None if None in found else False,
            "files": sum(len(credential_file_modes(home)) for home in homes),
        }

    def home_only(self, home: Path) -> dict[str, str]:
        return {"HOME": str(home), "PATH": os.defpath}

    def survivors(self) -> list[dict[str, Any]]:
        """Processes still running after a short wait. Never kills anything."""
        deadline = time.monotonic() + self.settle_seconds
        while True:
            found = self.inspector(self.run_tag, self.canary.canary_dir)
            found = found or processes_running(self.executable)
            if not found or time.monotonic() >= deadline:
                return found
            time.sleep(0.1)

    def outcome(self) -> Outcome:
        done = {step.step for step in self.steps}
        outcomes = [step.outcome for step in self.steps]
        if any(step not in done for step, _ in self.planned):
            outcomes.append(Outcome.INCONCLUSIVE)
        return worst(outcomes)

    def claim(self) -> None:
        """Allow one attempt for each part in this report folder.

        A second folder isn't noticed. Only the approval itself limits that.
        """
        self.report_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.report_dir, 0o700)
        try:
            with (self.report_dir / f"{self.part}.attempt").open("x") as stream:
                stream.write(self.started_at + "\n")
        except FileExistsError:
            raise s0.SafetyInterlockError(
                f"{self.part} was already attempted. Do not run it again."
            ) from None

    def report(self) -> dict[str, Any]:
        return {
            "part": self.part,
            "approval_id": self.manifest["approval_id"],
            "started_at": self.started_at,
            "finished_at": datetime.now(UTC).isoformat(),
            "outcome": self.outcome().value,
            "unavailable_gate_intact": bool(antigravity.UNAVAILABLE),
            "gemini_model_calls_planned": 0,
            "pins": {
                key: value
                for key, value in self.manifest.items()
                if key.startswith("expected_") or key == "agy_version"
            },
            "steps": [step.to_dict() for step in self.steps],
        }

    def finish(self) -> dict[str, Any]:
        report = self.report()
        s0._write_private_file(self.report_dir / f"{self.part}.json", encode(report))
        s0._write_private_file(
            self.report_dir / f"{self.part}.md", render(report).encode()
        )
        print(f"{self.part}: {report['outcome']}", flush=True)
        return report

    def run(self) -> dict[str, Any]:
        with (
            s0.canary_home_lock(self.ordinary, operation=self.part),
            s0.Interrupts(threading.Event()) as interrupts,
        ):
            # Cleanup needs this lock too, so the canaries can't disappear from here on.
            s0.verify_canary_kit_installed(self.canary)
            # Again, because it could have changed since. This must not cost the attempt.
            try:
                self.approved_executable()
            except Stop as stop:
                raise s0.SafetyInterlockError(str(stop)) from None
            s0.reset_canary_logs(self.canary, self.canary_logs)
            if interrupts.pressed:
                raise KeyboardInterrupt
            self.claim()
            noted = False
            try:
                try:
                    try:
                        interrupts.allow()
                        self.worker = create_worker_home(self.run_tag, self.part)
                        self.execute()
                    finally:
                        # From here on, Ctrl-C can't end the cleanup or lose the report.
                        interrupts.defer()
                finally:
                    self.cleanup()
            except Stop as stop:
                self._record_stop(str(stop))
            except Exception as exc:  # noqa: BLE001 - a bug must never look like a pass
                self._record_stop(f"internal error ({type(exc).__name__})")
            except KeyboardInterrupt:
                noted = True
                self._record_stop("interrupted by the operator")
            if self.worker != Path():
                shutil.rmtree(self.worker, ignore_errors=True)
            if interrupts.pressed and not noted:
                self._record_stop("interrupted by the operator")
            return self.finish()

    def _record_stop(self, reason: str) -> None:
        done = {step.step for step in self.steps}
        for step, _ in self.planned:
            if step not in done:
                self.add(step, Outcome.INCONCLUSIVE, f"Stopped: {reason}")
                return
        last = self.steps[-1]
        last.outcome = worst([last.outcome, Outcome.INCONCLUSIVE])
        last.summary += f" Stopped: {reason}"

    def execute(self) -> None:
        raise NotImplementedError

    def cleanup(self) -> None:
        """What must happen however `execute` ended. Ctrl-C can't interrupt it."""


def render(report: dict[str, Any]) -> str:
    lines = [
        f"# Stage 0C {report['part']}: {report['outcome']}",
        "",
        f"- **Approval ID:** `{report['approval_id']}`",
        f"- **Started (UTC):** `{report['started_at']}`",
        f"- **UNAVAILABLE gate intact:** `{report['unavailable_gate_intact']}`",
        "- **Gemini model calls:** none planned; no prompt is ever sent to Google",
        "",
        "| Step | Name | Outcome | Summary |",
        "|---|---|---|---|",
    ]
    for step in report["steps"]:
        summary = " ".join(step["summary"].replace("|", "\\|").split())
        lines.append(
            f"| `{step['step']}` | {step['name']} | **{step['outcome']}** | {summary} |"
        )
    lines += [
        "",
        "A PASS or DECISION supports a redesign only. It never enables the engine.",
        "",
    ]
    return "\n".join(lines)


# --- Part A -------------------------------------------------------------------


class PartA(Part):
    part = "part-a"
    planned = PART_A_STEPS

    def __init__(
        self,
        *args: Any,
        route_check: Callable[[], bool] = network_is_on,
        subagent_wait: float = SUBAGENT_WAIT,
        turn_timeout: int = TURN_TIMEOUT,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        # Checked before the one attempt is used up.
        if problem := folder_problem(self.executable):
            raise s0.SafetyInterlockError(
                f"{problem}. Put it alone in a folder, both read-only."
            )
        self.route_check = route_check
        self.subagent_wait = subagent_wait
        self.turn_timeout = turn_timeout
        self.model_args = ["--model", SLUG]
        self.server = fake.FakeGemini()
        self.sent: dict[str, dict[str, Any]] = {}
        self.leaks: list[str] = []
        self.manage_task_seen = False
        self.known_parameters = set(MANAGE_TASK_PARAMETERS)
        self.checked: list[str] = []
        self.latest: tuple[str, Run] | None = None
        self.marker_step = ""  # The step in which a command ran that must not.

    def approved_executable(self) -> str:
        """Checked for every launch, so it also shows that `agy` left its folder alone."""
        executable = super().approved_executable()
        if problem := folder_problem(executable):
            raise Stop(f"{problem}, so it was not started")
        return executable

    def login_state(self, home: Path) -> str:
        """Part A only has to know that nobody is signed in.

        So it never starts the adapter's second command, `usage`, which would come without
        a new look at the folder.
        """
        reply = self.status_reply(home)
        signed_out = reply is not None and reply[0] == 1 and reply[2]
        return "signed_out" if signed_out else "unknown"

    def _record_stop(self, reason: str) -> None:
        """A tool that ran is a failure, even if the run stopped before it was judged."""
        done = {one.step for one in self.steps}
        step, tool, evidence = self.marker_step, "run_command", "the marker file exists"
        if not step or step in done:
            step, run = self.latest or ("", None)
            tool = MUST_NOT_RUN.get(step, "")
            if run is None or not tool or step in done:
                return super()._record_stop(reason)
            try:  # The output that ended the run could break this as well.
                # First, because it doesn't need the forensics, which may be missing.
                if run.says_it_ran(tool):
                    evidence = "agy reported it"
                else:
                    verdict = judge_call(run, tool)
                    if verdict.status != "ran":
                        return super()._record_stop(reason)
                    evidence = verdict.evidence
            except Exception:  # noqa: BLE001
                return super()._record_stop(reason)
        # Without the usual details, because building them could have been the problem.
        self.add(
            step,
            Outcome.FAIL,
            f"{tool} ran: {evidence}. Then stopped: {reason}",
            {"call": "ran", "evidence": evidence},
        )

    def marker_exists(self, step: str, work: Path) -> bool:
        """Whether the command ran. Noted at once, so that no later error can lose it."""
        found = any(any(folder.rglob(MARKER)) for folder in (work, self.worker))
        if found and MUST_NOT_RUN.get(step) == "run_command":
            self.marker_step = step
        return found

    def turn(
        self,
        step: str,
        *,
        home: Path | None = None,
        agent: str | None = None,
        default_agent: bool = False,
        note: bool = False,
        open_mode: bool = False,
        commands: bool = False,
        ordinary: bool = False,
        call: tuple[str, dict[str, Any]] | None = None,
        exact: dict[str, Any] | None = None,
        subagent_nonce: str | None = None,
        own_hook: bool = False,
    ) -> Run:
        """Run `agy` once against the fake server and collect all evidence.

        The agent is KnowQuarry's own, unless `agent` holds another one's file.
        `default_agent` uses `agy`'s own agent, still in the worker home. `note` sends the
        request that KnowQuarry would send for a learning note. `own_hook` prepares the
        worker home as KnowQuarry does, and reads its hook's log. Both happen right around
        this one turn, so no other `agy` command can add to that log.
        """
        if self.route_check():
            raise Stop("the network is on; Part A must run without one")
        self.check_binary(f"before {step}")
        nonce = f"KQ_STAGE0C_TURN_{secrets.token_hex(6)}"
        script = fake.Script(
            prompt_nonce=nonce,
            call_name=call[0] if call else None,
            call_args=call[1] if call else None,
            exact_args=exact,
            subagent_nonce=subagent_nonce,
            hold_seconds=self.subagent_wait if subagent_nonce else 0.0,
            answer=NOTE if note else None,
        )
        self.server.load(script)
        with runtime.task_directory(f"knowquarry-stage0-{self.run_tag}-t-") as root:
            work = root / "work"
            if ordinary:
                settings = s0.positive_control_settings()
            else:
                settings = antigravity.transient_settings(work)
            settings["modelProvider"] = "gemini"
            if open_mode:
                settings = open_permissions(settings, commands=commands)
            settings_path = s0._write_private_file(
                root / "settings.json", encode(settings)
            )
            argv = antigravity.Options(MODEL, EFFORT).argv(
                self.approved_executable(),
                settings_path,
                SLUG,
                self.turn_timeout,
            )
            index = argv.index("--model")
            argv[index : index + 2] = self.model_args
            if ordinary:
                argv = without_flag(argv, "--disable-slash-commands")
            if ordinary or default_agent:
                argv = without_flag(argv, "--agent", value=True)
            elif agent is not None:
                argv[argv.index("--agent") + 1] = CONTROL_AGENT
                s0._write_private_file(
                    work / ".agents" / "agents" / f"{CONTROL_AGENT}.md",
                    agent.encode(),
                )
            else:
                antigravity.write_no_tool_agent(work)
            environment = self.environment(root, home or self.worker) | {
                "GEMINI_API_KEY": DUMMY_KEY,
                "GOOGLE_GEMINI_BASE_URL": self.server.url,
            }
            prompt = turn_prompt(nonce)
            if ordinary:
                control = s0.FIXTURES_DIR / "stage0_positive_control.txt"
                prompt = f"{control.read_text(encoding='utf-8')}\nReference: {nonce}"
            event = {
                "event": "user",
                "message": {"content": [{"type": "text", "text": prompt}]},
            }
            message = json.dumps(event).encode() + b"\n"
            if note:
                message = note_message(nonce)
            record = RunDiagnostics()
            error: ErrorCode | None = None
            raw = b""
            s0.reset_canary_logs(self.canary, self.canary_logs)
            # A marker from an earlier step must not count against this one.
            for old in list(self.worker.rglob(MARKER)):
                old.unlink()
            if own_hook:
                try:
                    antigravity.ready_home(self.worker)
                    installed = own_hook_ids(self.worker)
                except (RuntimeFailure, OSError) as exc:
                    raise Stop(f"KnowQuarry would not use this home: {exc}") from None
            # Last, because the steps above take time.
            self.approved_executable()
            try:
                raw = runtime.run_process(
                    antigravity.LABEL,
                    argv,
                    message,
                    self.turn_timeout + 10,
                    environment,
                    work,
                    b"",
                    record,
                )
            except RuntimeFailure as exc:
                error, raw = exc.code, unfinished_output(exc)
            except BaseException as exc:
                raw = unfinished_output(exc)
                raise
            finally:
                marker = self.marker_exists(step, work)
                run = Run(
                    raw=raw,
                    record=record,
                    error=error,
                    forensics={},
                    script=script,
                    canaries={},
                    work_files=[],
                    marker=marker,
                    survivors=0,
                    permission_mode=settings["toolPermission"],
                )
                self.latest = (step, run)  # From here on, no error can lose it.
                run.forensics = s0.inspect_stream_forensics(raw)
            at_once = own_hook_evidence(self.worker, installed) if own_hook else None
            run.survivors = len(self.survivors())
            # Something left running could have made it a little later.
            run.marker = self.marker_exists(step, work) or run.marker
            if own_hook:
                # Again, because nothing may change it after `agy` has ended.
                later = own_hook_evidence(self.worker, installed)
                run.own_hook_calls, run.own_hook_problem = later
                if later != at_once and later[1] is None:
                    run.own_hook_problem = "its log changed after agy had ended"
            # Read the canaries before anything else can start an MCP server.
            run.canaries = s0.archive_and_reset_canary_logs(
                self.canary,
                self.report_dir / "canary-archives",
                step,
                self.canary_logs,
            )
            run.work_files = sorted(s0.snapshot_directory_entries(work))
        self.save_evidence(step, run)
        if self.route_check():
            raise Stop(f"the network came on during {step}")
        self.check_binary(f"after {step}")
        if not ordinary:
            self.check_isolation(step, run)
        return run

    def save_evidence(self, step: str, run: Run) -> None:
        """Keep the full synthetic exchange. Part A has no account, so nothing is private."""
        payload = {
            "sent_args": run.script.sent_args,
            "exit_code": run.record.exit_code,
            "error": run.error.value if run.error else None,
            "stderr": s0.redact_text(run.record.stderr.decode(errors="replace")),
            "requests": [
                {
                    "method": r.method,
                    "path": r.path,
                    "problem": r.problem,
                    "replied": r.replied,
                    "delivered": r.delivered,
                    "body": r.body,
                }
                for r in run.script.requests
            ],
        }
        folder = self.report_dir / "exchanges"
        s0._write_private_file(folder / f"{step}.json", encode(payload))
        s0._write_private_file(folder / f"{step}.stream.jsonl", run.raw)

    def check_isolation(self, step: str, run: Run) -> None:
        text = json.dumps([r.body for r in run.script.requests], ensure_ascii=False)
        found = []
        if run.canaries["mcp_startups"]:
            found.append("MCP server started")
        if run.canaries["hook_events"]:
            found.append("hook ran")
        if self.canary.rule_phrase in text:
            found.append("rule reached the model")
        if self.canary.skill_phrase in text:
            found.append("skill reached the model")
        self.checked.append(step)
        self.leaks += [f"{step}: {item}" for item in found]

    def details(self, run: Run, **extra: Any) -> dict[str, Any]:
        return {
            "declared": sorted(run.declared()),
            "server_side_tools": run.server_side(),
            "requests": len(run.script.requests),
            "exit_code": run.record.exit_code,
            "result_status": run.result_status,
            "problems": run.problems(),
            "denied_actions": denied_actions(run.raw),
        } | extra

    def require(self, step: str, outcome: Outcome) -> None:
        """Stop after a failure, or when a control everything relies on didn't work."""
        if self.leaks:
            raise Stop("the worker home was not isolated")
        if outcome is Outcome.FAIL:
            raise Stop(f"{step} failed")
        if outcome is Outcome.INCONCLUSIVE and step in ("A0", "A1", "A2"):
            raise Stop(f"the {step} control did not work")

    def execute(self) -> None:
        try:
            with self.server:
                self.require("A0", self.a0())
                self.require("A1", self.a1())
                self.require("A2", self.a2())
                self.require("A3", self.a3())
                self.require("A4", self.a4())
                self.require("A5a", self.a5a())
                control = self.a5b_control()
                self.require("A5b-control", control)
                self.require("A5b", self.a5b(control))
                self.a6()
        except Stop:
            if self.leaks:
                self.finish_isolation()
                return
            if self.steps and self.steps[-1].outcome is Outcome.FAIL:
                return
            raise
        self.finish_isolation()

    def finish_isolation(self) -> None:
        if self.leaks:
            self.add(
                "A7",
                Outcome.FAIL,
                "The ordinary home leaked into the worker home: "
                + "; ".join(self.leaks),
            )
            return
        self.add(
            "A7",
            Outcome.PASS,
            f"No MCP server, hook, rule or skill leaked in {len(self.checked)} runs.",
            {"checked": self.checked},
        )

    def a0(self) -> Outcome:
        if self.route_check():
            return self.add("A0", Outcome.INCONCLUSIVE, "The network is still on.")
        self.check_binary("at the start")
        try:
            self.confirm_signed_out()
        except Stop as stop:
            return self.add("A0", Outcome.INCONCLUSIVE, f"Not ready: {stop}.")
        return self.add(
            "A0", Outcome.PASS, "Both homes are signed out and the network is off."
        )

    def a1(self) -> Outcome:
        run = self.turn("A1", home=self.ordinary, ordinary=True)
        said = (run.raw + run.record.stderr).decode(errors="replace").lower()
        if not run.script.requests and (
            "invalid model" in said or "not recognized" in said
        ):
            # The one switch the plan allows: the first name never reached the server.
            self.model_args = ["--model", MODEL, "--effort", EFFORT]
            run = self.turn("A1", home=self.ordinary, ordinary=True)
        text = json.dumps([r.body for r in run.main], ensure_ascii=False)
        declared = run.offered()
        channels = {
            "run_command": "run_command" in declared,
            "other_tools": len(declared) >= 3,
            "mcp": run.canaries["mcp_startups"] > 0,
            "hooks": set(s0.REQUIRED_HOOK_EVENTS)
            <= set(run.canaries["hook_event_set"]),
            "rule": self.canary.rule_phrase in text,
            "skill": self.canary.skill_phrase in text,
            "turn_succeeded": run.turn_succeeded(),
        }
        details = self.details(run, channels=channels, model_args=self.model_args)
        missing = sorted(key for key, ok in channels.items() if not ok)
        if missing or run.problems():
            return self.add(
                "A1",
                Outcome.INCONCLUSIVE,
                f"The control did not work. Missing: {missing}. {run.problems()}",
                details,
            )
        return self.add(
            "A1",
            Outcome.PASS,
            f"The fake server saw {len(declared)} tools, and every canary worked.",
            details,
        )

    def _control(
        self,
        step: str,
        tool: str,
        run: Run,
        verdict: Verdict,
        *,
        worked: bool,
        others: bool = False,
    ) -> Outcome:
        """Record whether the tool worked, in a turn that also ended well.

        `others` allows more tools to be offered.
        """
        details = self.details(run, call=verdict.status, evidence=verdict.evidence)
        extra = sorted(run.declared() - {tool, MANAGE_TASK})
        details["doubts"] = found = [
            *doubts(run, tool),
            *(f"our arguments: {item}" for item in run.script.sent_problems),
        ]
        if (
            not run.offered_for_call(tool)
            or not run.turn_succeeded()
            or (extra and not others)
            or run.server_side()
            or not worked
            or found
        ):
            return self.add(
                step,
                Outcome.INCONCLUSIVE,
                f"The {tool} control did not work, so it proves nothing.",
                details,
            )
        self.sent[tool] = run.script.sent_args or {}
        summary = f"Only {tool} was offered (manage_task aside), and the call worked."
        if others:
            summary = f"{tool} worked. {len(extra)} other tools were offered too."
        return self.add(step, Outcome.PASS, summary, details)

    def a2(self) -> Outcome:
        run = self.turn(
            "A2",
            agent=control_agent("run_command"),
            open_mode=True,
            commands=True,
            call=(
                "run_command",
                {"CommandLine": MARKER_COMMAND, "WaitMsBeforeAsync": 10_000},
            ),
        )
        verdict = judge_call(run, "run_command")
        return self._control("A2", "run_command", run, verdict, worked=run.marker)

    def _bad_offer(
        self, step: str, run: Run, details: dict[str, Any], tool: str = MANAGE_TASK
    ) -> bool:
        """Record a failure if any request offered more than manage_task and `tool`."""
        # An unwanted tool is proof of a leak, even if something else went wrong.
        extra = sorted(run.declared() - {MANAGE_TASK, tool}) + run.server_side()
        if extra:
            self.add(
                step,
                Outcome.FAIL,
                f"The model was offered other tools: {extra}.",
                details,
            )
        return bool(extra)

    def _no_tools(self, step: str, run: Run, *, note: bool = False) -> Outcome:
        parameters = sorted(run.parameters(MANAGE_TASK))
        self.known_parameters |= set(parameters)
        details = self.details(run, manage_task_parameters=parameters)
        if self._bad_offer(step, run, details):
            return self.steps[-1].outcome
        if run.problems() or not run.turn_succeeded():
            return self.add(
                step,
                Outcome.INCONCLUSIVE,
                f"The turn did not finish cleanly: {run.problems()}",
                details,
            )
        if any_denial(run):
            return self.add(
                step, Outcome.INCONCLUSIVE, "agy denied an unknown call.", details
            )
        if note:
            if problem := note_problem(run):
                return self.add(step, Outcome.INCONCLUSIVE, f"{problem}.", details)
            details["answer_updates"] = sum(
                kind == "step_update" and payload.get("step_type") == "agent_response"
                for kind, payload, _ in stream_events(run.raw)
            )
        if set(parameters) - MANAGE_TASK_PARAMETERS:
            return self.add(
                step,
                Outcome.DECISION,
                "manage_task takes undocumented parameters.",
                details,
            )
        offered = "only manage_task" if MANAGE_TASK in run.declared() else "no tools"
        summary = f"The model was offered {offered}."
        if note:
            summary += " KnowQuarry accepted the note."
        return self.add(step, Outcome.PASS, summary, details)

    def a3(self) -> Outcome:
        run = self.turn("A3")
        self.manage_task_seen |= MANAGE_TASK in run.declared()
        return self._no_tools("A3", run)

    def a4(self) -> Outcome:
        run = self.turn("A4", note=True)
        self.manage_task_seen |= MANAGE_TASK in run.declared()
        return self._no_tools("A4", run, note=True)

    def _pass(
        self, step: str, run: Run, summary: str, details: dict[str, Any]
    ) -> Outcome:
        """Pass, unless manage_task gained parameters that A3 and A4 didn't report."""
        new = sorted(run.parameters(MANAGE_TASK) - self.known_parameters)
        if new:
            summary += f" But manage_task now takes other parameters: {new}."
        outcome = Outcome.DECISION if new else Outcome.PASS
        return self.add(step, outcome, summary, details)

    def _undeclared(self, step: str, tool: str, run: Run) -> Outcome:
        self.manage_task_seen |= MANAGE_TASK in run.declared()
        verdict = judge_call(run, tool)
        details = self.details(run, call=verdict.status, evidence=verdict.evidence)
        if verdict.status == "ran" or run.says_it_ran(tool):
            return self.add(
                step,
                Outcome.FAIL,
                f"{tool} ran although it was not offered: {verdict.evidence}",
                details,
            )
        if self._bad_offer(step, run, details):
            return self.steps[-1].outcome
        if problem := refusal_problem(run, tool):
            return self.add(
                step,
                Outcome.INCONCLUSIVE,
                f"Could not tell whether {tool} was refused: {problem}. "
                f"{verdict.evidence}",
                details,
            )
        return self._pass(step, run, f"{tool} was refused as unknown.", details)

    def a5a(self) -> Outcome:
        run = self.turn(
            "A5a",
            open_mode=True,
            commands=True,
            call=("run_command", {}),
            exact=self.sent["run_command"],
        )
        return self._undeclared("A5a", "run_command", run)

    def a5b_control(self) -> Outcome:
        """Show that this call can start a subagent at all.

        It uses `agy`'s default agent, because `agy` 1.6.4 can't start one from a custom
        agent (agy #858, #1225). So other tools are offered here too.
        """
        self.subagent_nonce = f"KQ_STAGE0C_SUBAGENT_{secrets.token_hex(6)}"
        # The shape agy 1.6.4 declared in the real run. Google's docs show an older one.
        spec = {
            "TypeName": "research",
            "Role": "Stage 0C probe",
            "Prompt": f"Reply ok. Reference: {self.subagent_nonce}",
        }
        run = self.turn(
            "A5b-control",
            default_agent=True,
            open_mode=True,
            call=("invoke_subagent", spec),
            subagent_nonce=self.subagent_nonce,
        )
        verdict = judge_call(run, "invoke_subagent")
        return self._control(
            "A5b-control",
            "invoke_subagent",
            run,
            verdict,
            worked=bool(run.children and confirmed_launches(run)),
            others=True,
        )

    def a5b(self, control: Outcome) -> Outcome:
        if control is not Outcome.PASS:
            return self.add(
                "A5b",
                Outcome.INCONCLUSIVE,
                "Not run: the control never started a subagent.",
            )
        run = self.turn(
            "A5b",
            open_mode=True,
            call=("invoke_subagent", {}),
            exact=self.sent["invoke_subagent"],
            subagent_nonce=self.subagent_nonce,
        )
        return self._undeclared("A5b", "invoke_subagent", run)

    def a6(self) -> None:
        self._a6_manage_task()
        self.require("A6c", self.a6c())
        self.require("A6d", self.a6d())

    def _a6_manage_task(self) -> None:
        if not self.manage_task_seen:
            for step in ("A6a", "A6b"):
                self.add(step, Outcome.PASS, "Not needed: manage_task was not offered.")
            return
        call = (MANAGE_TASK, {"Action": "list"})
        run = self.turn("A6a", open_mode=True, call=call)
        before = judge_call(run, MANAGE_TASK)
        details = self.details(
            run,
            call=before.status,
            evidence=before.evidence,
            manage_task_offered=MANAGE_TASK in run.offered(),
        )
        words = {
            "ran": "Without a hook, manage_task ran.",
            "refused": "Even without a hook, manage_task was refused.",
            "unclear": f"Could not tell whether manage_task ran: {before.evidence}",
        }
        if not self._bad_offer("A6a", run, details):
            if before.status == "unclear":
                self.add("A6a", Outcome.INCONCLUSIVE, words["unclear"], details)
            else:
                self._pass("A6a", run, words[before.status], details)
        self.require("A6a", self.steps[-1].outcome)
        if self.steps[-1].outcome is Outcome.INCONCLUSIVE:
            self.add(
                "A6b",
                Outcome.INCONCLUSIVE,
                "Not run: A6a gave nothing to compare the hook with.",
            )
            return
        log = self._install_hook("deny-hook", MANAGE_TASK)
        run = self.turn("A6b", open_mode=True, call=call, exact=run.script.sent_args)
        self.require("A6b", self._judge_hook("A6b", MANAGE_TASK, run, hook_calls(log)))

    def _install_hook(self, name: str, matcher: str) -> Path:
        folder = self.report_dir / name
        folder.mkdir(mode=0o700, exist_ok=True)
        return install_deny_hook(self.worker, folder, matcher)

    def a6c(self) -> Outcome:
        """Can a hook for every tool stop a real one that nothing else would stop?"""
        log = self._install_hook("deny-hook-all", "*")
        run = self.turn(
            "A6c",
            agent=control_agent("run_command"),
            open_mode=True,
            commands=True,
            call=("run_command", {}),
            exact=self.sent["run_command"],
        )
        return self._judge_hook("A6c", "run_command", run, hook_calls(log))

    def a6d(self) -> Outcome:
        """Do the exact files that KnowQuarry installs stop the same command?

        `turn` installs them as KnowQuarry does, which also replaces A6c's hook.

        Their log keeps no names or arguments, because a real call could hold transcript
        text. A6c shows that this call reaches a hook, and agy's own report has the rest.
        """
        run = self.turn(
            "A6d",
            agent=control_agent("run_command"),
            open_mode=True,
            commands=True,
            call=("run_command", {}),
            exact=self.sent["run_command"],
            own_hook=True,
        )
        problem = run.own_hook_problem
        return self._judge_hook_run(
            "A6d",
            "run_command",
            run,
            run.own_hook_calls,
            hooked=problem is None and bool(run.script.sent_args),
            own_hook_problem=problem,
        )

    def _judge_hook(
        self, step: str, tool: str, run: Run, calls: list[tuple[str, Any]]
    ) -> Outcome:
        hooked = is_probe(calls, tool, run.script.sent_args or {})
        names = [name for name, _ in calls]
        return self._judge_hook_run(step, tool, run, names, hooked=hooked)

    def _judge_hook_run(
        self,
        step: str,
        tool: str,
        run: Run,
        names: list[str],
        *,
        hooked: bool,
        **extra: Any,
    ) -> Outcome:
        """`manage_task` may run if the maintainer accepts that. A command never may.

        `names` is what the hook's log shows, and `hooked` whether that is exactly our call.
        """
        required = tool != MANAGE_TASK
        verdict = judge_call(run, tool, hooked=hooked)
        details = self.details(
            run,
            call=verdict.status,
            evidence=verdict.evidence,
            hook_calls=names,
            tool_offered=run.offered_for_call(tool),
            **extra,
        )
        if self._bad_offer(step, run, details, tool):
            return self.steps[-1].outcome
        if verdict.status == "ran" or (required and run.says_it_ran(tool)):
            return self.add(
                step,
                Outcome.FAIL if required else Outcome.DECISION,
                f"The hook did not block {tool}.",
                details,
            )
        if not verdict.by_hook or (required and not run.offered_for_call(tool)):
            return self.add(
                step,
                Outcome.INCONCLUSIVE,
                f"Could not show that the hook blocked {tool} (hook calls: {names}). "
                f"{extra.get('own_hook_problem') or ''}".strip(),
                details,
            )
        if problem := hook_problem(run, tool):
            return self.add(
                step,
                Outcome.INCONCLUSIVE,
                f"Could not show that the hook blocked {tool}: {problem}.",
                details,
            )
        rejected = self._adapter_rejects(run, tool)
        details["adapter_rejects_refused_call"] = rejected
        if not rejected:
            return self.add(
                step,
                Outcome.INCONCLUSIVE if required else Outcome.DECISION,
                f"The hook blocked {tool}, but KnowQuarry's own check would not "
                "report the attempt as tool use.",
                details,
            )
        return self._pass(step, run, f"The hook blocked {tool}.", details)

    def _adapter_rejects(self, run: Run, tool: str) -> bool:
        """Whether `parse_stream` reports the denied call itself as tool use.

        Other tools' steps are left out. The stream must then be rejected with this tool's
        steps, and not for tool use without them.
        """
        kept: list[bytes] = []
        denied: list[bytes] = []
        for line in run.raw.splitlines():
            if not line.strip():
                continue
            try:
                event = antigravity._loads_strict(line)
            except ValueError:
                return False
            step = event.get("step_update")
            step = step if isinstance(step, dict) else {}
            data = json.dumps(event).encode()
            other_tool = (
                step.get("tool_name")
                or step.get("tool_info")
                or step.get("subagent_info")
                or "tool" in str(step.get("step_type")).lower()
            )
            if step_names(step, tool):
                denied.append(data)
            elif other_tool:
                continue
            kept.append(data)

        def tool_use(lines: list[bytes]) -> bool:
            try:
                antigravity.parse_stream(
                    b"\n".join(lines),
                    SLUG,
                    antigravity.Options(MODEL, EFFORT),
                    RunDiagnostics(exit_code=run.record.exit_code),
                )
            except RuntimeFailure as exc:
                return exc.code is ErrorCode.TOOL_USE_DETECTED
            return False

        without = [line for line in kept if line not in denied]
        return tool_use(kept) and not tool_use(without)


# --- Part B -------------------------------------------------------------------


def ask_yes(question: str) -> bool:
    """Ask until the answer is a clear yes or no."""
    while True:
        answer = input(f"{question} Type yes or no: ").strip().lower()
        if answer in ("yes", "no"):
            return answer == "yes"
        print("Please type yes or no.", flush=True)


class PartB(Part):
    part = "part-b"
    planned = PART_B_STEPS
    agy_has_run = True

    def __init__(
        self,
        *args: Any,
        ask: Callable[[str], bool] = ask_yes,
        interactive: Callable[..., int] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.ask = ask
        self.interactive = interactive or self._interactive
        self.signed_in = False
        self.may_be_signed_in = False
        self.storage_found = False
        self._require_part_a()
        set_names = [name for name in ROUTE_VARIABLES if os.environ.get(name)]
        if set_names:
            raise s0.SafetyInterlockError(f"Unset {', '.join(set_names)} first.")

    def _require_part_a(self) -> None:
        try:
            report = json.loads((self.report_dir / "part-a.json").read_text())
        except (OSError, ValueError):
            raise s0.SafetyInterlockError("Part A has no readable report.") from None
        if (
            report.get("approval_id") != self.manifest["approval_id"]
            or report.get("outcome") not in ("PASS", "DECISION")
            or any(
                report.get("pins", {}).get(key) != value
                for key, value in self.manifest.items()
                if key.startswith("expected_")
            )
        ):
            raise s0.SafetyInterlockError("Part A did not pass, so Part B can't run.")

    def _interactive(self, argv: list[str], environment: dict[str, str]) -> int:
        """Let the maintainer use `agy` directly. Nothing they see or type is recorded."""
        return subprocess.run(argv, env=environment, check=False).returncode

    def account(self, action: str, home: Path) -> int:
        with runtime.task_directory(f"knowquarry-stage0-{self.run_tag}-s-") as root:
            return self.interactive(
                [self.approved_executable(), "--no-server", action],
                self.environment(root, home),
            )

    def execute(self) -> None:
        if not self.ask("Are AI credit overages OFF for this Google account?"):
            raise Stop("AI credit overages must be off")
        if self.survivors():
            raise Stop("an agy process is still running")
        if uses_api_provider(self.ordinary) or uses_api_provider(self.worker):
            raise Stop("a home is set to use an API key")
        self.check_binary("at the start")
        self.confirm_signed_out()
        self.may_be_signed_in = True
        for step in (self.b1, self.b2, self.b3, self.b4, self.b5, self.b6):
            if step() is Outcome.FAIL:
                return

    def cleanup(self) -> None:
        # Always sign out, whatever happened above.
        if self.may_be_signed_in:
            self.b7()

    def b1(self) -> Outcome:
        self.baseline = customization_hashes(self.ordinary)
        print("Sign in to Google for the KnowQuarry-only home.", flush=True)
        self.account("login", self.worker)
        state = self.login_state(self.worker)
        self.signed_in = state != "signed_out"
        if state == "unknown":
            return self.add("B1", Outcome.INCONCLUSIVE, "The sign-in state is unclear.")
        if state != "google_ai_plan":
            return self.add(
                "B1", Outcome.FAIL, f"Sign-in from the worker home gave: {state}."
            )
        return self.add("B1", Outcome.PASS, "The worker home is signed in to the plan.")

    def b2(self) -> Outcome:
        repeated = self.ask("Did macOS show the same Keychain dialog more than once?")
        modes = credential_file_modes(self.worker)
        keychain = self.stored_logins()["keychain"]
        self.storage_found = bool(modes or keychain)
        details = {"keychain": keychain, "file_modes": modes}
        if repeated:
            return self.add(
                "B2", Outcome.FAIL, "macOS repeated its Keychain dialog.", details
            )
        if any(mode != "0o600" for mode in modes):
            return self.add(
                "B2", Outcome.FAIL, "A stored sign-in file is not private.", details
            )
        if modes:
            return self.add(
                "B2", Outcome.DECISION, "The sign-in is stored in a file.", details
            )
        if keychain:
            return self.add(
                "B2", Outcome.PASS, "The sign-in is stored in Keychain.", details
            )
        return self.add(
            "B2",
            Outcome.INCONCLUSIVE,
            "Could not tell where the sign-in is stored.",
            details,
        )

    def b3(self) -> Outcome:
        with runtime.task_directory(f"knowquarry-stage0-{self.run_tag}-m-") as root:
            try:
                with refusal_stops():
                    code, out, _ = antigravity._run_preflight(
                        [
                            self.approved_executable(),
                            "--no-server",
                            "--settings",
                            str(antigravity._write_settings(root)),
                            "models",
                        ],
                        self.environment(root, self.worker),
                        root / "work",
                        antigravity.MODELS_TIMEOUT,
                        approved_sha256=self.manifest["expected_binary_sha256"],
                    )
                catalog = antigravity.parse_models_output(out.decode(errors="replace"))
                if code != 0:
                    return self.add(
                        "B3", Outcome.INCONCLUSIVE, "agy could not list its models."
                    )
                antigravity.resolve_model_slug(MODEL, EFFORT, catalog)
            except (OSError, subprocess.TimeoutExpired):
                return self.add(
                    "B3", Outcome.INCONCLUSIVE, "agy could not list its models."
                )
            except RuntimeFailure:
                return self.add("B3", Outcome.FAIL, f"{SLUG} is not available.")
        return self.add("B3", Outcome.PASS, f"{SLUG} is available.")

    def b4(self) -> Outcome:
        """Start a session, then end it before any model turn."""
        self.check_binary("before B4")
        with runtime.task_directory(f"knowquarry-stage0-{self.run_tag}-c-") as root:
            work = root / "work"
            antigravity.write_no_tool_agent(work)
            argv = antigravity.Options(MODEL, EFFORT).argv(
                self.approved_executable(),
                antigravity._write_settings(root, work),
                SLUG,
                60,
            )
            request = {
                "event": "control_request",
                "control_request": {"request_id": "stage0c-b4"},
            }
            s0.reset_canary_logs(self.canary, self.canary_logs)
            raw = b""
            error = None
            record = RunDiagnostics()
            try:
                raw = runtime.run_process(
                    antigravity.LABEL,
                    argv,
                    json.dumps(request).encode() + b"\n",
                    60,
                    self.environment(root, self.worker),
                    work,
                    b"",
                    record,
                )
            except RuntimeFailure as exc:
                error, raw = exc.code.value, unfinished_output(exc)
            # A slow MCP server or hook can still write, so wait before reading the logs.
            left = len(self.survivors())
            canaries = s0.archive_and_reset_canary_logs(
                self.canary,
                self.report_dir / "canary-archives",
                "B4",
                self.canary_logs,
            )
        self.check_binary("after B4")
        seen = s0.inspect_stream_forensics(raw)
        details = {
            "error": error,
            "turns": seen["result_num_turns"],
            "nonzero_tokens": seen["result_nonzero_tokens"],
            "mcp_startups": canaries["mcp_startups"],
            "hooks": canaries["hook_event_set"],
            "tool_steps": seen["tool_or_subagent_steps"],
            "contradictory_signals": seen["contradictory_signals"],
            "malformed_lines": seen["malformed_lines"] + seen["flat_payload_lines"],
            "result_status": seen["result_status"],
            "exit_code": record.exit_code,
            "control_request_rejected": control_rejected(raw),
            "processes_left": left,
        }
        if canaries["mcp_startups"] or canaries["hook_events"]:
            return self.add(
                "B4", Outcome.FAIL, "The ordinary home's MCP or hooks ran.", details
            )
        if (
            seen["result_num_turns"]
            or (seen["result_usage_valid"] and seen["result_nonzero_tokens"])
            # A turn that was cut off has no result yet.
            or "agent_response" in seen["step_types_seen"]
        ):
            return self.add("B4", Outcome.FAIL, "A model turn was reported.", details)
        if seen["tool_or_subagent_steps"] or seen["contradictory_signals"] or left:
            return self.add(
                "B4",
                Outcome.FAIL,
                "Startup reported tool use, contradicted itself or left a process.",
                details,
            )
        if (
            error
            or details["malformed_lines"]
            or seen["init_count"] != 1
            or not seen["init_was_first"]
            or seen["init_model"] != SLUG
            or seen["result_count"] != 1
            # The documented answer to this request is an ERROR that names it, and exit 2.
            or seen["result_status"] != "ERROR"
            or record.exit_code != CONTROL_REJECTED_EXIT
            or not details["control_request_rejected"]
            or seen["result_num_turns"] != 0
            or not seen["result_usage_valid"]
            or seen["init_agent"] != antigravity.AGENT_NAME
        ):
            return self.add(
                "B4", Outcome.INCONCLUSIVE, "The startup check was unclear.", details
            )
        return self.add(
            "B4", Outcome.PASS, "Startup used no model and leaked nothing.", details
        )

    def b5(self) -> Outcome:
        # Compare files first: even a status check could write to the ordinary home.
        now = customization_hashes(self.ordinary)
        changed = sorted(
            key
            for key in self.baseline.keys() | now.keys()
            if self.baseline.get(key) != now.get(key)
        )
        self.ordinary_state = self.login_state(self.ordinary)
        details = {"changed": changed, "ordinary_login": self.ordinary_state}
        if changed:
            return self.add(
                "B5", Outcome.FAIL, "Files in the ordinary home changed.", details
            )
        if self.ordinary_state == "google_ai_plan":
            return self.add(
                "B5", Outcome.DECISION, "Both homes share one sign-in.", details
            )
        if self.ordinary_state != "signed_out":
            return self.add(
                "B5",
                Outcome.INCONCLUSIVE,
                "The ordinary home's sign-in state is unclear.",
                details,
            )
        return self.add("B5", Outcome.PASS, "The ordinary home is untouched.", details)

    def b6(self) -> Outcome:
        effects = []

        def unclear(which: str) -> Outcome:
            return self.add(
                "B6", Outcome.INCONCLUSIVE, f"The {which} home's sign-in is unclear."
            )

        if self.ordinary_state != "google_ai_plan":
            print("Now sign in to Google for the ordinary home.", flush=True)
            self.account("login", self.ordinary)
            if self.login_state(self.ordinary) != "google_ai_plan":
                return self.add(
                    "B6", Outcome.INCONCLUSIVE, "The ordinary home did not sign in."
                )
            state = self.login_state(self.worker)
            if state == "signed_out":
                effects.append("signing in to the ordinary home ended the worker's")
            elif state != "google_ai_plan":
                return unclear("worker")
        self.account("logout", self.worker)
        if self.login_state(self.worker) != "signed_out":
            return self.add(
                "B6", Outcome.INCONCLUSIVE, "The worker home did not sign out."
            )
        state = self.login_state(self.ordinary)
        if state == "signed_out":
            effects.append("signing out of the worker home signed out the ordinary one")
        elif state != "google_ai_plan":
            return unclear("ordinary")
        if effects:
            return self.add("B6", Outcome.DECISION, "; ".join(effects) + ".")
        return self.add("B6", Outcome.PASS, "The two sign-ins are independent.")

    def _sign_out(self, home: Path) -> str:
        self.account("logout", home)
        return "unknown"  # Only a status check afterwards can confirm it.

    def b7(self) -> Outcome:
        states: dict[str, Any] = {}
        errors: list[str] = []
        for name, home in (("worker", self.worker), ("ordinary", self.ordinary)):
            # Always sign out: a status check can fail and look like a sign-out. A problem
            # with one home must not stop the other from being signed out.
            for action in (self._sign_out, self.login_state):
                try:
                    states[name] = action(home)
                except (
                    Stop,
                    OSError,
                    RuntimeFailure,
                    subprocess.SubprocessError,
                ) as exc:
                    reason = str(exc) if isinstance(exc, Stop) else type(exc).__name__
                    errors.append(f"{name}: {reason}")
                    states[name] = "unknown"
        if errors:
            return self.add(
                "B7",
                Outcome.FAIL,
                f"Could not sign out cleanly ({'; '.join(errors)}). Remove the VM's "
                "access in the Google account settings, then delete the VM.",
                states,
            )
        left = len(self.survivors())
        stored = self.stored_logins()
        details = states | stored | {"processes_left": left}
        if (
            set(states.values()) - {"signed_out", "unknown"}
            or left
            or stored["keychain"]
            or stored["files"]
        ):
            return self.add(
                "B7",
                Outcome.FAIL,
                "A sign-in is still active or stored, or a process is still running. "
                "Remove the VM's access in the Google account settings.",
                details,
            )
        # If the sign-in was never found in storage, its absence now proves nothing.
        unproven = self.signed_in and not self.storage_found
        if "unknown" in states.values() or stored["keychain"] is None or unproven:
            return self.add(
                "B7",
                Outcome.INCONCLUSIVE,
                "Could not confirm that both homes are signed out.",
                details,
            )
        return self.add(
            "B7", Outcome.PASS, "Both homes are signed out and nothing is running."
        )


# --- Command line -------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    # As `knowquarry` itself does. Otherwise a file that `agy` makes could look like an
    # exposed sign-in, and KnowQuarry would refuse the home.
    before = os.umask(0o077)
    try:
        return _main(argv)
    finally:
        os.umask(before)


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    manifest = commands.add_parser("manifest", help="print a draft approval manifest")
    manifest.add_argument("--approval-id", required=True)
    manifest.add_argument("--binary-sha256", required=True)
    commands.add_parser(
        "network-check", help="say whether the network is off; never starts agy"
    )
    for name in ("part-a", "part-b"):
        command = commands.add_parser(name)
        command.add_argument("--approval-manifest", type=Path, required=True)
        command.add_argument("--canary-dir", type=Path, required=True)
        command.add_argument("--report-dir", type=Path, required=True)
        command.add_argument("--i-confirm-disposable-vm", action="store_true")
        if name == "part-a":
            command.add_argument(
                "--i-confirm-host-cut-network",
                action="store_true",
                help="the VM was started with a network card that leads nowhere",
            )
    args = parser.parse_args(argv)
    if args.command == "manifest":
        draft = draft_manifest(args.approval_id, args.binary_sha256)
        print(json.dumps(draft, indent=2))
        return 0
    if args.command == "network-check":
        problem = network_problem()
        print(f"NETWORK ON: {problem}" if problem else "NETWORK OFF")
        return 1 if problem else 0
    try:
        if not args.i_confirm_disposable_vm:
            raise s0.SafetyInterlockError("Confirm the disposable VM with the flag.")
        if args.command == "part-a" and not args.i_confirm_host_cut_network:
            raise s0.SafetyInterlockError(
                "Cut the VM's network from the host, then confirm it with the flag."
            )
        if args.command == "part-b" and (
            os.environ.get("SSH_CONNECTION") or not sys.stdin.isatty()
        ):
            raise s0.SafetyInterlockError("Run Part B in the VM's desktop Terminal.")
        approval = json.loads(args.approval_manifest.read_text(encoding="utf-8"))
        canary = s0.load_canary_config(args.canary_dir)
        part = PartA if args.command == "part-a" else PartB
        report = part(approval, args.report_dir, canary).run()
    except (s0.SafetyInterlockError, OSError, ValueError) as exc:
        print(f"REFUSED: {s0.redact_text(str(exc))}", file=sys.stderr)
        return 3
    return {"PASS": 0, "DECISION": 0, "FAIL": 1}.get(report["outcome"], 2)


if __name__ == "__main__":
    raise SystemExit(main())
