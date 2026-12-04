"""
seren_memory.words - the word lane.

Recall ranked on meaning alone: the vector said how near a row was, and the
words of the question were never read. That loses the questions a memory is
most often asked. They are not sentences. They are strings of names: a tool,
a file, half a path, a date ("deploy dev wheel scp pip install restart
recipe"). A vector smears a string like that across everything about
deploying; the row that holds those very words is one of many near it.

Measured on a real personal store before any of this was written, with its
rows in one flat list and the store's own embedder: on the questions the
store had really been asked, distance alone put the first right row at mean
reciprocal rank 0.54 and 0.70 of the marked rows in the top ten; distance
fused with a word score, 0.66 and 0.81; words alone 0.69, ahead of distance
alone. On tidy paraphrased questions words alone lost and the fusion still
won. So: both lanes, fused.

WHAT IT IS. For each tier, the rows by the words in them, held in memory.
The word score of a row for a question is bm25 with its length penalty taken
out ("flat", b = 0): a word counts for more the fewer rows have it, and a row
that says it twice counts a little more, never a lot. A long row is not
marked down for being long: an episode is as long as what happened. The
filler words of a long question are left out, as SerenLoci leaves them out,
and for the same reason: "what", "does" and "the" match everything.

Words do not move when the embedder changes. A distance belongs to the model
that made it; a word a person wrote is the same word whatever reads it.

HOW IT STAYS RIGHT. Nothing is written to disk and there is nothing to back
up or to drift: a tier's words are read from its collection the first time
they are asked for, and again after anything has been written to that tier.
`Watched` is how a write is noticed: each tier's collection is handed out
behind it, it passes every call straight through, and after one that changes
rows (add, update, upsert, delete, modify) it says so. Reading a tier's
documents is one sqlite read; for a personal store that is milliseconds.

Off unless storage.words_weight is set (see ranking.WORDS for the fusion).
"""
from __future__ import annotations

import math
import re
import threading
from typing import Any, Callable, Iterable, Optional

_TOKEN = re.compile(r"[a-z0-9]+")
K1 = 1.2                       # bm25's saturation, the value sqlite's FTS5 uses

# Filler left out of a question of more than three words. Deliberately short:
# articles, prepositions, question words and auxiliaries only, never a word
# that could name something. The same list SerenLoci leaves out.
STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "did", "do", "does",
    "for", "from", "had", "has", "have", "how", "i", "in", "is", "it", "its",
    "me", "my", "of", "on", "or", "our", "should", "that", "the", "their",
    "there", "this", "to", "was", "we", "were", "what", "when", "where",
    "which", "who", "why", "will", "with", "would", "you", "your",
})

_MUTATORS = frozenset({"add", "update", "upsert", "delete", "modify"})


def tokens(text: Optional[str]) -> list[str]:
    """The words of a text: lower case, letters and digits, everything else a
    break (sdb_board is sdb and board; 5.10.0 is 5, 10 and 0)."""
    return _TOKEN.findall((text or "").lower())


def question_words(query: Optional[str]) -> list[str]:
    """The words of a question that are worth looking up, each once. A short
    question keeps every word; a longer one drops its filler, unless filler is
    all it has."""
    raw = tokens(query)
    words = raw if len(raw) <= 3 else ([w for w in raw if w not in STOPWORDS] or raw)
    return list(dict.fromkeys(words))


class TierWords:
    """One tier's rows by the words in them."""

    def __init__(self, rows: Iterable[tuple[str, Optional[str]]]):
        self.ids: list[str] = []
        self.postings: dict[str, dict[int, int]] = {}      # word -> {row: how many times}
        for rid, text in rows:
            i = len(self.ids)
            self.ids.append(rid)
            for w in tokens(text):
                counts = self.postings.setdefault(w, {})
                counts[i] = counts.get(i, 0) + 1

    def __len__(self) -> int:
        return len(self.ids)

    def scores(self, query: Optional[str]) -> dict[str, float]:
        """{row id: word score} for every row that has a word of the question.
        Flat bm25: rarity times a saturating count, no length term."""
        n = len(self.ids)
        if not n:
            return {}
        out: dict[int, float] = {}
        for w in question_words(query):
            counts = self.postings.get(w)
            if not counts:
                continue
            df = len(counts)
            idf = max(math.log((n - df + 0.5) / (df + 0.5)), 1e-6)
            for i, tf in counts.items():
                out[i] = out.get(i, 0.0) + idf * tf * (K1 + 1.0) / (tf + K1)
        return {self.ids[i]: s for i, s in out.items()}


class Watched:
    """A collection that says when its rows change. Every attribute and every
    call goes straight to the collection; after a call that writes, `changed`
    is called. Nothing else about the collection is different."""

    __slots__ = ("_col", "_changed")

    def __init__(self, col: Any, changed: Callable[[], None]):
        object.__setattr__(self, "_col", col)
        object.__setattr__(self, "_changed", changed)

    def __getattr__(self, name: str) -> Any:
        attr = getattr(object.__getattribute__(self, "_col"), name)
        if name in _MUTATORS and callable(attr):
            changed = object.__getattribute__(self, "_changed")

            def call(*args: Any, **kwargs: Any) -> Any:
                try:
                    return attr(*args, **kwargs)
                finally:
                    changed()
            return call
        return attr

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(object.__getattribute__(self, "_col"), name, value)

    def __repr__(self) -> str:
        return f"Watched({object.__getattribute__(self, '_col')!r})"


class Kept:
    """Something read from a tier and kept until that tier is written to.
    `read(tier)` makes it; `changed(tier)` says the tier was written to, and the
    next `of(tier)` reads again. The word lane keeps each tier's words this way,
    and the lookup by topic each tier's tags (collections.MemoryStore.tags)."""

    def __init__(self, read: Callable[[str], Any]):
        self._read = read
        self._built: dict[str, tuple[int, Any]] = {}
        self._version: dict[str, int] = {}
        self._lock = threading.Lock()

    def changed(self, tier: str) -> None:
        self._version[tier] = self._version.get(tier, 0) + 1

    def of(self, tier: str) -> Any:
        with self._lock:
            v = self._version.get(tier, 0)
            had = self._built.get(tier)
            if had is None or had[0] != v:
                had = (v, self._read(tier))
                self._built[tier] = had
            return had[1]


class WordLane(Kept):
    """The word lane of a store: each tier's TierWords, read when first asked
    for and again after that tier has been written to."""

    def __init__(self, read: Callable[[str], Iterable[tuple[str, Optional[str]]]]):
        super().__init__(lambda tier: TierWords(read(tier)))      # read: tier -> (id, text) for every row of it

    def tier(self, tier: str) -> TierWords:
        return self.of(tier)

    def scores(self, tier: str, query: Optional[str]) -> dict[str, float]:
        return self.tier(tier).scores(query)
