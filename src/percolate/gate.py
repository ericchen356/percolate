"""Relevance score + calibration + tau. Used by push and by the gated pull baseline (D-013)."""

from collections.abc import Sequence
from datetime import datetime
from typing import NamedTuple

from percolate import ledger
from percolate.config import Rerank
from percolate.stream.ingest import IngestedEvent
from percolate.types import (
    Calibrator,
    ChangeEvent,
    Ledger,
    Monitor,
    PathName,
    Reranker,
    Stopwatch,
    Vectors,
)


class Pair(NamedTuple):
    item: IngestedEvent
    monitor: Monitor
    vectors: Vectors  # of the monitor: the query first, then its examples


class Scored(NamedTuple):
    score: float
    p_relevant: float
    passed: bool


class Match(NamedTuple):
    similarity: float  # best pair of page vector and monitor vector
    example: int | None  # the monitor's example nearest to the page


def match(passages: Vectors, monitor: Vectors) -> Match:
    best = (passages @ monitor.T).max(axis=0)
    return Match(float(best.max()), int(best[1:].argmax()) if len(best) > 1 else None)


class RelevanceGate:
    """The cross-encoder reads the page against the query and against the nearest example, and
    the higher score counts (D-027), or against the whole request at once (`rerank.reads`). The
    scorer `similarity` uses the embeddings alone."""

    def __init__(
        self,
        path: PathName,
        config: Rerank,
        reranker: Reranker,
        calibrator: Calibrator,
        stopwatch: Stopwatch,
        log: Ledger,
    ) -> None:
        self._path: PathName = path
        self._config = config
        self._reranker = reranker
        self._calibrator = calibrator
        self._stopwatch = stopwatch
        self._log = log

    def score(self, pairs: Sequence[Pair], *, at: datetime) -> tuple[list[Scored], float]:
        """Score a batch. Returns the results in order and the time the batch took."""
        if not pairs:
            return [], 0.0
        with self._stopwatch.measure() as lap:
            matches = [match(pair.item.vectors, pair.vectors) for pair in pairs]
            read: list[list[float]] = [[] for _ in pairs]
            if self._config.scorer == "cross_encoder":
                texts = [
                    pair_texts(pair.monitor, pair.item.event, found.example, self._config.reads)
                    for pair, found in zip(pairs, matches, strict=True)
                ]
                flat = iter(self._reranker.score([t for each in texts for t in each], lap))
                read = [[next(flat) for _ in each] for each in texts]
            raw = [max(r) if r else m.similarity for r, m in zip(read, matches, strict=True)]
            calibrated = self._calibrator.predict(raw)
        results = []
        for pair, found, scores, value, p in zip(
            pairs, matches, read, raw, calibrated, strict=True
        ):
            scored = Scored(value, p, p >= self._config.tau)
            results.append(scored)
            self._log.write(
                ledger.CandidateScored(
                    path=self._path,
                    at=at,
                    event_id=pair.item.event.event_id,
                    monitor_id=pair.monitor.monitor_id,
                    similarity=found.similarity,
                    example=found.example,
                    query_score=scores[0] if scores else None,
                    example_score=scores[1] if len(scores) > 1 else None,
                    score=value,
                    p_relevant=p,
                    tau=self._config.tau,
                    passed=scored.passed,
                    ops={ledger.CE_PAIR: len(scores)} if scores else {},
                    # The batch is scored in one call, so its time is shared out evenly.
                    duration_s=lap.seconds / len(pairs),
                    duration_source=lap.source,
                )
            )
        return results, lap.seconds


def pair_texts(
    monitor: Monitor, event: ChangeEvent, example: int | None, reads: str
) -> list[tuple[str, str]]:
    """What the cross-encoder reads for one page and one monitor."""
    page = f"{event.title}\n{event.new_text}"
    if reads == "request":
        return [("\n".join([monitor.query, *(f"- {x}" for x in monitor.examples)]), page)]
    texts = [(monitor.query, page)]
    if example is not None:
        texts.append((monitor.examples[example], page))
    return texts
