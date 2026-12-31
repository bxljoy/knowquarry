"""Find evidence without AI (XIA-99): key terms, ranking, diversity, budget, references.

The golden corpus is synthetic: ten sources with notes, transcripts without notes, an
old preview, a damaged note, two language variants of one video, a source that
matches everywhere, and distractors. Nothing here calls a model or writes a file.
"""

import json
import zlib
from argparse import Namespace

import legacy
import pytest

from knowquarry import archive, search, services
from knowquarry.analysis import analyze
from knowquarry.evidence import (
    DEFAULT,
    Budget,
    NoteRef,
    State,
    TranscriptRef,
    edited_terms,
    gather,
    key_terms,
    summary,
)


def stamp(seconds):
    return f"00:{seconds // 60:02d}:{seconds % 60:02d}.000"


def vtt(paragraphs):
    """One timed cue per paragraph, far enough apart to stay separate paragraphs."""
    cues = ["WEBVTT", ""]
    for i, text in enumerate(paragraphs):
        # A tuple is one paragraph of several cues in quick succession.
        for j, piece in enumerate(text if isinstance(text, tuple) else (text,)):
            start = i * 10 + j
            cues += [f"{stamp(start)} --> {stamp(start + 1)}", piece, ""]
    return "\n".join(cues).encode()


def store(root, title, paragraphs, *, video=None, language="en", channel="Lab"):
    fields = {
        "format": ".vtt",
        "title": title,
        "language": language,
        "caption_type": "manual",
        "normalizer": archive.YOUTUBE_VTT,
    }
    if video:
        fields["video"] = {
            "provider": "youtube",
            "id": video,
            "url": f"https://www.youtube.com/watch?v={video}",
            "channel": channel,
            "channel_id": None,
            "published_on": "2026-01-02",
            "date_provenance": "exact",
            "date_source": None,
        }
    # A last paragraph keeps archives with the same filler apart.
    raw = vtt([*paragraphs, f"Closing remark {zlib.crc32(title.encode())}."])
    return archive.store(root, raw, fields)["source_id"]


def note(root, source_id, statements, tmp):
    """A valid learning note: one statement per (section, text), citing segment n.

    A third value is the statement's kind."""
    items = []
    for n, (section, text, *kind) in enumerate(statements, 1):
        item = {
            "section": section,
            "kind": kind[0] if kind else "source_claim",
            "refs": [f"s{n:04d}"],
            "text": text,
        }
        if section == "Walkthrough":
            item["span"] = [f"s{n:04d}", f"s{n:04d}"]
        items.append(item)
    candidate = tmp / f"{source_id[6:12]}.json"
    candidate.write_text(
        json.dumps({"schema_version": 1, "source_id": source_id, "items": items})
    )
    return analyze(
        root,
        Namespace(
            source_id=source_id, profile="general", timeout=10, candidate=candidate
        ),
    )


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("evidence")
    root = (tmp / "ws").resolve()
    root.mkdir()
    ids = {}

    def add(name, title, paragraphs, statements=None, **fields):
        ids[name] = store(root, title, paragraphs, **fields)
        if statements:
            note(root, ids[name], statements, tmp)

    filler = "The speaker thanks the audience and introduces the next part."
    add(
        "rag",
        "Retrieval augmented generation basics",
        [filler] * 4,
        [
            (
                "Overview",
                "Retrieval augmented generation looks up relevant documents before the model answers.",
            ),
            (
                "Mechanism",
                "Documents are split into chunks and embedded for vector search.",
            ),
            (
                "Trade-offs",
                "Retrieval reduces hallucination but adds latency to every answer.",
            ),
            ("Walkthrough", "The demo indexes a wiki and answers questions from it."),
        ],
        video="rag00000001",
    )
    add(
        "bm25",
        "BM25 explained",
        [filler] * 3,
        [
            ("Concepts", "BM25 ranks documents by term frequency with saturation."),
            (
                "Mechanism",
                "Inverse document frequency gives rare terms more weight than common ones.",
            ),
            (
                "Mechanism",
                "Length normalization keeps long documents from winning by size alone.",
            ),
        ],
        video="bm250000001",
    )
    add(
        "tune",
        "Fine-tuning language models",
        [filler] * 3,
        [
            ("Overview", "Fine-tuning adapts a pretrained model with task data."),
            ("Mechanism", "LoRA adapters train a small number of extra weights."),
            (
                "Limits",
                "Fine-tuning does not add fresh knowledge the way retrieval does.",
            ),
        ],
        video="tune0000001",
    )
    add(
        "compaction",
        "Context compaction for long agent sessions",
        [filler] * 2,
        [
            (
                "Mechanism",
                "Compaction summarizes old turns so the agent keeps working memory small.",
            ),
            (
                "Trade-offs",
                "Aggressive compaction can drop details the user still needs.",
            ),
        ],
        video="comp0000001",
    )
    add(
        "zh",
        "检索增强生成入门",
        [filler] * 2,
        [
            ("Overview", "检索增强生成先检索相关文档，再让模型生成回答。"),
            ("Limits", "检索质量决定了回答的上限。"),
        ],
        video="zhrag000001",
        language="zh",
    )
    # Without a note: its transcript paragraphs are the evidence.
    add(
        "evaluate",
        "Evaluating RAG systems",
        [
            "Today we look at how to evaluate a RAG pipeline end to end.",
            "Retrieval quality is measured with recall and precision on labeled questions.",
            "Faithfulness checks whether each answer is supported by the retrieved passages.",
            filler,
        ],
        video="eval0000001",
    )
    # The same video in French: one of the two may appear, never both.
    add(
        "evaluate_fr",
        "Évaluer les systèmes RAG",
        [
            "Aujourd'hui, comment évaluer un pipeline RAG de bout en bout.",
            "La qualité de la retrieval se mesure avec recall et précision.",
        ],
        video="eval0000001",
        language="fr",
    )
    add(
        "mcp",
        "Agent tool use with MCP",
        [
            "MCP servers expose tools that an agent can call.",
            "Each MCP tool call is described by a JSON schema.",
            filler,
        ],
        video="mcp00000001",
    )
    # The same video as "rag", in German, without a note: the note variant stands for it.
    add(
        "rag_de",
        "Retrieval augmented generation, Grundlagen",
        [
            "Retrieval holt Dokumente, bevor das Modell antwortet. Dokumente und Retrieval."
        ],
        video="rag00000001",
        language="de",
    )
    # One paragraph of three quick cues.
    add(
        "photo",
        "Plants and light",
        [
            (
                "Plants turn light into sugar.",
                "This is photosynthesis.",
                "It needs water.",
            )
        ],
        video="phot0000001",
    )
    # A distractor that repeats common words everywhere.
    add(
        "generic",
        "A long talk about agents",
        ["The agent and the agent system and agents and systems of agents."] * 6,
        [
            (
                "Overview",
                "Agents are systems. The agent system has agent parts and agent memory.",
            ),
            (
                "Concepts",
                "An agent is a system; agents are systems of agent components.",
            ),
        ],
        video="gene0000001",
    )
    # One source that matches a term in every passage.
    add(
        "kube",
        "Kubernetes everything",
        [
            f"Kubernetes detail number {n}: pods, services and kubernetes nodes."
            for n in range(12)
        ],
        video="kube0000001",
    )
    add(
        "kube2",
        "Kubernetes at a glance",
        ["A kubernetes cluster runs pods."],
        video="kube0000002",
    )
    # Only an old preview: never used as a note, its transcript stands in for it.
    add(
        "preview",
        "Old preview talk",
        ["Zanzibar spices travel along old trade routes."],
        video="prev0000001",
    )
    legacy.preview(root, ids["preview"])
    # A damaged note: its transcript stands in, and it counts as unavailable.
    add(
        "damaged",
        "Damaged note talk",
        ["Quokka populations recover on islands without predators."],
        [("Overview", "Quokka numbers recover where foxes are absent.")],
        video="dama0000001",
    )
    bundle = next((root / "analyses" / ids["damaged"][6:]).iterdir())
    (bundle / "analysis.json").chmod(0o600)
    (bundle / "analysis.json").write_text("{damaged")
    return root, ids


@pytest.fixture
def index(corpus):
    root, _ = corpus
    with_index = search.Index(root)
    yield with_index
    with_index.close()


def keys(evidence, ids):
    names = {sid: name for name, sid in ids.items()}
    return list(dict.fromkeys(names[p.source_id] for p in evidence.passages))


def files(root):
    return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize(
    ("question", "terms"),
    [
        ("How does BM25 ranking work?", ("BM25", "ranking", "work")),
        ("BM25", ("BM25",)),
        ("RAG", ("RAG",)),
        ("What is the difference between RAG and fine-tuning?", ("RAG", "fine-tuning")),
        ("什么是检索增强生成？", ("检索", "增强", "生成")),
        ("RAG 的检索质量怎么评估", ("RAG", "检索质量", "评估")),
        (
            "Claude Code 的 MCP 服务器如何配置",
            ("Claude", "Code", "MCP", "服务器", "配置"),
        ),
        ("What is this, and why?", ()),
        ("Is it?", ()),
        ("猫是什么", ("猫",)),
        ("x", ("x",)),  # A single short word is kept when nothing else is left.
        ("rag RAG Rag", ("rag",)),
        ("a\x00b\x1f retrieval", ("retrieval",)),
    ],
)
def test_key_terms_drop_question_words_and_punctuation(question, terms):
    assert key_terms(question) == terms


def test_key_terms_are_bounded_and_editable():
    many = " ".join(f"term{n}" for n in range(30))
    assert len(key_terms(many)) == 12
    fifteen = " ".join(f"term{n}" for n in range(15))
    assert edited_terms('retrieval "vector search"') == ("retrieval", "vector search")
    with pytest.raises(Exception, match="at most 12"):
        edited_terms(fifteen)


def test_a_paraphrased_question_finds_the_note_first(index, corpus):
    root, ids = corpus
    before = files(root)
    found = gather(
        index, key_terms("How can a model look up documents before it answers?")
    )
    assert found.state is State.FOUND
    assert keys(found, ids)[0] == "rag"
    first = found.passages[0]
    assert first.from_note and first.note is not None
    assert isinstance(first.ref, NoteRef)
    assert (first.ref.section, first.ref.item, first.ref.refs) == (
        "Overview",
        0,
        ("s0001",),
    )
    assert first.ref.analysis == first.note.parent.name
    assert set(first.terms) >= {"model", "documents"}
    assert files(root) == before


def test_rare_terms_beat_repeated_common_words(index, corpus):
    _, ids = corpus
    found = gather(index, key_terms("How do agents handle memory compaction?"))
    assert keys(found, ids)[0] == "compaction"
    assert keys(found, ids).index("generic") > 0


def test_single_keywords_and_acronyms_work(index, corpus):
    _, ids = corpus
    found = gather(index, key_terms("MCP"))
    assert found.state is State.LIMITED or found.state is State.FOUND
    assert keys(found, ids) == ["mcp"]
    assert all(
        not p.from_note and isinstance(p.ref, TranscriptRef) for p in found.passages
    )
    assert [p.ref.first for p in found.passages] == ["s0001", "s0002"]
    assert found.passages[1].ref.start_ms == 10_000
    bm25 = gather(index, ("BM25",))
    assert keys(bm25, ids) == ["bm25"]


def test_transcript_fallback_is_used_only_without_a_valid_note(index, corpus):
    _, ids = corpus
    found = gather(index, key_terms("RAG evaluation recall precision faithfulness"))
    names = keys(found, ids)
    assert names[0] == "evaluate"
    assert not {"evaluate", "evaluate_fr"} <= set(names)  # One language variant.
    transcript = [p for p in found.passages if not p.from_note]
    assert transcript and all(p.note is None for p in transcript)
    # A source with a note is never represented by its transcript.
    assert all(p.from_note for p in found.passages if keys_of(p, ids) == "rag")


def keys_of(passage, ids):
    return {sid: name for name, sid in ids.items()}[passage.source_id]


def test_a_video_with_a_note_is_represented_by_its_note(index, corpus):
    _, ids = corpus
    found = gather(index, ("retrieval", "Dokumente"))
    names = keys(found, ids)
    assert "rag" in names and "rag_de" not in names
    assert all(p.from_note for p in found.passages if keys_of(p, ids) == "rag")


def test_notes_come_before_transcripts_that_cover_as_much(index):
    found = gather(index, ("retrieval",))
    origins = [p.from_note for p in found.passages]
    assert origins == sorted(origins, reverse=True) and origins[0] and not origins[-1]


def test_a_paragraph_refers_to_its_first_and_last_segment(index, corpus):
    found = gather(index, ("photosynthesis",))
    ref = found.passages[0].ref
    assert (ref.first, ref.last, ref.start_ms) == ("s0001", "s0003", 0)


def test_old_previews_and_damaged_notes_are_never_note_evidence(index, corpus):
    _, ids = corpus
    preview = gather(index, ("Zanzibar",))
    assert keys(preview, ids) == ["preview"]
    assert not preview.passages[0].from_note and preview.passages[0].note is None
    damaged = gather(index, ("quokka",))
    assert keys(damaged, ids) == ["damaged"]
    assert not damaged.passages[0].from_note
    assert "Quokka populations" in damaged.passages[0].text
    assert damaged.unavailable == 1
    assert "1 note or transcript could not be read" in summary(damaged)


def test_chinese_and_mixed_questions(index, corpus):
    _, ids = corpus
    zh = gather(index, key_terms("什么是检索增强生成？"))
    assert keys(zh, ids)[0] == "zh"
    assert zh.passages[0].from_note
    mixed = gather(index, key_terms("RAG 的检索质量怎么评估"))
    top = keys(mixed, ids)[:2]
    assert "zh" in top and ({"evaluate", "evaluate_fr"} & set(top))
    assert not {"evaluate", "evaluate_fr"} <= set(keys(mixed, ids))


def test_zero_matches_and_stop_words_only_are_told_apart(index):
    none = gather(index, ("xylophone",))
    assert none.state is State.NONE and not none.passages
    assert "No note or transcript" in summary(none)
    empty = gather(index, key_terms("What is this, and why?"))
    assert empty.state is State.NO_TERMS
    assert "Type a question" in summary(empty)


def test_words_found_nowhere_are_named_and_do_not_limit_the_evidence(index, corpus):
    _, ids = corpus
    found = gather(index, key_terms("How do teams evaluate RAG retrieval quality?"))
    assert found.missing == ("teams",)
    assert "Not found anywhere: teams." in summary(found)
    assert found.state is State.FOUND
    assert keys(found, ids)[0] == "evaluate" or keys(found, ids)[0] == "evaluate_fr"


def test_limited_evidence_is_labeled(index):
    found = gather(index, ("Zanzibar",))
    assert found.state is State.LIMITED
    assert "Limited evidence" in summary(found)


def test_one_source_cannot_take_over_and_the_budget_holds(index, corpus):
    _, ids = corpus
    found = gather(index, ("kubernetes",))
    per_source = {}
    for passage in found.passages:
        per_source[passage.source_id] = per_source.get(passage.source_id, 0) + 1
    assert per_source[ids["kube"]] == DEFAULT.per_source
    assert keys(found, ids) == ["kube", "kube2"]
    small = Budget(sources=2, per_source=2, passages=3, characters=120, smallest=30)
    tight = gather(index, key_terms("retrieval documents answers"), budget=small)
    assert len(tight.passages) <= 3 and tight.sources <= 2
    assert tight.characters == sum(len(p.text) for p in tight.passages) <= 120
    assert any(p.truncated and p.text.endswith("…") for p in tight.passages)


def test_a_long_passage_is_shortened_at_a_word(index, corpus):
    found = gather(
        index, ("kubernetes",), budget=Budget(passage_characters=40, smallest=10)
    )
    text = found.passages[0].text
    assert found.passages[0].truncated and len(text) <= 40 and text.endswith("…")
    assert not text[:-1].endswith(" ")


def test_results_are_deterministic_and_restricted_on_request(index, corpus):
    _, ids = corpus
    terms = key_terms("retrieval quality for agents and documents")
    first, again = gather(index, terms), gather(index, terms)
    assert first == again
    only = gather(index, terms, only={ids["evaluate"], ids["bm25"]})
    assert set(keys(only, ids)) <= {"evaluate", "bm25"}


def test_no_model_is_ever_called(index, monkeypatch):
    def never(*_args, **_kwargs):
        raise AssertionError("evidence must not call a model")

    for name in ("analyze_source",):
        monkeypatch.setattr(services, name, never)
    for adapter in ("codex", "claude_plan"):
        module = __import__(f"knowquarry.{adapter}", fromlist=["analyze"])
        monkeypatch.setattr(module, "analyze", never)
    assert gather(index, key_terms("How does BM25 ranking work?")).passages
