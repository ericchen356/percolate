"""The E2 result as a chart: what each way of pulling finds and costs next to push, and from how
many monitors push is the cheaper one, with what that saves.

The upper panels come from replays (`intervals`), the lower ones from the counts of the base run
(`sweep`). Every panel shows the same three prices of a search, because the price decides who is
cheaper (D-032). Everything is at the full change rate (D-030).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from percolate.config import Config
from percolate.eval import compare, intervals, sweep
from percolate.eval.chart import DASHES, INK, MUTED, SURFACE, clean, dollars, frame, pyplot
from percolate.rundir import Run

PUSH = "#257de0"
FOUND, FOUND_LATE = "#8c8c8c", "#d0d0d0"
PRICES = ("#f39b6d", "#d9571b", "#8a3410")  # one hue, darker for a dearer search
STEPS = 200  # points of a curve


@dataclass(frozen=True)
class Result:
    base: Run
    rows: tuple[intervals.Row, ...]  # one way of pulling each, against push of the base
    view: compare.View
    sweep: sweep.Sweep
    factor: float
    config: Config

    @property
    def monitors(self) -> int:
        return self.sweep.monitors

    @property
    def minutes(self) -> float:
        """The interval of the headline, at which the base run pulled."""
        return self.sweep.interval_minutes

    def equal(self, minutes: float) -> bool:
        """Whether pull can read what push reads with the limits of the base run, at best."""
        share = sweep.reach(self.view, minutes, self.factor)
        return share >= self.config.rerank.recall_target

    def sold(self, row: intervals.Row) -> bool:
        """Whether the service with the list price returns lists of this length."""
        return row.limits[1] * self.factor <= self.config.prices.search_listed_results

    def prices(self, minutes: float) -> tuple[float, float, float]:
        """Of one search: on an own index, as assumed so far, and as listed by a service."""
        prices = self.config.prices
        own = sweep.search_compute(self.view, prices, minutes, self.factor)
        return own, prices.search, prices.search_listed

    def saving(self, monitors: int, minutes: float, price: float) -> float:
        """The share that push saves on pull that reads the same pages."""
        pull = self.sweep.cost("pull_gated", monitors, minutes, price)
        return 1 - self.sweep.cost("push", monitors) / pull


def collect(base: Run, runs: Sequence[Run], labels: Run, config: Config) -> Result:
    """`runs` stand for the whole feed, so their limits have to be divided to fit. Those without
    the gate come last, as a group of their own (D-013)."""
    if len({run.folder for run in runs}) < len(runs):
        raise ValueError("a replay was given twice")
    rows = [intervals.measure(base, run, labels, config, whole_feed=True) for run in runs]
    if not any(row.gated for row in rows):
        raise ValueError("the chart needs at least one replay of gated pull")
    view = compare.View(base)
    factor = 1 / view.sampling_fraction
    today = config.pull
    limits = (today.first_run_candidates, today.later_run_candidates, today.max_judged_per_run)
    if factor > 1 and (whole := [row.name for row in rows if row.limits == limits]):
        raise ValueError(f"the limits of {', '.join(whole)} were not divided like the news")
    prices = sweep.with_timed_lookup(view, config.prices)
    return Result(
        base=base,
        rows=tuple(sorted(rows, key=lambda row: (not row.gated, row.minutes, -row.limits[1]))),
        view=view,
        sweep=sweep.Sweep.of(view, prices, factor),
        factor=factor,
        config=config,
    )


def caption(result: Result) -> str:
    summary, grid = result.base.summary, result.config.eval.sweep
    fakes = [name for name, kind in summary["components"].items() if kind == "fake"]
    pull = result.config.pull
    enough = [interval(m) for m in grid.intervals_minutes if result.equal(m)]
    return " ".join(
        [
            f"Run `{result.base.name}` on `{summary['fixture']}`, "
            f"{result.monitors:,} push-type monitors, priced at {result.factor:.3g} "
            "times its change rate, which is the whole feed.",
            "Pull has the judge and stories of push and, unless marked 'no gate', its gate. Each "
            "way of pulling was replayed with its limits divided like the news.",
            "Rows with 'no gate' send the best results of each search straight to the judge. The "
            "lower panels are about gated pull only."
            if any(not row.gated for row in result.rows)
            else "Pull without the gate did not run on these monitors, so that rival is missing.",
            f"Today a search returns {pull.later_run_candidates} results and "
            f"{pull.max_judged_per_run} pages per run go to the judge.",
            "Every length of list has the same price here. The service with the list "
            f"price returns at most {result.config.prices.search_listed_results} results, so a "
            "longer list is not sold there.",
            "The lower panels assume that pull reads every page that push reads. With the limits "
            f"of today that is possible only at: {', '.join(enough) or 'none of the intervals'}. "
            "The hollow dots need longer lists and a higher cap.",
            "Push pays for the embeddings of the pages and pull does not. If pull paid for its own "
            "too, the curve of the own index would start at 1 and stay low, and end at the same "
            "interval.",
            "Prices other than those of the judge and the list price are assumptions or measured "
            "compute.",
            "Wanted news was labelled by a model and not checked by a person.",
            *([f"Stand-ins: {', '.join(fakes)}."] if fakes else []),
        ]
    )


def markdown(result: Result) -> str:
    """The numbers of the chart."""
    push, (own, assumed, listed) = result.rows[0], result.prices(result.minutes)
    wanted = f"News found, of {push.wanted}"
    names = [f"own index ({_per_1000(own)})", _per_1000(assumed), _per_1000(listed)]
    found = [["Push", str(push.push_found), "0", *[_cost(push.push_usd)] * 3]]
    for row in result.rows:
        costs = [*map(_cost, _costs(row))]
        costs[-1] += "" if result.sold(row) else ", not sold"
        found.append([_name(result, row), str(row.found), str(row.found_last), *costs])
    grid = result.config.eval.sweep

    def mark(minutes: float) -> str:
        return interval(minutes) + ("" if result.equal(minutes) else " !")

    def count(monitors: int | None) -> str:
        return "never" if monitors is None else f"{monitors:,}{_beyond(result, monitors)}"

    def savings(monitors: int, minutes: float) -> list[str]:
        return [f"{result.saving(monitors, minutes, p):+.1%}" for p in result.prices(minutes)]

    crossovers = [
        [
            mark(m),
            count(result.sweep.crossover(m, result.prices(m)[0], index_charged=True)),
            *(count(result.sweep.crossover(m, price)) for price in result.prices(m)),
        ]
        for m in grid.intervals_minutes
    ]
    paid = ["own index, both pay for embeddings", "own index, only push pays"]
    return "\n".join(
        [
            caption(result),
            "",
            *compare.markdown_table(["Path", wanted, "only in the last run", *names], found),
            "",
            "Monitors from which push costs less than pull that reads the same pages, by the "
            "price of 1,000 searches:",
            "",
            *compare.markdown_table(["Pull every", *paid, *names[1:]], crossovers),
            "",
            f"Share that push saves on such pull, {result.monitors:,} monitors:",
            "",
            *compare.markdown_table(
                ["Pull every", *names],
                [[mark(m), *savings(result.monitors, m)] for m in grid.intervals_minutes],
            ),
            "",
            f"The same {_every(result.minutes)}, by the number of monitors:",
            "",
            *compare.markdown_table(
                ["Monitors", *names],
                [
                    [f"{n:,}{_beyond(result, n)}", *savings(n, result.minutes)]
                    for n in (1, *grid.monitors)
                ],
            ),
            "",
            f"* extrapolated beyond the {result.monitors:,} monitors of the run",
            "! with the limits of the run pull cannot read the same pages",
        ]
    )


def draw(result: Result, path: Path) -> None:
    plt = pyplot()
    figure = plt.figure(figsize=(11, 9.4), layout="constrained")
    upper, lower = figure.subfigures(2, 1, height_ratios=[1.12, 1])
    news, cost = upper.subplots(1, 2, width_ratios=[1, 1.75], sharey=True)
    count, saved = lower.subplots(1, 2)
    hours = f"{sweep.window_hours(result.view):.0f} hours"
    frame(
        figure,
        f"Push against pull at three prices of a search: {result.monitors:,} "
        f"monitors, {hours}, estimated for the whole feed",
        caption(result),
    )
    _news_panel(news, result)
    _cost_panel(cost, result, hours)
    _count_panel(count, result)
    _saving_panel(saved, result)
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=160, facecolor=SURFACE)
    plt.close(figure)


def _news_panel(axis: Any, result: Result) -> None:
    push = result.rows[0]
    axis.barh(0, push.push_found, height=0.5, color=PUSH)
    axis.annotate(str(push.push_found), (push.push_found, 0), **_beside(6))
    places = _places(result)
    for at, row in zip(places, result.rows, strict=True):
        early = row.found - row.found_last
        axis.barh(at, early, height=0.5, color=FOUND)
        axis.barh(
            *(at, row.found_last),
            **{"left": early, "height": 0.5, "color": FOUND_LATE},
            **{"edgecolor": SURFACE, "linewidth": 1.5 if row.found_last else 0},
        )
        axis.annotate(str(row.found), (row.found, at), **_beside(6))
    axis.set_yticks(
        [0, *places],
        ["Push", *(_name(result, row) for row in result.rows)],
        color=INK,
    )
    axis.set_ylim(places[-1] + 0.6, -0.6)
    axis.set_xlim(0, push.wanted * 1.08)
    axis.set_xlabel("Light: only in the last run, which has no cap")
    clean(axis, f"News found, of {push.wanted} pieces", "x")


def _cost_panel(axis: Any, result: Result, hours: str) -> None:
    from matplotlib.ticker import FuncFormatter, NullFormatter

    push = result.rows[0].push_usd
    axis.axvline(push, color=MUTED, linewidth=1.5, linestyle=DASHES, zorder=1)
    axis.plot(push, 0, **_dot(PUSH))
    axis.annotate(_cost(push), (push, 0), **_beside(9))
    names = ("own index", "assumed", "lowest list price with a known rule")
    for at, row in zip(_places(result), result.rows, strict=True):
        costs = _costs(row)
        axis.plot([min(costs), max(costs)], [at, at], color=FOUND_LATE, linewidth=2, zorder=1)
        for usd, color in zip(costs, PRICES, strict=True):
            axis.plot(usd, at, **_dot(color))
        # The cheapest and the dearest, so that neither side of the range goes unread.
        axis.annotate(_cost(costs[0]), (costs[0], at), **{**_beside(-9), "ha": "right"})
        text = _cost(costs[-1]) + ("" if result.sold(row) else ", not sold")
        axis.annotate(text, (costs[-1], at), **_beside(9))
    for price, name, color in zip(result.prices(result.minutes), names, PRICES, strict=True):
        axis.plot([], [], **_dot(color), linestyle="none", label=f"{_per_1000(price)}, {name}")
    axis.set_xscale("log")
    axis.xaxis.set_major_formatter(FuncFormatter(lambda value, _: dollars(value)))
    axis.xaxis.set_minor_formatter(NullFormatter())
    axis.margins(x=0.13)
    axis.set_xlabel(f"Cost of {hours} (log scale). Dashed: push")
    axis.tick_params(labelleft=False)
    clean(axis, "Cost, by the price of 1,000 searches", "x")
    # Above the rows without the gate: beside the cheapest rows of the others there is room.
    places = _places(result)
    open_rows = [at for at, row in zip(places, result.rows, strict=True) if not row.gated]
    bottom = (places[-1] + 1 - open_rows[0]) / (places[-1] + 1.2) if open_rows else 0
    axis.legend(
        **{
            "loc": "lower right",
            "bbox_to_anchor": (1, bottom),
            "frameon": True,
            "framealpha": 1,
            "edgecolor": SURFACE,
        },
        **{"fontsize": 9, "labelcolor": INK, "handletextpad": 0.2},
    )


def _count_panel(axis: Any, result: Result) -> None:
    """The crossover against the interval. A curve ends where push never gets cheaper."""
    grid = result.config.eval.sweep
    low, high = min(grid.intervals_minutes), max(grid.intervals_minutes)
    most = max(grid.monitors)
    steps = _steps(low, high)
    for place, color in enumerate(PRICES):
        found = [
            (m, n)
            for m in steps
            if (n := result.sweep.crossover(m, result.prices(m)[place])) is not None
        ]
        shown = [(m, n) for m, n in found if n <= most]
        if not shown:
            continue
        axis.plot(*zip(*shown, strict=True), color=color, linewidth=2, solid_capstyle="round")
        minutes, monitors = shown[-1]
        ends = found[-1][0] < high
        text = f"never above {found[-1][0] / 60:.0f} h" if ends else f"{monitors:,}"
        axis.annotate(text, (minutes, monitors), **_beside(7))
        for m in grid.intervals_minutes:
            n = result.sweep.crossover(m, result.prices(m)[place])
            if n is None or n > most:
                continue
            axis.plot(m, n, **_dot(color, hollow=not result.equal(m)))
            if ends:
                # Away from the line that marks the size of the run.
                below = {**_beside(8), "xytext": (8, -9)}
                above = {**_beside(0), "xytext": (0, 11), "ha": "right"}
                axis.annotate(f"{n:,}", (m, n), **(below if n <= result.monitors else above))
    axis.axhline(result.monitors, color=MUTED, linewidth=1.5, linestyle=DASHES, zorder=1)
    axis.annotate(
        f"{result.monitors:,} in the run, extrapolated above",
        *((1, result.monitors),),
        xycoords=("axes fraction", "data"),
        **{"xytext": (0, 4), "textcoords": "offset points", "ha": "right"},
        **{"color": MUTED, "fontsize": 9},
    )
    axis.set_yscale("log")
    axis.set_ylim(0.7, most)
    axis.set_yticks([10**i for i in range(6) if 10**i <= most])
    axis.yaxis.set_major_formatter(lambda value, _: f"{value:,.0f}")
    axis.set_ylabel("Monitors (log scale)")
    _by_interval(axis, grid.intervals_minutes)
    clean(axis, "Monitors from which push is cheaper", "y")


def _saving_panel(axis: Any, result: Result) -> None:
    """What the crossover beside it is worth."""
    minutes = result.config.eval.sweep.intervals_minutes
    steps = _steps(min(minutes), max(minutes))
    axis.axhline(0, color=MUTED, linewidth=1.5, linestyle=DASHES, zorder=1)
    for place, color in enumerate(PRICES):

        def saved(m: float, place: int = place) -> float:
            return result.saving(result.monitors, m, result.prices(m)[place])

        axis.plot(steps, [saved(m) for m in steps], color=color, linewidth=2)
        for m in minutes:
            axis.plot(m, saved(m), **_dot(color, hollow=not result.equal(m)))
            if place:  # on an own index it is about 0 at every interval
                last = m == max(minutes)  # there the curves run together
                at = _beside(9) if last else {**_beside(3), "xytext": (3, 12)}
                axis.annotate(f"{saved(m):.0%}", (m, saved(m)), **at)
    axis.annotate("about 0%", (min(minutes), 0), **{**_beside(0), "xytext": (0, -13)})
    axis.set_ylim(-0.12, 1.04)
    axis.set_yticks([0, 0.25, 0.5, 0.75, 1], ["0%", "25%", "50%", "75%", "100%"])
    _by_interval(axis, minutes)
    clean(axis, f"Share that push saves, {result.monitors:,} monitors", "y")


def _steps(low: float, high: float) -> list[float]:
    return [low * (high / low) ** (i / STEPS) for i in range(STEPS + 1)]


def _by_interval(axis: Any, minutes: Sequence[float]) -> None:
    axis.set_xscale("log")
    axis.set_xticks(minutes, [interval(m) for m in minutes])
    axis.minorticks_off()
    axis.set_xlim(min(minutes) / 1.25, max(minutes) * 1.9)
    axis.set_xlabel("Pull every (log scale), if it reads the same pages as push")


def _dot(color: str, *, hollow: bool = False) -> dict[str, Any]:
    ring = {"markeredgecolor": SURFACE, "markeredgewidth": 1.5}
    if hollow:
        ring = {"markeredgecolor": color, "markeredgewidth": 2, "markerfacecolor": SURFACE}
    return {"marker": "o", "markersize": 9, "color": color, "zorder": 3, **ring}


def _beside(points: float) -> dict[str, Any]:
    place = {"xytext": (points, 0), "textcoords": "offset points", "va": "center"}
    # On its own ground, so that no line runs through it.
    ground = {"facecolor": SURFACE, "edgecolor": "none", "pad": 1.0}
    return {**place, "color": INK, "fontsize": 9, "bbox": ground, "zorder": 2}


def _places(result: Result) -> list[float]:
    """Of the rows, below push at 0. A gap sets off those without the gate."""
    return [at + (0 if row.gated else 0.5) for at, row in enumerate(result.rows, start=1)]


def _name(result: Result, row: intervals.Row) -> str:
    """With the limits that the run stands for, and not the divided ones."""
    _, results, cap = (round(limit * result.factor) for limit in row.limits)
    gate = "" if row.gated else ", no gate"
    return f"{_every(row.minutes).capitalize()}, {results} results, cap {cap}{gate}"


def _costs(row: intervals.Row) -> tuple[float, float, float]:
    return row.pull_compute_usd, row.pull_usd, row.pull_listed_usd


def _beyond(result: Result, monitors: int) -> str:
    return " *" if monitors > result.monitors else ""


def _every(minutes: float) -> str:
    return "every " + {60.0: "hour", 1440.0: "day"}.get(minutes, interval(minutes))


def interval(minutes: float) -> str:
    if minutes >= 1440:
        return f"{minutes / 1440:g} day"
    return f"{minutes / 60:g} h" if minutes >= 60 else f"{minutes:g} min"


def _cost(usd: float) -> str:
    return f"${usd:,.0f}" if usd >= 100 else f"${usd:.3g}"


def _per_1000(price: float) -> str:
    return dollars(1000 * price)
