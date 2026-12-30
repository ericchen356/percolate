"""How long a search and a lookup take when their indexes grow (E2).

Both prices of `percolate sweep` for measured compute come from here. The same machine, one thread
and the code of the replay for both, so that they can be compared with each other. A slice is
smaller than the feed, so a larger index holds copies of its pages or monitors under other IDs. An
exact search reads every row whatever is in it, and a word is in the same share of the pages.
"""

import gc
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import fmean, median

from threadpoolctl import threadpool_limits

from percolate import runner
from percolate.config import Config
from percolate.eval import compare
from percolate.pull.doc_index import HybridDocIndex
from percolate.push.monitor_index import FlatMonitorIndex
from percolate.rundir import Run
from percolate.stream.ingest import IngestedEvent
from percolate.stream.replay import load_monitors, load_pages
from percolate.types import Monitor, Stopwatch, Vectors

Embedded = tuple[Monitor, Vectors]


@dataclass(frozen=True)
class Timed:
    size: int  # pages or monitors in the index
    rounds: tuple[float, ...]  # mean seconds per call in each round

    @property
    def seconds(self) -> float:
        return median(self.rounds)

    @property
    def each(self) -> float:
        """Seconds per page or monitor in the index."""
        return self.seconds / self.size


@dataclass(frozen=True)
class Times:
    searches: list[Timed]
    lookups: list[Timed]  # every monitor is returned, as in the large runs (D-031)
    best: list[Timed]  # the same, but only the best few are returned
    copies: list[Timed]  # the pages as they are, and as many made of two copies of half of them


def measure(
    events: Sequence[IngestedEvent],
    monitors: Sequence[Embedded],
    settled: int,
    config: Config,
    stopwatch: Stopwatch,
) -> Times:
    """`settled` is the number of pages that a search skips, because the monitor had them."""
    sizes = config.eval.timing
    since, until = window(events, config)

    def search(pool: Sequence[IngestedEvent], size: int) -> Callable[[int], object]:
        index, held = page_index(pool, size, config)
        skip = held[:: max(1, size // settled)][:settled] if settled else []

        def call(i: int) -> object:
            monitor, vectors = monitors[i % len(monitors)]
            texts = [monitor.query, *monitor.examples]
            k = config.pull.later_run_candidates
            return index.search(texts, vectors, since, until, k, skip)

        return call

    def lookup(index: FlatMonitorIndex, k: int) -> Callable[[int], object]:
        step = max(1, len(events) // sizes.calls)
        return lambda i: index.search(events[i * step % len(events)].vectors, k)

    indexes = {size: monitor_index(monitors, size) for size in sizes.monitors}
    even = len(events) // 2 * 2
    with threadpool_limits(limits=1):
        copies = [(even, search(events[:even], even)), (even, search(events[: even // 2], even))]
        return Times(
            searches=_time([(n, search(events, n)) for n in sizes.pages], config, stopwatch),
            lookups=_time([(n, lookup(x, n)) for n, x in indexes.items()], config, stopwatch),
            best=_time([(n, lookup(x, sizes.best)) for n, x in indexes.items()], config, stopwatch),
            copies=_time(copies, config, stopwatch),
        )


def _time(
    calls: Sequence[tuple[int, Callable[[int], object]]], config: Config, stopwatch: Stopwatch
) -> list[Timed]:
    """The sizes take turns, so that a slow minute of the machine does not fall on one of them."""
    sizes = config.eval.timing
    for _, call in calls:  # untimed: a running service has split its queries into words before
        for i in range(sizes.calls):
            call(i)
    # The garbage collector would search all indexes of this process again and again, which made a
    # lookup three times slower at random. Garbage of the calls themselves is still collected.
    gc.freeze()
    rounds: list[list[float]] = [[] for _ in calls]
    for _ in range(sizes.rounds):
        for (_, call), means in zip(calls, rounds, strict=True):
            laps = []
            for i in range(sizes.calls):
                with stopwatch.measure() as lap:
                    call(i)
                laps.append(lap.seconds)
            means.append(fmean(laps))
    gc.unfreeze()
    return [Timed(size, tuple(means)) for (size, _), means in zip(calls, rounds, strict=True)]


def page_index(
    events: Sequence[IngestedEvent], size: int, config: Config
) -> tuple[HybridDocIndex, list[str]]:
    index, held = HybridDocIndex(config.pull), []
    for i in range(size):
        item = events[i % len(events)]
        event_id = f"{item.event.event_id}-{i // len(events)}"
        index.add(item.event.model_copy(update={"event_id": event_id}), item.vectors)
        held.append(event_id)
    return index, held


def monitor_index(monitors: Sequence[Embedded], size: int) -> FlatMonitorIndex:
    index = FlatMonitorIndex()
    for i in range(size):
        monitor, vectors = monitors[i % len(monitors)]
        index.add(f"{monitor.monitor_id}-{i // len(monitors)}", vectors)
    return index


def window(events: Sequence[IngestedEvent], config: Config) -> tuple[datetime, datetime]:
    """The look-back of a search at the end of the slice, so that no page is left out."""
    until = max(item.event.time_seen for item in events)
    return until - timedelta(hours=config.pull.min_lookback_hours), until


def report(run: Run, config: Config) -> str:
    """Times on the pages and push-type monitors of a run, with its settings and the sizes of
    `config`, which is today's."""
    view = compare.View(run)
    if not view.compared:
        raise ValueError(f"{run.name} has no push-type monitors")
    if not (view.fixture / "pages.jsonl").exists():
        raise ValueError(f"the pages of {run.name} are gone: no slice at {view.fixture}")
    made = [
        name
        for name in ("embedder", "doc_index", "monitor_index")
        if getattr(run.config.components, name) == "fake"
    ]
    warning = []
    if made:
        warning += [f"*** FAKE COMPONENTS ({', '.join(made)}): these numbers are not results ***"]
    if run.config.latency.stopwatch == "fixed":
        warning += ["*** the stopwatch of this run is fixed: nothing was measured ***"]
    config = run.config.model_copy(update={"eval": config.eval})
    # Only what the two indexes need, so that no other model is loaded.
    kinds = config.components.model_copy(
        update={"story_clusterer": "fake", "reranker": "fake", "calibrator": "fake"}
        | {"judge": "fake"}
    )
    config = config.model_copy(update={"components": kinds})
    stopwatch = runner.build_stopwatch(config)
    parts = runner.build_components(config, stopwatch)
    events = runner.ingest_all(load_pages(view.fixture / "pages.jsonl"), config, parts)
    monitors = [
        (m, parts.embedder.embed([m.query, *m.examples], "query"))
        for m in load_monitors(view.fixture / "monitors.jsonl")
        if m.monitor_id in view.compared
    ]
    skipped = [r.excluded for r in run.records if r.type == "search_run" and r.path == "pull_gated"]
    settled = round(fmean(skipped)) if skipped else 0
    found = measure(events, monitors, settled, config, stopwatch)
    sizes = config.eval.timing
    vectors = sum(len(v) for _, v in monitors) / len(monitors)
    plain, copied = found.copies
    return "\n".join(
        [
            *warning,
            f"{len(events):,} pages and {len(monitors):,} monitors of {run.summary['fixture']}, "
            f"copied for larger indexes | one thread | median of {sizes.rounds} rounds of "
            f"{sizes.calls} calls",
            "",
            f"a search of pull, which skips {settled:,} pages that the monitor has settled:",
            _table("pages in the index", found.searches),
            "",
            f"a lookup of push, {vectors:.1f} vectors per monitor, which returns every monitor:",
            _table("monitors in the index", found.lookups),
            "",
            f"the same lookup, which returns the best {sizes.best:,} only:",
            _table("monitors in the index", found.best),
            "",
            f"do copies change the time? {plain.size:,} pages as they are: "
            f"{1e3 * plain.seconds:.2f} ms, half of them twice: {1e3 * copied.seconds:.2f} ms",
        ]
    )


def _table(name: str, timed: Sequence[Timed]) -> str:
    rows = [
        [
            f"{t.size:,}",
            f"{1e3 * t.seconds:.2f} ms",
            f"{1e3 * min(t.rounds):.2f} to {1e3 * max(t.rounds):.2f} ms",
            f"{1e6 * t.each:.2f} us",
        ]
        for t in timed
    ]
    return compare.table([name, "time", "rounds", "for each"], rows)
