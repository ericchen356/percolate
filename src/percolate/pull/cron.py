"""Pull candidate step: each monitor searches the changes on a schedule (context doc §15)."""

import heapq
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime, timedelta

from percolate import ids, ledger
from percolate.config import Config
from percolate.gate import RelevanceGate
from percolate.stream.ingest import IngestedEvent
from percolate.types import (
    Candidate,
    DocIndex,
    Ledger,
    Monitor,
    PathName,
    ScheduledRun,
    Stopwatch,
    Vectors,
)

STAGGER_STEPS = 3600  # resolution of the per-monitor offset, not a tunable


class CronScheduler:
    """Every monitor runs once per interval, at its own stable offset within the interval.

    Runs continue until each monitor has had one run at or after `end`, so pull is not
    penalised for the replay stopping (D-016).
    """

    def __init__(self, interval: timedelta, seed: int) -> None:
        self._interval = interval
        self._seed = seed

    def runs(
        self, monitors: Sequence[Monitor], start: datetime, end: datetime
    ) -> Iterator[ScheduledRun]:
        return heapq.merge(
            *(self._runs_of(monitor, start, end) for monitor in monitors),
            key=lambda run: (run.at, run.monitor_id),
        )

    def _runs_of(self, monitor: Monitor, start: datetime, end: datetime) -> Iterator[ScheduledRun]:
        interval = monitor.schedule or self._interval
        step = ids.stable_bucket(monitor.monitor_id, STAGGER_STEPS, f"stagger-{self._seed}")
        at = start + interval * (step / STAGGER_STEPS)
        yield ScheduledRun(monitor.monitor_id, at, True, interval)
        while at < end:
            at += interval
            yield ScheduledRun(monitor.monitor_id, at, False, interval)


class PullSearcher:
    def __init__(
        self,
        path: PathName,
        config: Config,
        monitors: Mapping[str, tuple[Monitor, Vectors]],
        events: Mapping[str, IngestedEvent],
        index: DocIndex,
        gate: RelevanceGate | None,
        stopwatch: Stopwatch,
        log: Ledger,
    ) -> None:
        self._path: PathName = path
        self._config = config.pull
        self._monitors = monitors
        self._events = events
        self._index = index
        self._gate = gate
        self._stopwatch = stopwatch
        self._log = log
        self._seen: dict[str, set[str]] = defaultdict(set)

    def search(self, run: ScheduledRun, *, charged: bool) -> tuple[list[Candidate], float]:
        """Candidates for one scheduled run, and the time the run took to find them."""
        cfg = self._config
        monitor, vector = self._monitors[run.monitor_id]
        lookback = max(cfg.lookback_periods * run.interval, timedelta(hours=cfg.min_lookback_hours))
        since = run.at - lookback
        k = cfg.first_run_candidates if run.is_first else cfg.later_run_candidates
        with self._stopwatch.measure() as lap:
            returned = self._index.search(monitor.query, vector, since, run.at, k)
        seen = self._seen[run.monitor_id]
        new = [hit for hit in returned if hit.event_id not in seen]
        chosen, over_cap = new[: cfg.max_judged_per_run], new[cfg.max_judged_per_run :]
        seen.update(hit.event_id for hit in chosen)
        self._log.write(
            ledger.SearchRun(
                path=self._path,
                at=run.at,
                monitor_id=run.monitor_id,
                since=since,
                k=k,
                new_hits=tuple((hit.event_id, hit.score) for hit in new),
                already_seen=len(returned) - len(new),
                over_cap=tuple(hit.event_id for hit in over_cap),
                ops={ledger.SEARCH: 1},
                charged=charged,
                duration_s=lap.seconds,
                duration_source=lap.source,
            )
        )
        candidates = [
            Candidate(event_id=hit.event_id, monitor_id=run.monitor_id, path=self._path, rank=rank)
            for rank, hit in enumerate(chosen, start=1)
        ]
        if self._gate is None:
            return candidates, lap.seconds
        pairs = [(self._events[c.event_id].event, monitor) for c in candidates]
        scores, gate_s = self._gate.score(pairs, at=run.at, charged=charged)
        kept = [
            c.model_copy(update={"ce_score": s.ce_score, "p_relevant": s.p_relevant})
            for c, s in zip(candidates, scores, strict=True)
            if s.passed
        ]
        return kept, lap.seconds + gate_s
