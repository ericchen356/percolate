"""Push candidate step: each change looks up the monitors it may matter to."""

from collections.abc import Sequence

from percolate import ledger
from percolate.config import Config
from percolate.gate import Pair, RelevanceGate
from percolate.stream.ingest import IngestedEvent
from percolate.types import Candidate, Ledger, Monitor, MonitorIndex, Stopwatch, Vectors


class PushMatcher:
    def __init__(
        self,
        config: Config,
        index: MonitorIndex,
        gate: RelevanceGate,
        stopwatch: Stopwatch,
        log: Ledger,
    ) -> None:
        self._config = config.match
        self._index = index
        self._gate = gate
        self._stopwatch = stopwatch
        self._log = log
        self._monitors: dict[str, tuple[Monitor, Vectors]] = {}
        self._indexed = 0  # monitor vectors in the index

    def add_monitors(self, monitors: Sequence[tuple[Monitor, Vectors]]) -> None:
        for monitor, vectors in monitors:
            self._monitors[monitor.monitor_id] = monitor, vectors
            self._indexed += len(vectors)
            self._index.add(monitor.monitor_id, vectors)

    def match(self, item: IngestedEvent) -> tuple[list[Candidate], float]:
        """Candidates for one change, and the time from ingest to here."""
        event = item.event
        with self._stopwatch.measure() as lap:
            returned = self._index.search(item.vectors, self._config.top_k)
        hits = [hit for hit in returned if hit.score >= self._config.min_score]
        logged = returned[: len(hits) + ledger.BELOW_CUT]
        self._log.write(
            ledger.MonitorsMatched(
                path="push",
                at=event.time_seen,
                event_id=event.event_id,
                hits=tuple((hit.monitor_id, hit.score) for hit in logged),
                top_k=self._config.top_k,
                min_score=self._config.min_score,
                ops={ledger.ANN_COMPARISON: len(item.vectors) * self._indexed},
                duration_s=lap.seconds,
                duration_source=lap.source,
            )
        )
        pairs = [Pair(item, *self._monitors[hit.monitor_id]) for hit in hits]
        scores, gate_s = self._gate.score(pairs, at=event.time_seen)
        candidates = [
            Candidate(
                event_id=event.event_id,
                monitor_id=hit.monitor_id,
                path="push",
                similarity=hit.score,
                score=scored.score,
                p_relevant=scored.p_relevant,
            )
            for hit, scored in zip(hits, scores, strict=True)
            if scored.passed
        ]
        return candidates, item.duration_s + lap.seconds + gate_s
