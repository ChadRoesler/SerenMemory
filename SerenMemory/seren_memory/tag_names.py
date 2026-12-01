"""When two topic tags are the same name (30 Nov 2026).

A tag is typed by hand and by a small model, so one name arrives spelled more
than one way: "licence" and "license", "satellite" and "satallite". Matched
exactly, the lookup by topic misses an entry the asker plainly meant. The rule
here is the one the Corpus Callosum uses to say two stores' names agree
(seren_corpus_callosum.names.same_name), so the store that fetches by a name
and the federation that asked for it mean the same thing by "the same name".

The rule, per word: equal; a plural ("tally" / "tallys" for four letters or
more); or one word spelled two ways, with the first letter the same and at
most one slip in a word of six letters or more, two in one of nine or more.
A short word must match exactly: one slip turns 'store' into 'stone'. Two
different names that belong together ('server' / 'service') stay two.

A tag of several words ("names-tally", "seren probe") is the same as another
when it has the same words in the same order and each pair is the same word by
that rule; the punctuation between them does not matter. So "seren-loci" and
"seren-lodi" stay apart (a short word, one slip), and "memory-md" is
"memory md".
"""
from __future__ import annotations

import re
from functools import lru_cache

_WORD = re.compile(r"[a-z0-9]+")


def _edits(a: str, b: str, limit: int) -> int:
    """Edit distance (a swap of neighbours counts once), cut off past `limit`."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2: list[int] = []
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


def same_word(a: str, b: str) -> bool:
    """Equal, a plural, or one word spelled two ways (the Callosum's same_name)."""
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    if len(short) >= 4 and long_ == short + "s":
        return True
    if len(short) < 6 or a[0] != b[0]:
        return False
    allowed = 2 if len(short) >= 9 else 1
    return _edits(a, b, allowed) <= allowed


@lru_cache(maxsize=65536)
def same_tag(a: str, b: str) -> bool:
    """Whether two tags (already lowercased) are one name: equal, or the same
    words in the same order, each pair the same word."""
    if a == b:
        return True
    wa, wb = _WORD.findall(a), _WORD.findall(b)
    if not wa or len(wa) != len(wb):
        return False
    return all(same_word(x, y) for x, y in zip(wa, wb))
