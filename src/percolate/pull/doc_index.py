"""Hybrid search over the changes seen so far: BM25 + dense, fused by rank (context doc §15)."""

from collections.abc import Collection, Sequence
from datetime import datetime

import numpy as np
from numpy.typing import NDArray

from percolate.config import Pull
from percolate.pull.bm25 import GrowingBm25
from percolate.types import ChangeEvent, DocHit, Vectors


class HybridDocIndex:
    """Both searches use all texts of the monitor, its query and its examples, and score a page
    by its best match (D-018, D-024)."""

    def __init__(self, config: Pull) -> None:
        self._rrf_k = config.rrf_k
        self._depth = config.fusion_depth
        self._bm25 = GrowingBm25()
        self._ids: list[str] = []
        self._rows: dict[str, int] = {}
        self._times = _Growing(np.empty(0, dtype=np.float64))
        self._passages: _Growing | None = None
        self._starts = _Growing(np.empty(0, dtype=np.int64))  # first passage of each document

    def add(self, event: ChangeEvent, vectors: Vectors) -> None:
        if self._passages is None:
            self._passages = _Growing(np.empty((0, vectors.shape[1]), dtype=np.float32))
        self._rows[event.event_id] = len(self._ids)
        self._ids.append(event.event_id)
        self._times.extend(np.array([event.time_seen.timestamp()]))
        self._starts.extend(np.array([len(self._passages.used)]))
        self._passages.extend(vectors)
        self._bm25.add(f"{event.title}\n{event.new_text}")

    def search(
        self,
        texts: Sequence[str],
        vectors: Vectors,
        since: datetime,
        until: datetime,
        k: int,
        exclude: Collection[str] = (),
    ) -> list[DocHit]:
        if self._passages is None:
            return []
        times = self._times.used
        allowed = (times >= since.timestamp()) & (times <= until.timestamp())
        allowed[[self._rows[event_id] for event_id in exclude]] = False
        by_passage = (self._passages.used @ vectors.T).max(axis=1)
        dense = np.maximum.reduceat(by_passage, self._starts.used)
        lexical = np.max([self._bm25.scores(text) for text in texts], axis=0)
        fused: dict[str, float] = {}
        for ranking in (self._top(dense, allowed), self._top(lexical, allowed & (lexical > 0))):
            for rank, event_id in enumerate(ranking, start=1):
                fused[event_id] = fused.get(event_id, 0.0) + 1 / (self._rrf_k + rank)
        hits = [DocHit(event_id, score) for event_id, score in fused.items()]
        return sorted(hits, key=lambda hit: (-hit.score, hit.event_id))[:k]

    def _top(self, scores: NDArray, allowed: NDArray[np.bool_]) -> list[str]:
        """The best documents, with ties in the order of their IDs."""
        rows = np.flatnonzero(allowed)
        if len(rows) > self._depth:
            last = np.partition(scores[rows], -self._depth)[-self._depth]
            rows = rows[scores[rows] >= last]  # keeps every tie of the last place
        ranked = sorted((-float(scores[row]), self._ids[row]) for row in rows)
        return [event_id for _, event_id in ranked[: self._depth]]


class _Growing:
    """An array with room to spare, so that adding a page does not copy all others."""

    def __init__(self, empty: NDArray) -> None:
        self._data = empty
        self._size = 0

    @property
    def used(self) -> NDArray:
        return self._data[: self._size]

    def extend(self, rows: NDArray) -> None:
        size = self._size + len(rows)
        if size > len(self._data):
            shape = (max(size, 2 * len(self._data)), *self._data.shape[1:])
            bigger = np.empty(shape, dtype=self._data.dtype)
            bigger[: self._size] = self.used
            self._data = bigger
        self._data[self._size : size] = rows
        self._size = size
