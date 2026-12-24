"""Pull candidate step: each monitor searches the changes on a schedule (context doc §15)."""

import heapq
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime, timedelta

from percolate import ids, ledger
from percolate.config import Config
from percolate.gate import Pair, RelevanceGate, match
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
    `pull_gated`, the same similarity cut and gate (D-013, D-018).

    Nothing here may look at a verdict or at the sent-state. The warm-up relies on that.
    """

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
        # Pages the search skips, because this monitor has cut them or passed them on (D-024).
        self._settled: dict[str, set[str]] = defaultdict(set)
        # Pages that passed the gate but not the cap. They come first in the next run.
        self._waiting: dict[str, list[Candidate]] = defaultdict(list)
        self._passed_on: dict[str, set[tuple[str, str]]] = defaultdict(set)  # copy groups

    def search(
        self, run: ScheduledRun, *, last: bool, charged: bool
    ) -> tuple[list[Candidate], float]:
        """Candidates for one scheduled run, and the time the run took to find them.

        `charged` is about the search only. The last run of a monitor has no cap (D-025).
        """
        cfg = self._config
        monitor, vectors = self._monitors[run.monitor_id]
        settled = self._settled[run.monitor_id]
        lookback = max(cfg.lookback_periods * run.interval, timedelta(hours=cfg.min_lookback_hours))
        since = run.at - lookback
        k = cfg.first_run_candidates if run.is_first else cfg.later_run_candidates
        texts = [monitor.query, *monitor.examples]
        with self._stopwatch.measure() as lap:
            returned = self._index.search(texts, vectors, since, run.at, k, settled)
        similarity = {
            hit.event_id: match(self._events[hit.event_id].vectors, vectors).similarity
            for hit in returned
            if self._gate is not None
        }
        below = [e for e, value in similarity.items() if value < self._min_score]
        hits = [hit for hit in returned if hit.event_id not in below]
        self._log.write(
            ledger.SearchRun(
                path=self._path,
                at=run.at,
                monitor_id=run.monitor_id,
                since=since,
                k=k,
                new_hits=tuple((hit.event_id, hit.score) for hit in hits),
                excluded=len(settled),
                below_min_score=" ".join(event_id[: ledger.PREFIX] for event_id in below),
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
                similarity=similarity.get(hit.event_id),
            )
            for rank, hit in enumerate(hits, start=1)
        ]
        seconds = lap.seconds
        if self._gate is not None:
            settled.update(hit.event_id for hit in returned)
            passed, gate_s = self._apply_gate(self._gate, monitor, vectors, found, run.at)
            found = self._waiting.pop(run.monitor_id, []) + passed
            seconds += gate_s
        chosen, over_cap = self._cap(found, None if last else cfg.max_judged_per_run)
        settled.update(candidate.event_id for candidate in chosen)
        if self._gate is not None:
            self._waiting[run.monitor_id] = over_cap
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
                )
            )
        return chosen, seconds

    def _cap(
        self, found: Sequence[Candidate], cap: int | None
    ) -> tuple[list[Candidate], list[Candidate]]:
        """Split into pages for the judge and pages for a later run. A near-copy of a page that
        was already passed on needs no judge call, so it does not count."""
        chosen, over_cap, counted = [], [], 0
        for candidate in found:
            story = self._events[candidate.event_id].story
            group = (story.story_id, story.copy_group)
            passed_on = self._passed_on[candidate.monitor_id]
            if group not in passed_on:
                if cap is not None and counted == cap:
                    over_cap.append(candidate)
                    continue
                counted += 1
                passed_on.add(group)
            chosen.append(candidate)
        return chosen, over_cap

    def _apply_gate(
        self,
        gate: RelevanceGate,
        monitor: Monitor,
        vectors: Vectors,
        found: Sequence[Candidate],
        at: datetime,
    ) -> tuple[list[Candidate], float]:
        pairs = [Pair(self._events[c.event_id], monitor, vectors) for c in found]
        scores, seconds = gate.score(pairs, at=at)
        kept = [
            c.model_copy(update={"score": scored.score, "p_relevant": scored.p_relevant})
            for c, scored in zip(found, scores, strict=True)
            if scored.passed
        ]
        return kept, seconds
