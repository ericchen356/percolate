"""BM25 that can grow. `bm25s` has to rebuild its index for every new page.

Same formula and defaults as `bm25s` ("lucene"), and tests hold the two together. Scores are
computed at search time, because each new document changes the statistics of all others.
"""

import math
from array import array
from collections import Counter
from collections.abc import Sequence
from functools import lru_cache
from typing import Any

import bm25s
import numpy as np
import Stemmer
from numpy.typing import NDArray

K1, B = 1.5, 0.75  # the defaults of bm25s
STEMMER = Stemmer.Stemmer("english")


class GrowingBm25:
    def __init__(self) -> None:
        # Per word: the documents that contain it and how often.
        self._postings: dict[str, tuple[array[int], array[int]]] = {}
        self._lengths: array[int] = array("q")
        self._total = 0

    def add(self, text: str) -> None:
        tokens = tokenize(text)
        for word, count in Counter(tokens).items():
            documents, counts = self._postings.setdefault(word, (array("q"), array("q")))
            documents.append(len(self._lengths))
            counts.append(count)
        self._lengths.append(len(tokens))
        self._total += len(tokens)

    def scores(self, text: str) -> NDArray[np.float64]:
        """One score per document, in the order they were added. 0 means no word in common."""
        size = len(self._lengths)
        found = np.zeros(size)
        if not self._total:
            return found
        # Copies, because an array cannot grow while numpy still looks at its memory.
        lengths = np.array(self._lengths, dtype=np.float64)
        norm = K1 * (1 - B + B * lengths / (self._total / size))
        for word in tokenize(text):
            if word in self._postings:
                rows, counts = (np.array(part, dtype=np.int64) for part in self._postings[word])
                idf = math.log(1 + (size - len(rows) + 0.5) / (len(rows) + 0.5))
                found[rows] += idf * counts / (counts + norm[rows])
        return found


@lru_cache(maxsize=20_000)  # a monitor searches with the same texts at every run
def tokenize(text: str) -> Sequence[str]:
    tokens: Any = bm25s.tokenize(
        [text], stopwords="en", stemmer=STEMMER, return_ids=False, show_progress=False
    )
    return tokens[0]
