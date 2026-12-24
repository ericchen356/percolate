"""Hybrid search over the changes seen so far: BM25 + dense, fused by rank (context doc §15)."""

from datetime import datetime
from typing import Any

import bm25s
import numpy as np
import Stemmer
from numpy.typing import NDArray

from percolate.config import Pull
from percolate.types import ChangeEvent, DocHit, Vectors


class HybridDocIndex:
    """BM25 searches with the monitor's query, dense search with the query and its examples.

    The BM25 index cannot grow, so `add` rebuilds it. That happens here and not in `search`,
    because upkeep of the index is not part of a search's latency.
    """

    def __init__(self, config: Pull) -> None:
        self._rrf_k = config.rrf_k
        self._depth = config.fusion_depth
        self._stemmer = Stemmer.Stemmer("english")
        self._tokens: list[list[str]] = []
        self._bm25: bm25s.BM25 | None = None  # None while no document has a word
        self._ids = np.empty(0, dtype=np.str_)
        self._times = np.empty(0, dtype=np.float64)
        self._passages: Vectors | None = None
        self._starts: list[int] = []  # first passage of each document

    def add(self, event: ChangeEvent, vectors: Vectors) -> None:
        self._ids = np.append(self._ids, event.event_id)
        self._times = np.append(self._times, event.time_seen.timestamp())
        self._starts.append(0 if self._passages is None else len(self._passages))
        self._passages = (
            vectors if self._passages is None else np.concatenate([self._passages, vectors])
        )
        self._tokens.append(self._tokenize(f"{event.title}\n{event.new_text}"))
        if any(self._tokens):
            self._bm25 = bm25s.BM25()
            self._bm25.index(self._tokens, show_progress=False)

    def search(
        self, query: str, vectors: Vectors, since: datetime, until: datetime, k: int
    ) -> list[DocHit]:
        if self._passages is None:
            return []
        in_window = (self._times >= since.timestamp()) & (self._times <= until.timestamp())
        by_passage = (self._passages @ vectors.T).max(axis=1)
        dense = np.maximum.reduceat(by_passage, self._starts)
        rankings = [self._top(dense, in_window)]
        words = self._tokenize(query)
        if self._bm25 is not None and words:
            lexical = self._bm25.get_scores(words)
            rankings.append(self._top(lexical, in_window & (lexical > 0)))
        fused: dict[str, float] = {}
        for ranking in rankings:
            for rank, event_id in enumerate(ranking, start=1):
                fused[event_id] = fused.get(event_id, 0.0) + 1 / (self._rrf_k + rank)
        hits = [DocHit(event_id, score) for event_id, score in fused.items()]
        return sorted(hits, key=lambda hit: (-hit.score, hit.event_id))[:k]

    def _top(self, scores: NDArray, allowed: NDArray[np.bool_]) -> list[str]:
        """The best documents, with ties in the order of their IDs."""
        rows = np.flatnonzero(allowed)
        order = np.lexsort((self._ids[rows], -scores[rows]))[: self._depth]
        return self._ids[rows[order]].tolist()

    def _tokenize(self, text: str) -> list[str]:
        tokens: Any = bm25s.tokenize(
            [text], stopwords="en", stemmer=self._stemmer, return_ids=False, show_progress=False
        )
        return tokens[0]
