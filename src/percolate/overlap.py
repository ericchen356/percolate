"""Words, numbers and shared parts of two texts, for the near-copy check and the fakes."""

import re
from array import array
from collections.abc import Hashable

import numpy as np
from numpy.typing import NDArray

_STOPWORDS = frozenset(
    "a an and any are as at be by for from has have in into is it its new of on or that the "
    "their this to was were what when which who will with".split()
)


def words(text: str) -> list[str]:
    """Lower-case content words, with plural and possessive endings removed."""
    found = re.findall(r"[$£€]?\d[\d.,]*\d|[$£€]?\d|[a-z]+", text.lower().replace("’", "'"))
    kept = [w for w in found if w not in _STOPWORDS and (len(w) > 1 or not w.isalpha())]
    return [w[:-1] if len(w) > 3 and w.endswith("s") and w[-2] != "s" else w for w in kept]


def numbers(text: str) -> set[str]:
    return {w for w in words(text) if any(c.isdigit() for c in w)}


def overlap(query: str, text: str) -> float:
    """Share of the query's words that occur in the text."""
    wanted = set(words(query))
    return len(wanted & set(words(text))) / len(wanted) if wanted else 0.0


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


class Overlap:
    """How many items a set shares with each earlier set, without comparing them one by one."""

    def __init__(self) -> None:
        self._holders: dict[Hashable, array[int]] = {}
        self._sizes: array[int] = array("q")

    def shared(self, items: set) -> NDArray[np.int64]:
        rows = [np.array(self._holders[x], dtype=np.int64) for x in items if x in self._holders]
        return np.bincount(np.concatenate(rows or [_NONE]), minlength=len(self._sizes))

    def jaccard(self, items: set) -> NDArray[np.float64]:
        shared = self.shared(items)
        return shared / np.maximum(len(items) + np.array(self._sizes) - shared, 1)

    def add(self, items: set) -> None:
        for item in items:
            self._holders.setdefault(item, array("q")).append(len(self._sizes))
        self._sizes.append(len(items))


_NONE = np.empty(0, dtype=np.int64)
