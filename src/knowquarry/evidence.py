"""Find evidence for a question in the library, without AI (XIA-99).

Key terms come from the question. Each passage that contains any of them is ranked
with BM25, favoring passages that contain more of the question's rarer terms. Note
statements come from each source's newest valid learning note; sources without one
fall back to their transcript paragraphs, labeled as such. Old previews are never used.
The selection is bounded and diverse: a few passages from each of a limited number of
sources, within a character budget. Everything here only reads the workspace.
"""

import math
import re
from dataclasses import dataclass
from enum import StrEnum

from . import search
from .archive import Failure
from .search import Scope


@dataclass(frozen=True)
class Budget:
    """Initial defaults for how much evidence to gather. Adjustable, not model limits.

    This bounds the evidence text only. A request built from it must still fit the
    limit of the engine that would receive it.
    """

    sources: int = 12  # Distinct sources, language variants of one video counted once.
    per_source: int = 3  # Passages from one source.
    passages: int = 24
    characters: int = 40_000  # Evidence text, all passages together.
    passage_characters: int = 2_000  # A longer passage is shortened.
    smallest: int = 200  # A shortened passage keeps at least this much, or is left out.


DEFAULT = Budget()
MAX_TERMS = 12
LIMITED = 3  # Fewer passages than this is limited evidence.
ELLIPSIS = "…"

# Question words and other words that say nothing about the subject.
STOP_WORDS = frozenset(
    """
    a about above after again against all also am an and any anything are as at be
    because been before being below between both but by can cannot could did do does
    doing done down during each else ever every few for from further get gets getting
    give go goes going got had has have having he her here hers herself him himself his
    how however i if in into is it its itself just know let like ll many may me might
    more most much must my myself need needs no nor not now of off on once one only or
    other our ours ourselves out over own please re really s same say says shall she
    should show so some something such t tell than that the their theirs them themselves
    then there these they thing things this those through to too under until up us use
    used uses using ve very via vs versus want wants was way ways we well were what
    whats when where whether which while who whom whose why will with within without
    would yes yet you your yours yourself yourselves explain describe difference
    differences mean means meaning
    """.split()  # noqa: SIM905
)
# Function words of Chinese questions, longest first so that 为什么 wins over 什么.
CHINESE_STOPS = sorted(
    """
    为什么 什么样 怎么样 是不是 有没有 能不能 可不可以 什么 怎么 怎样 如何 为何 哪些 哪个
    哪里 是否 能否 可以 应该 需要 关于 对于 之间 区别 一下 一个 一些 这个 那个 这些 那些
    我们 你们 他们 她们 它们 以及 还是 或者 并且 而且 但是 因为 所以 如果 就是 请问 解释
    介绍 说说 告诉 讲讲 意思 的 了 吗 呢 吧 啊 呀 么 和 与 及 或 在 是 有 没 我 你 他 她 它
    这 那 请 被 把 给 从 到 也 都 就 还 又 很 更 最 之 其 以 而 并 等 讲 对 中 上 下 个 用
    """.split(),  # noqa: SIM905
    key=len,
    reverse=True,
)
WORD = re.compile(r"[^\W_](?:[\w.+#'’-]*[\w+#])?")


class State(StrEnum):
    FOUND = "found"
    LIMITED = "limited"  # Some evidence, but little or matching few of the key terms.
    NONE = "none"  # No passage contains any key term.
    NO_TERMS = "no-terms"  # Nothing left to search for.


@dataclass(frozen=True)
class NoteRef:
    """One statement of a learning note: `analyses/<source>/<analysis>/`, item `item`."""

    source_id: str
    analysis: str
    item: int  # Its index in analysis.json's items.
    section: str
    kind: str
    refs: tuple  # Transcript segment IDs the statement cites.


@dataclass(frozen=True)
class TranscriptRef:
    """One paragraph of an archived transcript."""

    source_id: str
    first: str  # Segment IDs, inclusive.
    last: str
    start_ms: int | None


@dataclass(frozen=True)
class Passage:
    source_id: str
    title: str
    channel: str
    published_on: object
    from_note: (
        bool  # False: a transcript paragraph, because the source has no valid note.
    )
    text: str
    truncated: bool
    terms: tuple  # The key terms it contains.
    ref: NoteRef | TranscriptRef
    note: object  # The note's path, to open it; None for a transcript paragraph.


@dataclass(frozen=True)
class Evidence:
    terms: tuple
    state: State
    passages: tuple = ()
    sources: int = 0  # Distinct sources among the passages.
    matching: int = 0  # Sources with any matching passage, before the budget.
    characters: int = 0
    unavailable: int = 0  # Notes or transcripts that could not be read.
    budget: Budget = DEFAULT
    missing: tuple = ()  # Key terms no note or transcript contains.

    @property
    def from_transcripts(self):
        return sum(not passage.from_note for passage in self.passages)


def key_terms(question):
    """The words of a question worth searching for, in order, without repeats."""
    text = search.CONTROL.sub(" ", question)
    terms, singles = {}, {}
    for piece in re.split(r"(\s+)", text):
        for run, unspaced in _runs(piece):
            if unspaced:
                for fragment in _fragments(run):
                    (terms if len(fragment) > 1 else singles).setdefault(
                        fragment, fragment
                    )
                continue
            for match in WORD.finditer(run):
                word = match.group().strip("'’.-")
                folded = word.casefold()
                if not word or folded in STOP_WORDS:
                    continue
                if len(word) == 1 or (word.isdigit() and len(word) < 3):
                    singles.setdefault(folded, word)
                    continue
                terms.setdefault(folded, word)
    found = list(terms.values()) or list(singles.values())
    return tuple(found[:MAX_TERMS])


def _runs(text):
    """Spaced and unspaced (CJK) stretches of one whitespace-free piece."""
    start = 0
    for match in re.finditer(f"(?:{search.UNSPACED.pattern})+", text):
        if match.start() > start:
            yield text[start : match.start()], False
        yield match.group(), True
        start = match.end()
    if start < len(text):
        yield text[start:], False


def _fragments(run):
    """Split unspaced text at function words; long pieces into two-character words."""
    pieces, current, i = [], "", 0
    while i < len(run):
        stop = next((s for s in CHINESE_STOPS if run.startswith(s, i)), None)
        if stop:
            pieces.append(current)
            current, i = "", i + len(stop)
        else:
            current += run[i]
            i += 1
    pieces.append(current)
    for piece in filter(None, pieces):
        if len(piece) <= 4:
            yield piece
            continue
        # Most Chinese words have two characters; a lone last one joins its neighbor.
        cut = [piece[i : i + 2] for i in range(0, len(piece), 2)]
        if len(cut[-1]) == 1:
            cut[-2] += cut.pop()
        yield from cut


def edited_terms(text):
    """Key terms typed by hand: words and quoted phrases, as in search."""
    terms = search.parse(text)
    if len(terms) > MAX_TERMS:
        raise Failure(f"Use at most {MAX_TERMS} key words.")
    return terms


def gather(index, terms, *, only=None, budget=DEFAULT, progress=None, cancel=None):
    """Bounded, diverse evidence for these key terms. `only` limits it to source IDs."""
    terms = tuple(terms)
    if not terms:
        return Evidence(terms, State.NO_TERMS, budget=budget)
    notes = index.pool(Scope.NOTES, terms, progress=progress, cancel=cancel)
    transcripts = index.pool(Scope.TRANSCRIPTS, terms, progress=progress, cancel=cancel)
    noted = {
        key
        for key, source in notes.sources.items()
        if source.note and not source.damaged
    }
    unavailable = sum(s.damaged for s in notes.sources.values()) + sum(
        s.damaged for s in transcripts.sources.values()
    )
    allowed = None if only is None else {sid.removeprefix("local:") for sid in only}
    present = {
        i for i in range(len(terms)) if notes.frequency[i] or transcripts.frequency[i]
    }
    missing = tuple(term for i, term in enumerate(terms) if i not in present)

    def wanted(key, with_note):
        return (allowed is None or key in allowed) and (key in noted) == with_note

    ranked = {}  # key -> (scope, passages best first)
    for scope, pool, with_note in (
        (Scope.NOTES, notes, True),
        (Scope.TRANSCRIPTS, transcripts, False),
    ):
        # A term found nowhere can't be matched, so it doesn't count against coverage.
        weights = [
            math.log(1 + (pool.passages - n + 0.5) / (n + 0.5)) if i in present else 0.0
            for i, n in enumerate(pool.frequency)
        ]
        unspaced = [bool(search.UNSPACED.search(term)) for term in terms]
        for (key, position), raw in pool.scores.items():
            if wanted(key, with_note):
                ranked.setdefault(key, (scope, []))[1].append(
                    (_rank(weights, unspaced, raw), position, raw)
                )
    if not ranked:
        return Evidence(
            terms, State.NONE, unavailable=unavailable, budget=budget, missing=missing
        )
    for _, rows in ranked.values():
        rows.sort(key=lambda row: (row[0], row[1]))

    def order(key):
        scope, rows = ranked[key]
        tier, relevance = rows[0][0]
        return tier, scope is not Scope.NOTES, relevance, key

    chosen = _diverse(sorted(ranked, key=order), ranked, notes, transcripts, budget)
    picks = _allocate(chosen, ranked, budget)
    texts = {
        scope: index.passages(scope, [(k, p) for k, s, p in picks if s is scope])
        for scope in Scope
    }
    passages, used = [], 0
    for key, scope, position in picks:
        found = texts[scope].get((key, position))
        if found is None:
            continue
        room = min(budget.passage_characters, budget.characters - used)
        text, truncated = _shorten(found.text, room, budget.smallest)
        if text is None:
            break
        pool = notes if scope is Scope.NOTES else transcripts
        raw = next(r for _, p, r in ranked[key][1] if p == position)
        passages.append(
            _passage(
                pool.sources[key],
                scope,
                position,
                found,
                text,
                truncated,
                tuple(terms[i] for i in sorted(raw)),
            )
        )
        used += len(text)
    best_tier = min(ranked[key][1][0][0][0] for key in ranked)
    limited = len(passages) < LIMITED or -best_tier < 0.5
    return Evidence(
        terms,
        State.LIMITED if limited else State.FOUND,
        tuple(passages),
        len({p.source_id for p in passages}),
        len(ranked),
        used,
        unavailable,
        budget,
        missing,
    )


def _rank(weights, unspaced, raw):
    """Sort key of one passage: the share of the question it covers, then its score.

    A term's weight is its inverse document frequency, so a passage with one rare term
    outranks one with several common ones, and repeating a common word doesn't help.
    """
    total = sum(weights) or 1.0
    covered = sum(weights[i] for i in raw) / total
    relevance = 0.0
    for i, score in raw.items():
        if unspaced[i]:
            relevance += (
                weights[i] * score * 2.2 / (score + 1.2)
            )  # BM25 term saturation.
        else:
            relevance -= score  # FTS5's BM25 is negative; lower is better.
    # Coverage in quarters, so small differences in it don't outweigh relevance.
    return -math.floor(covered * 4 + 1e-9) / 4, -round(relevance, 9)


def _diverse(order, ranked, notes, transcripts, budget):
    """The best sources, one language variant per video, preferring one with a note."""
    groups, members = [], {}
    for key in order:
        scope = ranked[key][0]
        source = (notes if scope is Scope.NOTES else transcripts).sources[key]
        group = source.video_id or key
        if group not in members:
            groups.append(group)
            members[group] = []
        members[group].append(key)
    chosen = []
    for group in groups[: budget.sources]:
        keys = members[group]
        chosen.append(next((k for k in keys if ranked[k][0] is Scope.NOTES), keys[0]))
    return chosen


def _allocate(chosen, ranked, budget):
    """Passages taken in rounds, each source's best first, within the passage limit.

    Returned in reading order: by source, then by rank within the source.
    """
    taken = {key: 0 for key in chosen}
    count = 0
    for depth in range(budget.per_source):
        for key in chosen:
            if count == budget.passages:
                break
            if depth < len(ranked[key][1]):
                taken[key] += 1
                count += 1
    return [
        (key, ranked[key][0], position)
        for key in chosen
        for _, position, _ in ranked[key][1][: taken[key]]
    ]


def _shorten(text, room, smallest):
    if len(text) <= room:
        return text, False
    if room < smallest:
        return None, False
    cut = text[: room - len(ELLIPSIS)]
    space = cut.rfind(" ", len(cut) - 40)
    if space > 0:
        cut = cut[:space]
    return cut.rstrip() + ELLIPSIS, True


def _passage(source, scope, position, found, text, truncated, terms):
    source_id = f"local:{source.key}"
    if scope is Scope.NOTES:
        section, kind, refs = found.place
        ref = NoteRef(source_id, source.note.parent.name, position, section, kind, refs)
    else:
        first, last, start = found.place
        ref = TranscriptRef(
            source_id, search.segment_id(first), search.segment_id(last), start
        )
    return Passage(
        source_id,
        source.title,
        source.channel,
        source.published_on,
        scope is Scope.NOTES,
        text,
        truncated,
        terms,
        ref,
        source.note if scope is Scope.NOTES else None,
    )


def summary(evidence):
    """One line about what was found, or why nothing was."""
    if evidence.state is State.NO_TERMS:
        return "Type a question or a few key words, such as a name or a term."
    if evidence.state is State.NONE:
        return "No note or transcript contains any of these key words. Try other words."
    count = len(evidence.passages)
    line = (
        f"{count} passage{'s' * (count != 1)} from {evidence.sources} "
        f"source{'s' * (evidence.sources != 1)} · {evidence.characters:,} characters"
    )
    if evidence.from_transcripts:
        line += f" · {evidence.from_transcripts} from transcripts without a note"
    if evidence.matching > evidence.sources:
        line += f" · {evidence.matching} sources matched"
    if evidence.state is State.LIMITED:
        line += "\nLimited evidence: few passages, or few of the key words matched."
    if evidence.missing:
        line += f"\nNot found anywhere: {', '.join(evidence.missing)}."
    if evidence.unavailable == 1:
        line += "\n1 note or transcript could not be read."
    elif evidence.unavailable:
        line += f"\n{evidence.unavailable} notes or transcripts could not be read."
    return line
