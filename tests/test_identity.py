"""Stored notes are reused only under the identity they were made with.

Each adapter declares that identity. These tests fail when something that can change a
result is edited, so that keeping or replacing the identity is always a decision.
"""

import inspect
from argparse import Namespace
from pathlib import Path

import pytest

from knowquarry import (
    analysis,
    antigravity,
    archive,
    claude_code,
    claude_plan,
    codex,
    runtime,
    services,
)

# The SHA-256 of each adapter file, the same in v0.2.0, v0.2.1, v0.2.2 and v0.3.0.
RELEASED = {
    "claude-code": "1b64d60d007bda208e4263171df6ec7b8cc29e6adf5ad01366ecc836f9a727ee",
    "codex": "beb85c3cbbf8885f9119a07c1bc4e16907d6e88adfb1ef7ddcf21b56ffa594b2",
}

# `claude-code` stands for the removed API-key mode and must stay as it is.
#
# What each other identity stands for. If `contract` changes, choose one:
# - Results could differ: set a new IDENTITY in the adapter, and add it here.
# - Results can't differ: keep IDENTITY and update its fingerprint, saying why.
#
# 2026-12-21, XIA-100: `analyze` became a thin caller of the task-neutral `call`, and the
# contract now also covers the shared execution code (`execution`). Identities kept:
# tests/test_runtime_golden.py replays the pre-refactor requests, results, errors and
# cache keys of both engines and finds them unchanged. Previous fingerprints:
# codex eb0e8fd9…a4f864, claude-plan/1 8040821f…a6c151c.
# 2026-12-22, XIA-109: initial Antigravity adapter contract (`antigravity/1`) frozen
# behind the `UNAVAILABLE` gate per ADR 0009. Prior `codex`, `claude-plan/1`, and
# `claude-code` identities and fingerprints are untouched.
# 2026-12-22, XIA-112: aligned `antigravity.run_task` to the shared 6-argument
# `(options, prompt, schema_object, payload, timeout, record)` interface used by
# `answers.send`, `codex.run_task`, and `claude_plan.run_task` (wire payload unchanged,
# still unreleased behind `UNAVAILABLE`). Previous fingerprint: 6a81b677…be11d7.
# 2026-12-22, XIA-112 corrective revision: updated `antigravity.parse_stream` to the
# documented nested `stream-json` payload contract (MB1), required strict first-position
# `init` evidence and allowlisted event/step types (MB2), bounded CLI version support to
# [1.6.1, 1.7.0) (L3), and hardened preflight cancel/group-kill/`--no-server` (L7).
# Still unreleased behind `UNAVAILABLE`; prior `codex`, `claude-plan/1`, and `claude-code`
# identities and fingerprints remain untouched. Previous fingerprint: 725ea48a…f22685.
# 2026-12-22, XIA-120 offline dispatch blockers: added exact `VERIFIED_VERSIONS` allowlist
# plus pre/post-run executable and version checks (L3), rejected contradictory permission,
# customization, duplicate-key, conversation-ID, and post-result stream evidence (L9),
# escaped `<` as `\u003c` inside untrusted input JSON (Section D), and kept `UNAVAILABLE`
# active (zero published Antigravity notes exist). Prior `codex`, `claude-plan/1`, and
# `claude-code` identities and fingerprints remain byte-identical. Previous fingerprint:
# 35b315f6…6d120ea.
# 2026-12-22, XIA-120 corrective revision (PR #69 review): accepted documented
# `json_schema` object in `init` and `result` (matching `expected_schema`, B1),
# removed unsafe post-reap `killpg` cleanup (B2), and narrowed provisional billing
# matching to reject upgrade/marketing text (deferred to Stage 0A). Still unreleased
# behind `UNAVAILABLE`; prior `codex`, `claude-plan/1`, and `claude-code` identities
# and fingerprints remain byte-identical. Previous fingerprint: 016adfa8…d0eb22.
# 2026-12-25, XIA-120 personal-use amendment (ADR 0009): added
# `AGY_CLI_DISABLE_AUTO_UPDATE="true"` to `antigravity.environment_for`, updated
# `VERIFIED_VERSIONS` to Stage 0B target `("1.6.3",)`, and aligned `_classify_usage`
# with the personal-use billing policy plus expired/inactive plan rejection. Still
# unreleased behind `UNAVAILABLE` (zero published Antigravity notes exist); prior
# `codex`, `claude-plan/1`, and `claude-code` identities and fingerprints remain
# byte-identical. Previous fingerprint: d6483de7…5e6482.
# 2026-12-27, XIA-120 answer as plain JSON (`stage0c-002` finding): `agy` 1.6.4 returns no
# structured output without tools, so `--json-schema` is gone, the prompt ends with the
# schema, and `parse_stream` reads the whole `result.response` under strict step rules.
# The identity stays: still unreleased behind `UNAVAILABLE`, and no live note was ever
# made with it. The other identities and fingerprints are unchanged. Previous
# fingerprint: a3d2cc99…17883c.
# 2026-12-28, XIA-120 review follow-up: a huge duration no longer hides a reported error,
# and step values of the wrong type are dropped early. Neither changes a request or an
# accepted answer, so the identity stays. The fingerprint now also covers the lists of
# allowed events, steps and fields. Previous fingerprint: 8bd87f82…8e600b.
# 2026-12-29, XIA-120 separate home and tool hook: `agy` runs in a home that only
# KnowQuarry uses, a hook denies every tool, and the names in `init.tools` no longer count
# as evidence (`stage0c-005`). The identity stays: still unreleased behind `UNAVAILABLE`,
# and no live note was ever made with it. The fingerprint now also covers the home and the
# hook. The other identities and fingerprints are unchanged. Previous fingerprint:
# 9c12ab7d…a4fdf66.
# 2026-12-30, XIA-120 switch and pinned file: `run_task` uses the file named in the
# maintainer's switch and checks it before every start. The request, the environment and
# the answer checks stay the same, so the identity stays. The other identities and
# fingerprints are unchanged. Previous fingerprint: 68f63027…89c9b7.
# 2026-12-30, XIA-120 deleted copies: `open_home` deletes the requests and answers that `agy`
# saved. The request and the answer checks stay the same, so the identity stays. The other
# identities and fingerprints are unchanged. Previous fingerprint: 56b881f4…59aa78d.
# 2026-12-31, XIA-120 cached copy: `open_home` also deletes `cache/conversation_metadata.json`.
# The request and the answer checks stay the same, so the identity stays. The other
# identities and fingerprints are unchanged. Previous fingerprint: b050eb89…e605676.
CONTRACTS = {
    RELEASED[
        "codex"
    ]: "13f6786fb065cd5a25182deca451f214d5a3b6b54da5dccdc883a8463704286c",
    "claude-plan/1": "7ff35231b9aee59dcd04c0f82acc1ed716a178e1124f759c430261fcc8eea125",
    "antigravity/1": "fa6d37a0cb0ddb3b81170e9f37e7e5f5aea2c4ded48302fc18d938bf4122b248",
}


def execution(adapter):
    """The code every request runs through, notes included (XIA-100): the note wrapper,
    the task call, the one execution path, request preparation and answer parsing."""
    parse = {
        claude_plan: claude_code.read_result,
        codex: codex.parse_events,
        antigravity: antigravity.parse_stream,
    }[adapter]
    return [
        inspect.getsource(adapter.call),
        inspect.getsource(adapter.run_task),
        inspect.getsource(runtime.Task),
        inspect.getsource(parse),
    ]


def contract(adapter):
    """Everything an adapter decides about a request that can change its answer."""
    if adapter is antigravity:
        return [
            adapter.RULES,
            adapter.TASK_RULES,
            adapter.RESPONSE_SCHEMA,
            adapter.AGENT_NAME,
            adapter.NO_TOOL_AGENT_BODY,
            adapter.Options("gemini-4-neon", "medium").argv(
                "agy", "SETTINGS", "gemini-4-neon-medium", 600
            ),
            adapter.transient_settings(Path("WORK")),
            inspect.getsource(adapter.write_no_tool_agent),
            inspect.getsource(adapter.environment_for),
            inspect.getsource(adapter.worker_home),
            inspect.getsource(adapter.home_problem),
            adapter.CUSTOMIZATIONS,
            inspect.getsource(adapter._turn_credits_off),
            inspect.getsource(adapter.credits_problem),
            adapter.CREDIT_SETTINGS,
            inspect.getsource(adapter.open_home),
            inspect.getsource(adapter.delete_copies),
            inspect.getsource(adapter._is_users_home),
            inspect.getsource(adapter._delete_copy),
            adapter.SAVED_COPIES,
            inspect.getsource(adapter.ready_home),
            inspect.getsource(adapter._hook_files),
            [adapter.HOOKS_FILE, adapter.HOOK_SCRIPT, adapter.HOOK_LOG],
            adapter.HOOK_REPLY,
            inspect.getsource(adapter.install_hook),
            inspect.getsource(adapter.hook_failure),
            inspect.getsource(adapter.valid_tool_list),
            inspect.getsource(adapter.analyze),
            inspect.getsource(adapter._stream_input),
            inspect.getsource(adapter.prepare),
            inspect.getsource(adapter.schema_block),
            adapter.SCHEMA_REQUEST,
            inspect.getsource(adapter._check_prompt),
            inspect.getsource(adapter._steps_problem),
            inspect.getsource(adapter._answer),
            inspect.getsource(adapter._loads_strict),
            inspect.getsource(adapter._loads_answer),
            inspect.getsource(adapter._no_duplicate_keys),
            inspect.getsource(adapter._no_constants),
            inspect.getsource(adapter._finite),
            adapter.RESPONSE_LIMIT,
            adapter.STREAM_LIMIT,
            adapter.EVENT_LIMIT,
            adapter.STEP_FACTS,
            inspect.getsource(adapter._step_facts),
            inspect.getsource(adapter._has_tool_key_name),
            adapter.TOOL_KEY_FRAGMENTS,
            *(
                sorted(names)
                for names in (
                    adapter.ALLOWED_EVENTS,
                    adapter.ALLOWED_STEP_TYPES,
                    adapter.TOOL_STEP_TYPES,
                    adapter.ALLOWED_PERMISSION_MODES,
                    adapter.INIT_EMPTY_ONLY_KEYS,
                    adapter.ALLOWED_INIT_KEYS,
                    adapter.ALLOWED_STEP_KEYS,
                    adapter.ALLOWED_RESULT_KEYS,
                )
            ),
            *execution(adapter),
        ]
    if adapter is claude_plan:
        return [
            adapter.RULES,
            [
                adapter.Options(model, effort).argv("claude", "PROMPT")
                for model, effort in (("claude-test", None), ("claude-test", "medium"))
            ],
            inspect.getsource(adapter.environment_for),
            inspect.getsource(adapter.analyze),
            adapter.CONTROLS,
            *execution(adapter),
        ]
    runs = [
        codex.Options(model, auth, effort).argv(
            "codex", "WORK", "SCHEMA", "RESULT", "PROMPT"
        )
        for model, auth, effort in (
            (None, "chatgpt", None),
            ("codex-test", "api-key", "medium"),
        )
    ]
    extra = [sorted(codex.TOOL_ITEMS)]
    # The body of analyze builds the prompt, the payload and the environment.
    return [
        adapter.RULES,
        adapter.RESPONSE_SCHEMA,
        runs,
        extra,
        inspect.getsource(adapter.analyze),
        *execution(adapter),
    ]


@pytest.mark.parametrize("adapter", [codex, claude_plan, antigravity])
def test_a_changed_contract_needs_an_identity_decision(adapter):
    found = archive.digest(archive.encode(contract(adapter)))
    assert adapter.IDENTITY in CONTRACTS, "Record the new identity in CONTRACTS."
    assert CONTRACTS[adapter.IDENTITY] == found, (
        f"{adapter.__name__} changed. Decide whether stored notes may still be reused; "
        "see CONTRACTS."
    )


@pytest.mark.parametrize("provider", ["claude-code", "codex"])
def test_notes_from_released_versions_still_match(tmp_path, provider):
    source = tmp_path / "talk.txt"
    source.write_text("Released notes stay usable.")
    root = tmp_path / "workspace"
    root.mkdir()
    source_id = services.import_file(
        root, services.ImportRequest(source, title="Released")
    )
    adapter = analysis.RUNTIMES[provider]
    args = Namespace(
        source_id=source_id,
        provider=provider,
        candidate=None,
        profile="general",
        timeout=20,
        allow_remote=True,
        model="claude-test",
        auth=None,
        allow_paid_api=False,
        max_budget_usd=0.1 if provider == "claude-code" else None,
    )
    prepared = analysis.prepare(root, args, adapter, adapter.Options.from_args(args))
    manifest = prepared.manifest
    assert manifest["worker_sha256"] == RELEASED[provider]
    # The field set is part of the identity too.
    assert set(manifest) == {
        "runtime",
        "source_id",
        "profile",
        "skill_sha256",
        "request_sha256",
        "model",
        "normalization_version",
        "renderer_version",
        "response_sha256",
        "worker_sha256",
        "metadata_sha256",
        "auth_mode",
        "max_budget_usd",
    }
    assert (
        manifest["auth_mode"]
        == {"claude-code": "api-key", "codex": "chatgpt"}[provider]
    )
    assert prepared.target.name == archive.digest(archive.encode(manifest))
