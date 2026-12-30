"""What both paths cost with another number of monitors, interval or search price (E2).

Everything follows from the operation counts of one saved run, so no replay is needed. That
assumes that the mean monitor of the run is the mean monitor at any scale, and that the gate and
the judge read the same pages at every interval. `reach` shows where the second cannot be true,
and `percolate intervals` measures it.
"""

import math
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from percolate import ledger
from percolate.config import Config, Prices
from percolate.eval import compare, cost_model
from percolate.rundir import Run

# Done once per page, however many monitors there are. All other work grows with the monitors.
SHARED = {ledger.EMBED_PASSAGE, ledger.INDEX_PASSAGE}


@dataclass(frozen=True)
class Sweep:
    """The charged operations of push and one pull path, on the same monitors."""

    push: Mapping[str, float]
    pull: Mapping[str, float]
    monitors: int
    interval_minutes: float  # of the run
    prices: Prices

    @classmethod
    def of(
        cls,
        view: compare.View,
        prices: Prices,
        factor: float | None = None,
        rival: str = "pull_gated",
    ) -> "Sweep":
        """`factor` is the change rate against the run. Default: the whole feed (D-030)."""
        run = view.run
        for path in ("push", rival):
            if path not in view.paths:
                raise ValueError(f"{run.name} has no path {path}")
            if path in view.sampled:
                raise ValueError(f"{path} ran only a sample of the monitors, so it has no cost")
        if not view.compared:
            raise ValueError(f"{run.name} has no push-type monitors")
        factor = 1 / view.sampling_fraction if factor is None else factor
        push, pull = (cost_model.at_change_rate(view.ops(p), factor) for p in ("push", rival))
        return cls(push, pull, len(view.compared), run.config.pull.interval_minutes, prices)

    def cost(
        self,
        path: str,
        monitors: int,
        interval_minutes: float | None = None,
        search_price: float | None = None,
        *,
        index_charged: bool = False,
    ) -> float:
        """Dollars for the window of the run. Push has no interval and no search price.
        `index_charged` makes pull pay for the embeddings of its own index (D-026)."""
        shared, each = self._parts(path, interval_minutes, search_price, index_charged)
        return shared + monitors * each

    def crossover(
        self, interval_minutes: float, search_price: float, *, index_charged: bool = False
    ) -> int | None:
        """The number of monitors from which push costs less. None if it never does."""
        push_shared, push_each = self._parts("push", None, None, False)
        pull_shared, pull_each = self._parts("pull", interval_minutes, search_price, index_charged)
        saved = pull_each - push_each
        # The gate and the judge cancel out, but only up to rounding.
        if saved <= 0 or math.isclose(pull_each, push_each, rel_tol=1e-12):
            return None
        return max(1, math.floor((push_shared - pull_shared) / saved) + 1)

    def _parts(
        self,
        path: str,
        interval_minutes: float | None,
        search_price: float | None,
        index_charged: bool,
    ) -> tuple[float, float]:
        """The cost that does not depend on the number of monitors, and the cost of each."""
        prices = self.prices
        if search_price is not None:
            prices = prices.model_copy(update={"search": search_price})
        ops = dict(self.push if path == "push" else self.pull)
        if interval_minutes is not None and ledger.SEARCH in ops:
            ops[ledger.SEARCH] *= self.interval_minutes / interval_minutes
        once = {op: count for op, count in ops.items() if op in SHARED}
        each = {op: count for op, count in ops.items() if op not in SHARED}
        shared = cost_model.total_cost(once, prices)
        if index_charged and path != "push":
            shared += cost_model.index_upkeep(ops, prices)
        return shared, cost_model.total_cost(each, prices) / self.monitors


def reach(view: compare.View, minutes: float, factor: float) -> float:
    """The share of the pages that push scores which scheduled searches can return at all.

    A search returns a fixed number of pages, so with more news or fewer runs pull reads less
    than push. This is the best case: no search returns a page below the similarity cut.
    """
    pull = view.run.config.pull
    scored = Counter(
        r.monitor_id
        for r in view.run.records
        if r.type == "candidate_scored" and r.path == "push" and r.monitor_id in view.compared
    )
    # The first run, and all later ones with the one after the window (D-016).
    most = pull.first_run_candidates + pull.later_run_candidates * window_hours(view) * 60 / minutes
    wanted = [factor * count for count in scored.values()]
    return sum(min(count, most) for count in wanted) / sum(wanted) if wanted else 1.0


def search_compute(view: compare.View, prices: Prices, minutes: float, factor: float) -> float:
    """A search at measured compute. It reads every page of its look-back, so it costs more with
    more news. The index is taken as full, as in a service that has run for longer than that."""
    pull = view.run.config.pull
    back = max(pull.lookback_periods * minutes / 60, pull.min_lookback_hours)
    return prices.search_compute_per_page * _pages(view) * factor * back / window_hours(view)


def with_timed_lookup(view: compare.View, prices: Prices) -> Prices:
    """The lookup at its whole measured time, like the search, and not at the comparison of
    vectors alone (D-026)."""
    lookups = _pages(view) * len(view.compared)
    millions = view.ops("push").get(ledger.ANN_COMPARISON, 0) / 1e6
    if not millions:
        return prices
    price = prices.lookup_compute_per_monitor * lookups / millions
    return prices.model_copy(update={"ann_per_million_vectors": price})


def _pages(view: compare.View) -> int:
    # Every path ingests the same pages.
    return next(iter(view.run.summary["paths"].values()))["events_ingested"]


def report(run: Run, config: Config, factor: float | None = None) -> str:
    """The crossovers, and next to them what the saving is worth in all (`config` is today's).
    `factor` is the change rate against the run. Default: the whole feed (D-030)."""
    grid = config.eval.sweep
    view = compare.View(run)
    factor = 1 / view.sampling_fraction if factor is None else factor
    sweep = Sweep.of(view, config.prices, factor)  # refuses a run that lacks a path
    prices = with_timed_lookup(view, config.prices)
    sweep = replace(sweep, prices=prices)
    largest = sweep.monitors
    reached = {minutes: reach(view, minutes, factor) for minutes in grid.intervals_minutes}
    # Costs are only compared at equal recall, and pull cannot find what it cannot read.
    unequal = {m for m, share in reached.items() if share < run.config.rerank.recall_target}
    measured = {m: search_compute(view, prices, m, factor) for m in grid.intervals_minutes}

    def crossover(minutes: float, price: float, index_charged: bool = False) -> str:
        found = sweep.crossover(minutes, price, index_charged=index_charged)
        text = "never" if found is None else _count(found, largest)
        return f"{text} !" if minutes in unequal else text

    def totals(price: Mapping[float, float]) -> str:
        def cell(monitors: int, minutes: float) -> str:
            if minutes in unequal:
                return "not equal work"
            pull = sweep.cost("pull_gated", monitors, minutes, price[minutes])
            return f"{_dollars(pull)} ({_saving(sweep.cost('push', monitors), pull)})"

        rows = [
            [
                _count(monitors, largest),
                _dollars(sweep.cost("push", monitors)),
                *(cell(monitors, minutes) for minutes in grid.intervals_minutes),
            ]
            for monitors in grid.monitors
        ]
        header = [f"pull, {_interval(minutes)}" for minutes in grid.intervals_minutes]
        return compare.table(["monitors", "push", *header], rows)

    # The compute over the index of the slice alone is not a price at any other change rate.
    assumed = [price for price in prices.search_sweep if price != prices.search_compute]
    crossovers = [
        [
            _interval(m),
            f"{reached[m]:.1%}",
            crossover(m, measured[m], index_charged=True),
            crossover(m, measured[m]),
            *(crossover(m, price) for price in assumed),
        ]
        for m in grid.intervals_minutes
    ]
    hours = f"{window_hours(view):.0f} hours"
    compute = " to ".join(dict.fromkeys(_per_1000(f(measured.values())) for f in (min, max)))
    fakes = [name for name, kind in run.summary["components"].items() if kind == "fake"]
    lines = []
    if fakes:
        lines += [f"*** FAKE COMPONENTS ({', '.join(fakes)}): these numbers are not results ***"]
    if any(sweep.push.get(op, 0) != sweep.pull.get(op, 0) for op in _gate_and_judge(sweep)):
        lines += ["*** the gate and the judge did not do the same work on both paths ***"]
    lines += [
        f"run {run.name} | {run.summary['fixture']} | {hours} | {largest:,} push-type monitors, "
        f"pull every {_interval(sweep.interval_minutes)} | push against gated pull",
        f"at {factor:.3g} times the change rate of the run, which holds "
        f"{view.sampling_fraction:.3g} of the feed",
        f"* extrapolated beyond the {largest:,} monitors of the run, from their mean. Push's "
        "match.top_k has to grow with the monitors",
        "! not equal work: the searches cannot return all pages above the similarity cut, which "
        "push scores.",
        "  Pull would cost less than assumed here and may find less, so do not quote these cells.",
        "  Cells without the mark are not cleared by this: the share is a best case",
        "",
        "monitors from which push costs less, by the price of 1,000 searches.",
        f"Measured compute is {compute} here, for an operator who runs the search over the pages "
        "of its look-back.",
        "Both paths need the embeddings of the same pages: they are charged to both, or to push "
        "alone as for a bought search.",
        "A 1 there can be a few monitors, because the fixed part of a lookup is not in its price.",
        "The other prices are assumptions:",
        compare.table(
            [
                "interval",
                "pull reads at most",
                "measured, both embed",
                "measured, push embeds",
                *map(_per_1000, assumed),
            ],
            crossovers,
        ),
    ]
    flat = dict.fromkeys(grid.intervals_minutes, prices.search)
    for price, kind in (
        (flat, f"{_per_1000(prices.search)} per 1,000 searches (assumed)"),
        (measured, f"measured compute ({compute} per 1,000 searches)"),
    ):
        lines += ["", f"cost of {hours} at {kind}, and the share that push saves:", totals(price)]
    return "\n".join(lines)


def _gate_and_judge(sweep: Sweep) -> set[str]:
    ops = {*sweep.push, *sweep.pull} - SHARED - cost_model.NOT_CHARGED
    return ops - {ledger.SEARCH, ledger.ANN_COMPARISON}


def window_hours(view: compare.View) -> float:
    start, end = (datetime.fromisoformat(at) for at in view.run.summary["window"])
    return (end - start) / timedelta(hours=1)


def _count(monitors: int, largest: int) -> str:
    return f"{monitors:,} *" if monitors > largest else f"{monitors:,}"


def _dollars(value: float) -> str:
    return f"${value:,.0f}" if value >= 100 else f"${value:.3g}"


def _saving(push: float, pull: float) -> str:
    share = 1 - push / pull
    return "about 0%" if abs(share) < 0.0005 else f"{share:+.1%}"


def _interval(minutes: float) -> str:
    return f"{minutes / 60:g} h" if minutes >= 60 else f"{minutes:g} min"


def _per_1000(price: float) -> str:
    return "$" + f"{1000 * price:.6f}".rstrip("0").rstrip(".")
