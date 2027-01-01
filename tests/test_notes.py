import json
from types import SimpleNamespace

import pytest
from legacy import extracts, preview

from knowquarry import analysis, archive, note_access, services
from knowquarry.analysis import RUNTIMES


def saved_note(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    transcript = tmp_path / "talk.vtt"
    transcript.write_text(
        "WEBVTT\n\n00:03.125 --> 00:04.500\nEvaluation checks whether the artifact meets the goal.\n"
    )
    source_id = services.import_file(
        root, services.ImportRequest(transcript, origin="https://example.test/talk")
    )
    return root, preview(root, source_id), source_id


def republish_legacy_text(note):
    # Simulate the old renderer's immutable publication without a provider call.
    legacy = "**Source claim** · [s0001 00:00:03.125](transcript.md#s0001)\n"
    note.chmod(0o600)
    note.write_text(legacy)
    sums = note.parent / "checksums.json"
    data = json.loads(sums.read_bytes())
    data[note.name] = archive.digest(note.read_bytes())
    sums.chmod(0o600)
    sums.write_bytes(archive.encode(data))
    return legacy


def test_legacy_note_reads_without_inference_or_writes(tmp_path, monkeypatch):
    root, note, source = saved_note(tmp_path)
    legacy = republish_legacy_text(note)
    before = {
        path: (path.read_bytes(), path.stat().st_mtime_ns)
        for path in root.rglob("*")
        if path.is_file()
    }

    def forbidden(*args, **kwargs):
        pytest.fail("Reading must not call analysis, publish, spawn or open a provider")

    monkeypatch.setattr(services, "analyze", forbidden)
    monkeypatch.setattr(archive, "publish", forbidden)
    monkeypatch.setattr(services.subprocess, "Popen", forbidden)
    for module in RUNTIMES.values():
        monkeypatch.setattr(module, "analyze", forbidden, raising=False)
    read = note_access.reading(root, note)
    assert read == note_access.reading(root, note)
    assert "Evaluation checks whether the artifact meets the goal." in read.markdown
    assert "https://example.test/talk" in read.markdown
    for term in ("s0001", "Source claim", "00:00:03.125", "partial", "mock", source):
        assert term not in read.markdown
    detail = note_access.evidence(root, note)
    assert "s0001 · 00:00:03.125–00:00:04.500" in detail
    assert '"coverage": "partial"' in detail and '"runtime": "mock"' in detail
    assert note.read_text() == legacy
    assert {
        path: (path.read_bytes(), path.stat().st_mtime_ns)
        for path in root.rglob("*")
        if path.is_file()
    } == before


def test_legacy_renderer_does_not_invalidate_analysis_key(tmp_path, monkeypatch):
    root, _, source = saved_note(tmp_path)
    result = tmp_path / "result.json"
    result.write_text(json.dumps(extracts(root, source)))
    request = SimpleNamespace(
        source_id=source, profile="general", timeout=10, candidate=result
    )
    note = services.analyze_source(root, request).path
    legacy = republish_legacy_text(note)

    def forbidden(*args, **kwargs):
        pytest.fail("A renderer-only change must not publish again")

    monkeypatch.setattr(analysis, "publish", forbidden)
    assert services.analyze_source(root, request).path == note
    assert note.read_text() == legacy


def test_evaluation_records_require_an_exact_analysis_match():
    from knowquarry import resources

    path = resources.evals_dir() / "run-002" / "scores.json"
    record = json.loads(path.read_bytes())
    fields = record["artifacts"]
    assert list(
        note_access._evaluations(fields["analysis_key"], fields["analysis_sha256"])
    ) == [record]
    assert not list(note_access._evaluations(fields["analysis_key"], "different"))


def test_effort_capabilities_and_provider_args(monkeypatch):
    from knowquarry import claude_code, codex

    monkeypatch.setattr(
        codex,
        "_listed_models",
        lambda: [
            {
                "model": "model-one",
                "supportedReasoningEfforts": [
                    {"reasoningEffort": "medium"},
                    {"reasoningEffort": "high"},
                    {"reasoningEffort": "unknown"},
                    None,
                ],
            }
        ],
    )
    assert codex.model_efforts("model-one") == ("medium", "high")
    assert not codex.model_efforts("unknown") and not codex.model_efforts(None)
    opts = codex.Options("model-one", "chatgpt", "medium")
    assert 'model_reasoning_effort="medium"' in opts.argv(
        "codex", "/w", "/s", "/r", "prompt"
    )
    args = claude_code.request_argv("claude", "prompt", "claude-sonnet-4-6", "medium")
    assert args[args.index("--effort") + 1] == "medium"
    assert "medium" in claude_code.model_efforts("claude-sonnet-4-6")
    assert not claude_code.model_efforts("sonnet") and not claude_code.model_efforts(
        None
    )


NOTE = {
    "schema_version": 1,
    "source_id": "local:x",
    "items": [
        {
            "section": "Walkthrough",
            "kind": "source_claim",
            "text": "A claim.",
            "refs": ["s1"],
            "span": ["s1", "s2"],
        },
        {
            "section": "Concepts",
            "kind": "explanation",
            "text": "An idea.",
            "refs": ["s1"],
        },
    ],
}
ROWS = [{"id": "s1"}, {"id": "s2"}]


def changed(position=None, **fields):
    """NOTE with fields of the note, or of one item, changed or (with `...`) removed."""
    note = json.loads(json.dumps(NOTE))
    target = note if position is None else note["items"][position]
    target.update(fields)
    for name in [name for name, value in fields.items() if value is ...]:
        del target[name]
    return note


@pytest.mark.parametrize(
    "note",
    [
        None,
        [],
        changed(items=...),
        changed(source_id=...),
        changed(extra=1),
        changed(source_id="local:y"),
        changed(schema_version="1"),
        changed(schema_version=True),
        changed(items=[]),
        changed(items={}),
        changed(items=["text"]),
        *(changed(0, **{name: ...}) for name in NOTE["items"][0]),
        changed(1, extra=1),
        changed(1, span=None),
        changed(1, section="Other"),
        changed(1, kind="other"),
        changed(1, text=1),
        changed(1, text=" "),
        changed(1, refs="s1"),
        changed(1, refs=[]),
        changed(1, refs=[1]),
        changed(1, refs=["s9"]),
        changed(0, span="s1"),
        changed(0, span=["s1"]),
        changed(0, span=["s1", 2]),
        changed(0, span=["s1", "s9"]),
    ],
)
def test_the_validator_alone_enforces_the_note_format(note):
    """Antigravity doesn't enforce the schema, so nothing else would notice."""
    assert analysis.validate(changed(), "local:x", ROWS)["coverage"] == "partial"
    with pytest.raises(archive.Failure):
        analysis.validate(note, "local:x", ROWS)


@pytest.mark.parametrize(
    "note, message",
    [
        ([], "Invalid candidate schema or source: not a JSON object."),
        (
            changed(items=..., source_id=...),
            "Invalid candidate schema or source: missing source_id, items.",
        ),
        (
            changed(SECRET=1, source_id="SECRET", schema_version="1"),
            (
                "Invalid candidate schema or source: 1 unexpected field; schema_version is "
                "not the number 1; source_id is not the one of this transcript."
            ),
        ),
        (changed(items={}), "Invalid candidate schema or source: items is not a list."),
        (changed(items=[]), "Invalid candidate schema or source: items is empty."),
        (changed(items=["SECRET"]), "Invalid item 1: not a JSON object."),
        (changed(0, span=...), "Invalid item 1: missing span."),
        (changed(1, span=None, SECRET=1), "Invalid item 2: 2 unexpected fields."),
        (
            changed(1, section="SECRET", kind="SECRET", text=" "),
            "Invalid item 2: unknown section; unknown kind; text is empty.",
        ),
        (
            changed(1, section="Check"),
            "Invalid item 2: a Check item must be an open_question.",
        ),
        (
            changed(1, section="Answer", kind="open_question"),
            "Invalid item 2: an Answer item can't be an open_question.",
        ),
        (
            changed(1, refs=["s1", 2]),
            "Invalid citation in item 2, Concepts: refs is not a list of segment IDs.",
        ),
        (changed(1, refs=[]), "Invalid citation in item 2, Concepts: refs is empty."),
        (
            changed(1, refs=["SECRET", "s9", "s1", "s1"]),
            (
                "Invalid citation in item 2, Concepts: 2 cited segments do not exist; "
                "a segment is cited twice."
            ),
        ),
        (
            changed(0, kind="explanation", span=["s1"]),
            (
                "Invalid span in item 1, Walkthrough: a Walkthrough item must be a "
                "source_claim; span is not a list of two segment IDs."
            ),
        ),
        (
            changed(0, span=["s1", "SECRET"]),
            (
                "Invalid span in item 1, Walkthrough: span names a segment that does not "
                "exist."
            ),
        ),
        (
            changed(0, span=["s2", "s1"]),
            "Invalid span in item 1, Walkthrough: span ends before it starts.",
        ),
        (
            changed(0, span=["s2", "s2"]),
            "Invalid span in item 1, Walkthrough: 1 cited segment is outside the span.",
        ),
        (
            changed(items=NOTE["items"][:1] * 2),
            (
                "Invalid span in item 2, Walkthrough: span starts before the previous one "
                "ended."
            ),
        ),
    ],
)
def test_a_rejected_note_names_what_is_wrong(note, message):
    """In fixed words: nothing the model wrote may reach the screen or run.json."""
    with pytest.raises(archive.Failure) as caught:
        analysis.validate(note, "local:x", ROWS)
    assert str(caught.value) == message
