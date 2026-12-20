"""Stored notes are reused only under the identity they were made with.

Each adapter declares that identity. These tests fail when something that can change a
result is edited, so that keeping or replacing the identity is always a decision.
"""

import inspect
from argparse import Namespace

import pytest

from knowquarry import analysis, archive, claude_code, codex, services

# The SHA-256 of each adapter file, the same in v0.2.0, v0.2.1, v0.2.2 and v0.3.0.
RELEASED = {
    "claude-code": "1b64d60d007bda208e4263171df6ec7b8cc29e6adf5ad01366ecc836f9a727ee",
    "codex": "beb85c3cbbf8885f9119a07c1bc4e16907d6e88adfb1ef7ddcf21b56ffa594b2",
}

# What each identity stands for. If `contract` changes, choose one:
# - Results could differ: set a new IDENTITY in the adapter, and add it here.
# - Results can't differ: keep IDENTITY and update its fingerprint, saying why.
#
# Claude Code revision 1 includes --max-turns and the retry and fallback controls added
# after v0.3.0. They only make a run fail that would have been repeated. The prompt,
# response schema, tools and isolation are those of v0.3.0.
CONTRACTS = {
    RELEASED[
        "claude-code"
    ]: "296b231fa91c97b97cc904e16d03b74be8af75597b4b9133fc990b123aa9b443",
    RELEASED[
        "codex"
    ]: "eb0e8fd9e63118b0297808971e553aa94d9aa8d07006c8dad10a22ff00a4f864",
}


def contract(adapter):
    """Everything an adapter decides about a request that can change its answer."""
    if adapter is claude_code:
        runs = [
            claude_code.Options(None, 1.0).argv("claude", "PROMPT"),
            claude_code.Options("claude-test", 1.0, "medium").argv("claude", "PROMPT"),
        ]
        extra = [claude_code.CONTROLS]
    else:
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
    ]


@pytest.mark.parametrize("adapter", [claude_code, codex])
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
