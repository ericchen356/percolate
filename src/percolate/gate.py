"""Cross-encoder + calibration + tau. Used by push and by the gated pull baseline (D-013)."""

from collections.abc import Sequence
from datetime import datetime
from typing import NamedTuple

from percolate import ledger
from percolate.types import Calibrator, ChangeEvent, Ledger, Monitor, PathName, Reranker, Stopwatch


class Scored(NamedTuple):
    ce_score: float
    p_relevant: float
    passed: bool


class RelevanceGate:
    def __init__(
        self,
        path: PathName,
        tau: float,
        reranker: Reranker,
        calibrator: Calibrator,
        stopwatch: Stopwatch,
        log: Ledger,
    ) -> None:
        self._path: PathName = path
        self._tau = tau
        self._reranker = reranker
        self._calibrator = calibrator
        self._stopwatch = stopwatch
        self._log = log

    def score(
        self, pairs: Sequence[tuple[ChangeEvent, Monitor]], *, at: datetime, charged: bool = True
    ) -> tuple[list[Scored], float]:
        """Score a batch. Returns the results in order and the time the batch took."""
        if not pairs:
            return [], 0.0
        with self._stopwatch.measure() as lap:
            raw = self._reranker.score([(m.query, f"{e.title}\n{e.new_text}") for e, m in pairs])
            calibrated = self._calibrator.predict(raw)
        results = []
        for (event, monitor), ce, p in zip(pairs, raw, calibrated, strict=True):
            scored = Scored(ce, p, p >= self._tau)
            results.append(scored)
            self._log.write(
                ledger.CandidateScored(
                    path=self._path,
                    at=at,
                    event_id=event.event_id,
                    monitor_id=monitor.monitor_id,
                    ce_score=ce,
                    p_relevant=p,
                    tau=self._tau,
                    passed=scored.passed,
                    ops={ledger.CE_PAIR: 1},
                    charged=charged,
                    duration_s=lap.seconds,
                    duration_source=lap.source,
                )
            )
        return results, lap.seconds
