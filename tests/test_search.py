"""Offline search tests over small synthetic libraries."""

import json
import os
import shutil
import sqlite3
import subprocess
from datetime import date

import pytest

from knowquarry import analysis, archive, library_data, search, services
from knowquarry.search import Index, Scope

NOTES, TRANSCRIPTS = Scope.NOTES, Scope.TRANSCRIPTS


class Library:
    def __init__(self, root):
        self.root = root

    def transcript(self, title, lines, *, channel=None, day=None, timed=True):
        if timed:
            # Eight seconds apart, so every line is its own paragraph.
            cues = (
                f"00:{i * 8 // 60:02}:{i * 8 % 60:02}.000 --> 00:{i * 8 // 60:02}:{i * 8 % 60 + 2:02}.000\n{line}"
                for i, line in enumerate(lines)
            )
            raw, ext = "WEBVTT\n\n" + "\n\n".join(cues) + "\n", ".vtt"
        else:
            raw, ext = "\n\n".join(lines), ".txt"
        video = {"channel": channel, "published_on": day}
        meta = {"title": title, "format": ext, "language": "en"}
        if channel or day:
            meta["video"] = {k: v for k, v in video.items() if v}
        return archive.store(self.root, raw.encode(), meta)["source_id"]

    def note(self, source_id, *texts, runtime="codex", run="1", modified=None):
        meta, rows = archive.load(self.root, source_id)
        items = [
            {
                "section": "Concepts",
                "kind": "source_claim",
                "text": text,
                "refs": [rows[i % len(rows)]["id"]],
            }
            for i, text in enumerate(texts)
        ]
        candidate = {"schema_version": 1, "source_id": source_id, "items": items}
        folder = self.root / "analyses" / source_id[6:] / archive.digest(run.encode())
        analysis._save(
            folder,
            meta,
            rows,
            {"runtime": runtime, "source_id": source_id},
            candidate,
        )
        path = folder / "learning-notes.md"
        if modified:
            os.utime(path, (modified, modified))
        return path

    def source(self, source_id):
        return self.root / "sources" / "local" / source_id[6:]

    def files(self):
        return {
            path: (path.read_bytes(), path.stat().st_mtime_ns)
            for path in self.root.rglob("*")
            if path.is_file()
        }


@pytest.fixture
def library(tmp_path):
    root = tmp_path.resolve() / "workspace"
    root.mkdir()
    return Library(root)


@pytest.fixture
def index(library):
    found = Index(library.root)
    yield found
    found.close()


def titles(results):
    return [hit.title for hit in results.hits]


def marked(match):
    return [text for text, matching in match.snippet if matching]


def damage(path):
    path.chmod(0o600)
    path.write_bytes(path.read_bytes() + b" ")


def test_scopes_stay_separate_and_cover_unanalyzed_transcripts(library, index):
    analyzed = library.transcript("Analyzed talk", ["Harbor lights"])
    library.transcript("Plain talk", ["Harbor fog"])
    note = library.note(analyzed, "Beacons guide ships.")
    assert index.search(NOTES, "harbor").hits == ()
    assert index.search("notes", "harbor").hits == ()  # Plain scope names work too.
    assert index.search("transcripts", "harbor").together == 2
    assert index.search(TRANSCRIPTS, "beacons").hits == ()
    (hit,) = index.search(NOTES, "beacon").hits
    assert (hit.source_id, hit.note) == (analyzed, note)
    assert hit.matches[0].kind == "source_claim"
    found = index.search(TRANSCRIPTS, "harbor").hits
    assert {hit.title: hit.note for hit in found} == {
        "Analyzed talk": note,
        "Plain talk": None,
    }


def test_relevance_prefers_titles_and_repeats_the_same_order(library, index):
    filler = "and then many other unrelated things were discussed at length " * 3
    library.transcript("Passing mention", [f"{filler} caching {filler}"])
    library.transcript("Caching in depth", ["Keeping results close."])
    library.transcript("Unrelated", ["Nothing relevant here."])
    first = index.search(TRANSCRIPTS, "caching")
    assert titles(first) == ["Caching in depth", "Passing mention"]
    assert first.hits[0].matches == ()  # Only its title matches.
    other = Index(library.root)
    assert other.search(TRANSCRIPTS, "caching") == first
    other.close()


def test_equal_matches_put_the_newest_first(library, index):
    for day in ("2026-01-01", "2026-03-01", "2026-02-01"):
        library.transcript("Same", [f"Equal words {day[6]}"], day=day)
    hits = index.search(TRANSCRIPTS, "equal").hits
    assert [hit.published_on.month for hit in hits] == [3, 2, 1]


def test_snippets_highlight_stems_accents_and_phrases(library, index):
    library.transcript(
        "Talk", ["Two agents met at the caf\u00e9.", "They were open source tools."]
    )
    (hit,) = index.search(TRANSCRIPTS, "AGENT cafe").hits
    assert marked(hit.matches[0]) == ["agents", "caf\u00e9"]
    assert index.search(TRANSCRIPTS, '"open source"').together == 1
    assert index.search(TRANSCRIPTS, '"source open"').hits == ()


def test_long_passages_are_cut_around_the_match():
    body = "word " * 100 + "needle " + "word " * 100
    at = body.index("needle")
    pieces = search.snippet(body, [(at, at + 6)])
    text = "".join(piece for piece, _ in pieces)
    assert ("needle", True) in pieces
    assert len(text) < 220 and text.startswith("…word") and text.endswith("word…")


def test_words_in_separate_passages_are_a_second_group(library, index):
    library.transcript("Apart", ["Alpha comes first.", "Filler.", "Omega comes last."])
    library.transcript("Together", ["Some filler text with alpha and with omega."])
    library.transcript("Only one", ["Alpha alone."])
    results = index.search(TRANSCRIPTS, "alpha omega")
    assert [(hit.title, hit.together) for hit in results.hits] == [
        ("Together", True),
        ("Apart", False),
    ]
    assert (results.together, results.apart) == (1, 1)
    assert sorted(
        word for match in results.hits[1].matches for word in marked(match)
    ) == ["Alpha", "Omega"]
    assert titles(index.search(TRANSCRIPTS, "alpha omega", limit=1)) == ["Together"]


def test_transcript_matches_point_to_the_exact_segment(library, index):
    library.transcript("Timed", ["Opening", "Middle", "The needle is here", "End"])
    library.transcript("Untimed", ["Opening", "Another needle"], timed=False)
    found = {
        hit.title: hit.matches[0] for hit in index.search(TRANSCRIPTS, "needle").hits
    }
    assert (found["Timed"].segments, found["Timed"].start_ms) == (("s0003",), 16_000)
    assert (found["Untimed"].segments, found["Untimed"].start_ms) == (("s0002",), None)


def test_segment_inside_a_joined_paragraph(library, index):
    cues = "".join(
        f"00:0{i}.000 --> 00:0{i + 1}.000\n{text}\n\n"
        for i, text in enumerate(("one part", "another part", "the needle part"))
    )
    archive.store(
        library.root,
        ("WEBVTT\n\n" + cues).encode(),
        {"title": "Joined", "format": ".vtt"},
    )
    (hit,) = index.search(TRANSCRIPTS, "another needle").hits
    assert hit.together  # The words are in different segments of one paragraph.
    assert (hit.matches[0].segments, hit.matches[0].start_ms) == (("s0002",), 1_000)


def test_note_matches_keep_cited_segments(library, index):
    source = library.transcript("Talk", ["First", "Second"])
    library.note(source, "Nothing here.", "A needle statement.")
    (hit,) = index.search(NOTES, "needle").hits
    assert hit.matches[0].segments == ("s0002",)
    assert hit.matches[0].section == "Concepts"


@pytest.mark.parametrize(
    "query",
    ["", "   ", "***", '"', '""', "\0", "-", "\U0001f600"],
)
def test_queries_without_words_give_a_hint(library, index, query):
    library.transcript("Talk", ["Some words"])
    results = index.search(TRANSCRIPTS, query)
    assert results.hint == search.HINT and results.hits == ()


@pytest.mark.parametrize(
    "query",
    [
        "!!! agent",
        "agent AND",
        "NEAR(agent",
        "title:agent",
        "-agent",
        "agent*",
        '"agent',
        'agent"',
        "age\0nt agent",
        "agent OR NOT",
        "{agent}^2",
        "don't \u00fcber%_agent\\",
    ],
)
def test_malformed_queries_are_plain_words(library, index, query):
    library.transcript("Talk", ["An agent and so on"])
    results = index.search(TRANSCRIPTS, query)
    assert results.hint == ""


def test_operators_do_not_change_the_meaning(library, index):
    library.transcript("Talk", ["An agent works"])
    assert index.search(TRANSCRIPTS, "!!! agent").together == 1
    assert index.search(TRANSCRIPTS, "agent OR missing").hits == ()
    with pytest.raises(archive.Failure, match="at most 20"):
        index.search(TRANSCRIPTS, " ".join(f"w{i}" for i in range(21)))


def test_unspaced_scripts_match_inside_sentences(library, index):
    library.transcript(
        "\u8bb2\u5ea7",
        [
            "\u6211\u4eec\u8ba8\u8bba\u4e0a\u4e0b\u6587\u5de5\u7a0b\u65b9\u6cd5 with an agent"
        ],
    )
    for query in ("\u4e0a\u4e0b\u6587", "\u65b9\u6cd5", "\u65b9\u6cd5 agents"):
        (hit,) = index.search(TRANSCRIPTS, query).hits
        assert query.split()[0] in marked(hit.matches[0])
    assert index.search(TRANSCRIPTS, "\u4e0d\u5b58\u5728").hits == ()


def test_filters_combine_and_report_unknown_dates(library, index):
    library.transcript("A old", ["needle"], channel="Alpha", day="2026-01-05")
    library.transcript("A new", ["needle."], channel="Alpha", day="2026-02-05")
    library.transcript("B new", ["needle!"], channel="Beta", day="2026-02-05")
    library.transcript("Mine", ["needle?"])
    find = lambda **kwargs: index.search(TRANSCRIPTS, "needle", **kwargs)
    assert set(titles(find(channel="alpha"))) == {"A old", "A new"}
    since = find(since=date(2026, 2, 5))
    assert set(titles(since)) == {"A new", "B new"} and since.undated == 1
    assert titles(find(until=date(2026, 1, 5))) == ["A old"]
    both = find(channel="Alpha", since=date(2026, 2, 1), until=date(2026, 2, 28))
    assert titles(both) == ["A new"] and both.undated == 0
    assert titles(find(channel=search.LOCAL)) == ["Mine"]
    assert index.channels(TRANSCRIPTS) == ["Alpha", "Beta", search.LOCAL]


def test_additions_trash_and_manual_restore_appear_without_restarting(library, index):
    first = library.transcript("First", ["needle one"])
    assert titles(index.search(TRANSCRIPTS, "needle")) == ["First"]
    assert index.search(NOTES, "needle").hits == ()
    second = library.transcript("Second", ["needle two"])
    library.note(first, "A needle note.")
    assert set(titles(index.search(TRANSCRIPTS, "needle"))) == {"First", "Second"}
    assert titles(index.search(NOTES, "needle")) == ["First"]

    batch = library_data.move_to_trash(library.root, source_ids=(first,))
    assert titles(index.search(TRANSCRIPTS, "needle")) == ["Second"]
    assert index.search(NOTES, "needle").hits == ()

    for moved in json.loads((batch / "removal.json").read_text())["moved"]:
        target = library.root / moved
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(batch / moved, target)
    assert set(titles(index.search(TRANSCRIPTS, "needle"))) == {"First", "Second"}
    (hit,) = index.search(NOTES, "needle").hits
    assert hit.source_id == first != second


def test_only_changed_sources_are_read_again(library, index, monkeypatch):
    library.transcript("First", ["needle one"])
    index.search(TRANSCRIPTS, "needle")
    read = []
    load = search.transcript_view.load
    monkeypatch.setattr(
        search.transcript_view,
        "load",
        lambda folder, source: read.append(source) or load(folder, source),
    )
    index.search(TRANSCRIPTS, "needle")
    assert read == []
    second = library.transcript("Second", ["needle two"])
    index.search(TRANSCRIPTS, "needle")
    assert read == [second]


def test_newest_analysis_is_searched_and_previews_are_not(library, index):
    source = library.transcript("Talk", ["Words"])
    library.note(source, "An outdated statement.", run="1", modified=1_000)
    newest = library.note(source, "A current statement.", run="2", modified=2_000)
    library.note(source, "A preview.", run="3", modified=3_000, runtime="mock")
    assert index.search(NOTES, "outdated").hits == ()
    assert index.search(NOTES, "preview").hits == ()
    (hit,) = index.search(NOTES, "current").hits
    assert hit.note == newest
    assert index.search(TRANSCRIPTS, "words").hits[0].note == newest

    other = library.transcript("Preview only", ["Other words"])
    library.note(other, "Only a preview.", runtime="mock")
    results = index.search(NOTES, "preview")
    assert results.hits == () and results.unavailable == 0


@pytest.mark.parametrize("name", ["segments.json", "metadata.json", "checksums.json"])
@pytest.mark.parametrize("missing", [True, False])
def test_damaged_transcripts_are_reported_and_left_out(library, index, name, missing):
    library.transcript("Good", ["needle one"])
    bad = library.transcript("Bad", ["needle two"])
    assert len(index.search(TRANSCRIPTS, "needle").hits) == 2
    path = library.source(bad) / name
    path.chmod(0o600)
    original = path.read_bytes()
    if missing:
        path.unlink()
    else:
        path.write_bytes(original.replace(b"a", b"b"))
    results = index.search(TRANSCRIPTS, "needle")
    assert titles(results) == ["Good"] and results.unavailable == 1
    path.write_bytes(original)
    results = index.search(TRANSCRIPTS, "needle")
    assert len(results.hits) == 2 and results.unavailable == 0


def test_damaged_notes_are_reported_instead_of_showing_an_older_one(library, index):
    source = library.transcript("Talk", ["Words"])
    library.note(source, "Older needle.", run="1", modified=1_000)
    newest = library.note(source, "Newer needle.", run="2", modified=2_000)
    damage(newest.parent / "analysis.json")
    results = index.search(NOTES, "needle")
    assert results.hits == () and results.unavailable == 1
    newest.unlink()
    assert index.search(NOTES, "needle").unavailable == 1


def test_note_without_its_source_is_reported(library, index):
    source = library.transcript("Talk", ["Words"])
    library.note(source, "A needle.")
    shutil.rmtree(library.source(source))
    results = index.search(NOTES, "needle")
    assert results.hits == () and results.unavailable == 1


def test_control_characters_never_reach_results(library, index):
    library.transcript("Bad\x1b[2Jtitle", ["Some \x1bneedle\x01 text"])
    (hit,) = index.search(TRANSCRIPTS, "needle").hits
    shown = hit.title + "".join(text for text, _ in hit.matches[0].snippet)
    assert shown.isprintable() and marked(hit.matches[0])


def test_search_reads_only(library, index, monkeypatch):
    source = library.transcript("Talk", ["needle"])
    library.note(source, "needle")
    before = library.files()

    def forbidden(*args, **kwargs):
        pytest.fail("Search must not write, run a program or start an analysis")

    monkeypatch.setattr(archive, "publish", forbidden)
    monkeypatch.setattr(services, "analyze", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    for scope in Scope:
        assert index.search(scope, "needle").together == 1
    assert library.files() == before


def test_preparation_reports_progress_and_can_be_cancelled(library, index):
    for i in range(3):
        library.transcript(f"Talk {i}", [f"needle {i}"])
    seen = []

    class Cancel:
        def is_set(self):
            return len(seen) == 2

    with pytest.raises(search.Cancelled):
        index.refresh(
            TRANSCRIPTS, progress=lambda *step: seen.append(step), cancel=Cancel()
        )
    assert seen == [(0, 3), (1, 3)]
    assert len(index.search(TRANSCRIPTS, "needle").hits) == 3


def test_missing_fts5_is_explained(library, monkeypatch):
    real = sqlite3.connect

    class WithoutFts5:
        def __init__(self, *args, **kwargs):
            self.db = real(":memory:")

        def execute(self, statement, *args):
            if "fts5" in statement:
                raise sqlite3.OperationalError("no such module: fts5")
            return self.db.execute(statement, *args)

        def close(self):
            self.db.close()

    monkeypatch.setattr(search.sqlite3, "connect", WithoutFts5)
    assert search.available() is False
    with pytest.raises(search.Unavailable, match="FTS5"):
        Index(library.root)


def test_command(library, tmp_path):
    source = library.transcript(
        "Talk", ["Nothing", "The needle"], channel="Alpha", day="2026-02-05"
    )
    library.transcript("Local", ["needle and thread"])

    def run(*args, code=0):
        done = subprocess.run(
            ["knowquarry", "--workspace", library.root, "search", *args],
            capture_output=True,
            check=False,
            text=True,
        )
        assert done.returncode == code and "Traceback" not in done.stderr, done
        return done.stdout if code == 0 else done.stderr

    before = library.files()
    text = run("the", "needle", "--in", "transcripts", "--from", "2026-02-01")
    assert "1. Talk" in text and "Alpha · 2026-02-05 · No note" in text
    assert "[00:00:08] The needle" in text and source in text
    data = json.loads(run("needle", "--in", "transcripts", "--json", "--limit", "1"))
    assert data["words_together"] == 2 and len(data["results"]) == 1
    assert "--in transcripts" in run("needle")  # There are no notes yet.
    assert search.HINT in run("***")
    assert "invalid" in run("needle", "--from", "soon", code=2)
    assert library.files() == before

    absent = tmp_path / "absent"
    done = subprocess.run(
        ["knowquarry", "--workspace", absent, "search", "needle"],
        capture_output=True,
        check=False,
        text=True,
    )
    assert done.returncode == 2 and "unavailable" in done.stderr
    assert not absent.exists()
