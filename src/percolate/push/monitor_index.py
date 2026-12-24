"""The reversed index: monitor vectors, searched by each change (context doc §11.4)."""

import numpy as np

from percolate.arrays import Growing
from percolate.types import MonitorHit, Vectors


class FlatMonitorIndex:
    """Exact search over all monitor vectors. A monitor scores by its best vector.

    A removed monitor keeps its rows, which are skipped, until half of all rows are dead.
    """

    def __init__(self) -> None:
        self._reset()

    def _reset(self) -> None:
        self._ids: list[str] = []
        self._place: dict[str, int] = {}  # monitor -> position in _ids, for live monitors
        self._starts = Growing(np.empty(0, dtype=np.int64))  # first row of each monitor
        self._vectors: Growing | None = None

    def add(self, monitor_id: str, vectors: Vectors) -> None:
        """Add a monitor, or replace its vectors."""
        if not len(vectors):
            raise ValueError(f"monitor {monitor_id} has no vectors")
        if monitor_id in self._place:
            self.remove(monitor_id)
        if self._vectors is None:
            self._vectors = Growing(np.empty((0, vectors.shape[1]), dtype=np.float32))
        self._place[monitor_id] = len(self._ids)
        self._ids.append(monitor_id)
        self._starts.extend(np.array([len(self._vectors.used)]))
        self._vectors.extend(vectors)

    def remove(self, monitor_id: str) -> None:
        del self._place[monitor_id]
        if 2 * len(self._place) < len(self._ids):
            self._rebuild()

    def search(self, vectors: Vectors, k: int) -> list[MonitorHit]:
        if self._vectors is None or not self._place:
            return []
        by_row = (vectors @ self._vectors.used.T).max(axis=0)
        scores = np.maximum.reduceat(by_row, self._starts.used)
        live = np.fromiter(self._place.values(), dtype=np.int64, count=len(self._place))
        if len(live) > k:
            last = np.partition(scores[live], -k)[-k]
            live = live[scores[live] >= last]  # keeps every tie of the last place
        hits = [MonitorHit(self._ids[place], float(scores[place])) for place in live]
        return sorted(hits, key=lambda hit: (-hit.score, hit.monitor_id))[:k]

    def _rebuild(self) -> None:
        assert self._vectors is not None
        ends = [*self._starts.used[1:].tolist(), len(self._vectors.used)]
        kept = [
            (m, self._vectors.used[self._starts.used[p] : ends[p]]) for m, p in self._place.items()
        ]
        self._reset()
        for monitor_id, vectors in kept:
            self.add(monitor_id, vectors)
