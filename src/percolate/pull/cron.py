"""Pull candidate step: each monitor searches the changes on a schedule (context doc §15)."""

import heapq
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime, timedelta

from percolate import ids, ledger
from percolate.config import Config
from percolate.gate import RelevanceGate, Scored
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
    """Pull gets what push has, except the trigger: the example headlines in its query and, in
    `pull_gated`, the same similarity cut and cross-encoder gate (D-013, D-018)."""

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
        self._min_score = config.match.min_score
        self._monitors = monitors
        self._events = events
        self._index = index
        self._gate = gate
        self._stopwatch = stopwatch
        self._log = log
        self._seen: dict[str, set[str]] = defaultdict(set)
        # Pairs that passed the gate but not the cap. They are not scored, or charged, again.
        self._waiting: dict[tuple[str, str], Scored] = {}

    def search(self, run: ScheduledRun, *, charged: bool) -> tuple[list[Candidate], float]:
        """Candidates for one scheduled run, and the time the run took to find them."""
        cfg = self._config
        monitor, vectors = self._monitors[run.monitor_id]
        lookback = max(cfg.lookback_periods * run.interval, timedelta(hours=cfg.min_lookback_hours))
        since = run.at - lookback
        k = cfg.first_run_candidates if run.is_first else cfg.later_run_candidates
        with self._stopwatch.measure() as lap:
            returned = self._index.search(monitor.query, vectors, since, run.at, k)
        seen = self._seen[run.monitor_id]
        new = [hit for hit in returned if hit.event_id not in seen]
        similar = {
            hit.event_id: float((self._events[hit.event_id].vectors @ vectors.T).max())
            for hit in new
            if self._gate is not None
        }
        below = [event_id for event_id, score in similar.items() if score < self._min_score]
        self._log.write(
            ledger.SearchRun(
                path=self._path,
                at=run.at,
                monitor_id=run.monitor_id,
                since=since,
                k=k,
                new_hits=tuple((hit.event_id, hit.score) for hit in new),
                already_seen=len(returned) - len(new),
                below_min_score=tuple(below),
                ops={ledger.SEARCH: 1},
                charged=charged,
                duration_s=lap.seconds,
                duration_source=lap.source,
            )
        )
        found = [
            Candidate(
                event_id=hit.event_id,
                monitor_id=run.monitor_id,
                path=self._path,
                rank=rank,
                ann_score=similar.get(hit.event_id),
            )
            for rank, hit in enumerate(new, start=1)
            if hit.event_id not in below
        ]
        gate_s = 0.0
        if self._gate is not None:
            found, gate_s = self._apply_gate(self._gate, monitor, found, run.at, charged)
        chosen, over_cap = found[: cfg.max_judged_per_run], found[cfg.max_judged_per_run :]
        for candidate in over_cap:
            story = self._events[candidate.event_id].story
            self._log.write(
                ledger.JudgeSkipped(
                    path=self._path,
                    at=run.at,
                    event_id=candidate.event_id,
                    monitor_id=run.monitor_id,
                    reason="over_cap",
                    story_id=story.story_id,
                    copy_group=story.copy_group,
                    charged=charged,
                )
            )
        # Whatever was cut or judged is settled. Only the pages over the cap come back.
        seen.update({hit.event_id for hit in new} - {c.event_id for c in over_cap})
        return chosen, lap.seconds + gate_s

    def _apply_gate(
        self,
        gate: RelevanceGate,
        monitor: Monitor,
        found: list[Candidate],
        at: datetime,
        charged: bool,
    ) -> tuple[list[Candidate], float]:
        keys = [(monitor.monitor_id, c.event_id) for c in found]
        fresh = [key for key in keys if key not in self._waiting]
        pairs = [(self._events[event_id].event, monitor) for _, event_id in fresh]
        scores, seconds = gate.score(pairs, at=at, charged=charged)
        known = {**self._waiting, **dict(zip(fresh, scores, strict=True))}
        self._waiting.update({key: known[key] for key in fresh if known[key].passed})
        kept = [
            c.model_copy(
                update={"ce_score": known[key].ce_score, "p_relevant": known[key].p_relevant}
            )
            for key, c in zip(keys, found, strict=True)
            if known[key].passed
        ]
        return kept, seconds
