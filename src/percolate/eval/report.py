"""The push-vs-pull result (E1) as a table, a chart and the text that must go with them.

Everything is computed from saved runs. The caption and the limits are part of the output, so
that no number leaves the repo without its dataset, scale and stand-ins.
"""

import math
import textwrap
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from percolate import ledger
from percolate.eval import blind, compare, cost_model, metrics
from percolate.rundir import Run

NAMES = {"push": "Push", "pull_gated": "Gated pull", "pull": "Ungated pull"}
NO_CE = "without the cross-encoder"
KEPT_SHARES = (0.5, 0.75, 0.9, 0.95)

# Each limit with the side it favours. The run's own numbers are not repeated here.
LIMITS = (
    "Stories are grouped by a word-overlap stand-in, the same one on every path. Duplicate "
    "alerts are therefore not reported. It splits some events, which costs all paths about the "
    "same extra judge calls. Recall does not use these groups: the labeller grouped the wanted "
    "pages by event.",
    "Recall is pooled: it counts news that at least one path alerted on. News that all paths "
    "missed is not in it, so the true recall of every path is lower. Ungated pull judges the most "
    "pages and so finds nearly the whole pool by construction. The control "
    "pages below show how much news the judge may have turned down on every path.",
    "The labels come from a language model that saw neither the path nor the judge's answer. "
    "It is the model that the judge escalates to, with another prompt and more effort, so it may "
    "share the judge's mistakes. No person has checked the labels.",
    "The threshold was fitted on 19 monitors of the small fixture, whose labels no person has "
    "checked. Nothing was tuned on this run.",
    "The costs hold at the recall shown. A gate that keeps more news sends more pages to the "
    "judge on push and on gated pull alike, so both get dearer and the ratio between them "
    "shrinks.",
    "Pages are cut to their first 60 words on every path.",
    "One search carries up to six query texts for the price of one. Favours pull.",
    "Embedding pull's document index is not charged in the chart. Favours pull. The table has a "
    "line with it. Updating either index is not timed.",
    "Costs at the full change rate assume that the rest of the news has the same mix, and that "
    "pull's limit of judged pages per run is not reached more often. The limit would save pull "
    "judge calls and delay or lose alerts.",
    "Prices of search, embedding, lookup and cross-encoder are assumptions (D-007, D-026). Only "
    "the judge's token prices are list prices.",
    "Ungated pull's latency covers only its sample of the monitors, the others cover all.",
    "Latency is service time without queueing, with the embedder and the cross-encoder on one "
    "consumer GPU and nothing else running. The delay between publication and crawl is not "
    "known for these pages and is not included.",
)


@dataclass(frozen=True)
class PathResult:
    name: str
    recall: metrics.Ratio | None
    precision: metrics.Ratio | None
    latency: tuple[float, float] | None
    ops: dict[str, int] | None  # None for a path that ran only a sample of the monitors
    alerts: int  # on the monitors that all paths ran


@dataclass(frozen=True)
class Result:
    run: Run
    view: compare.View
    paths: dict[str, PathResult]
    versus: dict[str, metrics.Difference | None]  # recall of push minus the other path
    labels: list[blind.BlindLabel] | None
    near_misses: int  # pages above the similarity cut that the judge turned down
    curve: list[tuple[int, int]]  # wanted news kept, and pages judged, at ever lower cuts
    wanted: int
    changes: int
    hours: float

    @property
    def scale(self) -> float:
        """How many times more changes the whole feed has than this slice."""
        return 1 / self.view.sampling_fraction

    def cost(self, path: str, search_price: float | None = None, factor: float = 1) -> float:
        prices = self.run.config.prices
        if search_price is not None:
            prices = prices.model_copy(update={"search": search_price})
        ops = self.paths[path].ops
        assert ops is not None, f"{path} ran only a sample of the monitors"
        return cost_model.total_cost(cost_model.at_change_rate(ops, factor), prices)

    def break_even(self, path: str, factor: float = 1) -> float | None:
        """The search price at which this pull path costs as much as push."""
        push, pull = (self.paths[p].ops for p in ("push", path))
        assert push is not None and pull is not None
        push, pull = (cost_model.at_change_rate(ops, factor) for ops in (push, pull))
        return cost_model.break_even_search_price(push, pull, self.run.config.prices)


def collect(run: Run) -> Result:
    view = compare.View(run)
    config = run.config
    labels = blind.load(run.folder)
    sampling: dict[str, Any] = {
        "bootstrap_samples": config.eval.bootstrap_samples,
        "confidence": config.eval.confidence,
        "seed": config.seed,
    }
    scores = {}
    if labels is not None:
        cited = {
            (a.monitor_id, e)
            for path in view.paths
            for a in view.alerts(path, view.shared)
            for e in a.source_event_ids
        }
        if unknown := cited - {(x.monitor_id, x.event_id) for x in labels}:
            raise ValueError(f"{len(unknown)} alerted pages have no label: run blind-label again")
        truth = blind.as_labels(labels)
        scores = {
            path: metrics.score(view.alerts(path, view.shared), truth, view.shared, **sampling)
            for path in view.paths
        }
    paths = {}
    for path in view.paths:
        whole = path not in view.sampled
        over = view.compared if whole else view.shared
        paths[path] = PathResult(
            name=NAMES[path],
            recall=scores[path].recall if scores else None,
            precision=scores[path].precision if scores else None,
            latency=metrics.percentiles(view.latencies(path, over)),
            ops=view.ops(path) if whole else None,
            alerts=len(view.alerts(path, view.shared)),
        )
    start, end = (datetime.fromisoformat(t) for t in run.summary["window"])
    return Result(
        run=run,
        view=view,
        paths=paths,
        versus={
            path: metrics.recall_difference(scores["push"], scores[path], **sampling)
            for path in view.paths
            if scores and path != "push"
        },
        labels=labels,
        near_misses=len(blind.near_misses([run], view.shared)),
        curve=gate_curve(run.records, labels or (), view.shared),
        wanted=len({(x.monitor_id, x.news) for x in labels or () if x.alerted and x.wanted}),
        changes=max(s["events_ingested"] for s in run.summary["paths"].values()),
        hours=(end - start) / timedelta(hours=1),
    )


def gate_curve(
    records: Sequence[ledger.LedgerRecord],
    labels: Sequence[blind.BlindLabel],
    monitors: Collection[str],
) -> list[tuple[int, int]]:
    """For each piece of wanted news that the gate scored, in order of score: how many of them a cut
    at its score keeps, and how many pages of all these monitors would go to the judge."""
    news = {(x.monitor_id, x.event_id): x.news for x in labels if x.alerted and x.wanted}
    scores: list[float] = []
    best: dict[tuple[str, str], float] = {}
    for r in records:
        if r.type != "candidate_scored" or r.path != "pull_gated" or r.monitor_id not in monitors:
            continue
        scores.append(r.score)
        if event := news.get((str(r.monitor_id), str(r.event_id))):
            key = (str(r.monitor_id), event)
            best[key] = max(r.score, best.get(key, r.score))
    cuts = sorted(best.values(), reverse=True)
    return [(kept, sum(s >= cut for s in scores)) for kept, cut in enumerate(cuts, start=1)]


def markdown(result: Result, ablation: Result | None, chart: str) -> str:
    """The report: headline table, prices, chart, caption and limits."""
    run, view = result.run, result.view
    prices = run.config.prices
    columns: list[tuple[str, Result, str]] = [
        (NAMES[path], result, path) for path in ("push", "pull_gated", "pull") if path in view.paths
    ]
    if ablation is not None:
        if (ablation.run.summary["fixture"], ablation.labels) != (
            run.summary["fixture"],
            result.labels,
        ):
            raise ValueError("the runs were labelled apart: give both to one blind-label call")
        columns += [(f"{NAMES[path]} {NO_CE}", ablation, path) for path in ("push", "pull_gated")]

    def priced(cell) -> list[str]:
        return [cell(r, p) if r.paths[p].ops is not None else "sample only" for _, r, p in columns]

    def count(op: str) -> list[str]:
        return priced(lambda r, p: f"{(r.paths[p].ops or {}).get(op, 0):,}")

    rows = [
        ["Pooled recall", *(_ratio(r.paths[p].recall) for _, r, p in columns)],
        ["Precision", *(_ratio(r.paths[p].precision) for _, r, p in columns)],
        [
            "Pipeline latency p50 / p95",
            *(compare.durations(r.paths[p].latency) for _, r, p in columns),
        ],
        ["Searches", *count(ledger.SEARCH)],
        ["Cross-encoder pairs", *count(ledger.CE_PAIR)],
        ["Judge calls", *count(ledger.JUDGE_CALL)],
        ["Cost, sampled news", *priced(lambda r, p: f"${r.cost(p):.3g}")],
        [
            "Same, with pull's index charged",
            *priced(
                lambda r, p: (
                    f"${r.cost(p) + cost_model.index_upkeep(r.paths[p].ops or {}, prices):.3g}"
                )
            ),
        ],
        [
            f"Cost, all news (x{result.scale:.3g})",
            *priced(lambda r, p: f"${r.cost(p, factor=r.scale):.3g}"),
        ],
    ]
    sweep = [
        [
            _dollars(price),
            *(
                f"${result.cost(path, price, factor):.3g}"
                for factor in (1, result.scale)
                for path in ("push", "pull_gated")
            ),
        ]
        for price in prices.search_sweep
    ]
    lines = [
        "# E1: push against scheduled pull",
        "",
        f"![Cost, recall and latency]({chart})",
        "",
        caption(result),
        "",
        *_table(["", *(name for name, _, _ in columns)], rows),
        "",
        f"Costs are for {result.hours:.0f} hours and {len(view.compared):,} monitors, at "
        f"${prices.search:g} per search. Recall and precision use the {len(view.shared)} monitors "
        "that every path ran.",
        "",
    ]
    if result.versus:
        lines += ["Recall of push minus the other path, paired by monitor:", ""]
        lines += [
            f"- against {NAMES[path].lower()}: {compare.difference(found)}"
            for path, found in result.versus.items()
        ]
        lines.append("")
    lines += _control_section(result)
    lines += _gate_section(result, ablation)
    lines += [
        "## Cost by search price",
        "",
        "Exa lists $2 per 1,000 monitor runs ($0.002), which includes more than retrieval.",
        "",
        *_table(
            [
                "Price per search",
                "Push, sampled news",
                "Gated pull, sampled news",
                "Push, all news",
                "Gated pull, all news",
            ],
            sweep,
        ),
        "",
        f"Break-even price per search: {_price(result.break_even('pull_gated'))} on the sampled "
        f"news, {_price(result.break_even('pull_gated', result.scale))} at the full change rate. "
        "Push is cheaper above it.",
        "",
        "## What limits this result",
        "",
        *(f"- {limit}" for limit in LIMITS),
        "",
    ]
    return "\n".join(lines)


def _control_section(result: Result) -> list[str]:
    controls = [x.wanted for x in result.labels or () if not x.alerted]
    if not controls:
        return []
    wanted, asked = sum(controls), len(controls)
    level = result.run.config.eval.confidence
    top = metrics.upper_bound(wanted, asked, level)
    return [
        f"Control: the judge turned down {result.near_misses:,} pages that had passed the "
        f"similarity cut, on stories without any alert. The labeller read {asked} of them at "
        f"random and wanted {wanted}. With {level:.0%} confidence the share is below {top:.1%}, "
        f"which is up to {top * result.near_misses:,.0f} pages that no path sent.",
        "",
    ]


def _gate_section(result: Result, ablation: Result | None) -> list[str]:
    """How recall depends on the gate, which push and gated pull share."""
    if not result.curve:
        return []
    columns = [(result.run.config.rerank.scorer, result)]
    if ablation is not None:
        columns.append((ablation.run.config.rerank.scorer, ablation))
    rows = []
    for share in KEPT_SHARES:
        need = math.ceil(share * result.wanted)
        cells = [next((f"{n:,}" for kept, n in r.curve if kept >= need), "-") for _, r in columns]
        rows.append([f"{share:.0%} ({need} of {result.wanted})", *cells])
    return [
        "## What a looser gate would cost",
        "",
        f"Pages that would go to the judge for the {len(result.view.shared)} monitors, by the "
        "share of wanted news that the gate keeps. A dash means that the similarity cut "
        "before the gate already lost too many. This is read off the result "
        "itself: it shows the size of the problem and must not be used to choose a threshold.",
        "",
        *_table(["Wanted news kept", *(f"Gate: {name}" for name, _ in columns)], rows),
        "",
    ]


def caption(result: Result) -> str:
    run, view = result.run, result.view
    fakes = [name for name, kind in run.summary["components"].items() if kind == "fake"]
    stand_ins = f" Stand-ins: {', '.join(fakes)}." if fakes else ""
    fraction = view.sampling_fraction
    share = f", a {fraction:.1%} sample of the feed" if fraction < 1 else ""
    samples = "".join(
        f" {NAMES[path]} ran for {len(view.shared)} of them, so it has no cost here."
        for path in sorted(view.sampled)
    )
    return (
        f"Run `{run.name}` (config `{run.summary['config_hash'][:12]}`) on "
        f"`{run.summary['fixture']}`: {result.changes:,} page changes in {result.hours:.0f} hours "
        f"({result.changes / result.hours:,.0f} per hour{share}). {len(view.compared):,} "
        f"push-type monitors.{samples} Pull searches every "
        f"{run.config.pull.interval_minutes:g} minutes. "
        f"Gate: {run.config.rerank.scorer}, tau {run.config.rerank.tau:g}. Intervals are "
        f"{run.config.eval.confidence:.0%} bootstrap intervals over monitors.{stand_ins}"
    )


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    return [
        "| " + " | ".join(header) + " |",
        "|" + "---|" * len(header),
        *("| " + " | ".join(row) + " |" for row in rows),
    ]


def _ratio(ratio: metrics.Ratio | None) -> str:
    return "no labels" if ratio is None else compare.ratio(ratio)


def _price(price: float | None) -> str:
    if price is None:
        return "n/a"
    return f"${price:.2g}" if price > 0 else "none (push is cheaper even with free searches)"


# --- chart -----------------------------------------------------------------------------------

SURFACE, INK, MUTED, GRID = "#ffffff", "#191919", "#666666", "#e4e4e4"
COLORS: Mapping[str, str] = {"push": "#257de0", "pull_gated": "#f47230", "pull": "#00b894"}


def draw(result: Result, path: Path) -> None:
    """Cost against search price at two change rates, then recall and latency per path."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": ["Segoe UI", "Helvetica Neue", "Arial", "DejaVu Sans"],
            "font.size": 10,
            "text.color": INK,
            "axes.edgecolor": GRID,
            "axes.labelcolor": MUTED,
            "xtick.color": MUTED,
            "ytick.color": MUTED,
            "axes.facecolor": SURFACE,
            "figure.facecolor": SURFACE,
            "figure.constrained_layout.h_pad": 0.12,
            "figure.constrained_layout.w_pad": 0.12,
        }
    )
    figure, axes = plt.subplots(
        2, 2, figsize=(11, 8.6), height_ratios=[1.7, 1], layout="constrained"
    )
    figure.suptitle(
        f"Push against scheduled pull: {len(result.view.compared):,} monitors, "
        f"{result.hours:.0f} hours of news",
        **{"x": 0.012, "ha": "left", "fontsize": 14, "fontweight": "semibold", "color": INK},
    )
    # An image travels without its page, so it carries its own scope.
    figure.supxlabel(
        "\n".join(textwrap.wrap(caption(result).replace("`", ""), 165)),
        **{"x": 0.012, "ha": "left", "fontsize": 8.5, "color": MUTED},
    )
    for axis, factor, title in (
        (axes[0, 0], 1.0, f"Cost on the sampled news ({_rate(result, 1)})"),
        (axes[0, 1], result.scale, f"Cost at the full change rate ({_rate(result, result.scale)})"),
    ):
        _cost_panel(axis, result, factor, title)
    low = min(axis.get_ylim()[0] for axis in axes[0])
    high = max(axis.get_ylim()[1] for axis in axes[0])
    for axis in axes[0]:  # the two panels are read against each other
        axis.set_ylim(low, high)
    _recall_panel(axes[1, 0], result)
    _latency_panel(axes[1, 1], result)
    figure.savefig(path, dpi=160, facecolor=SURFACE)
    plt.close(figure)


def _rate(result: Result, factor: float) -> str:
    return f"{result.changes / result.hours * factor:,.0f} changes/hour"


def _clean(axis: Any, title: str, grid: str) -> None:
    axis.set_title(title, loc="left", fontsize=11, fontweight="semibold", color=INK, pad=10)
    axis.grid(True, axis=grid, color=GRID, linewidth=0.8)
    axis.set_axisbelow(True)
    axis.tick_params(length=0, which="both")
    for side in ("top", "right", "left"):
        axis.spines[side].set_visible(False)


def _cost_panel(axis: Any, result: Result, factor: float, title: str) -> None:
    from matplotlib.ticker import FuncFormatter, NullFormatter

    prices = result.run.config.prices
    low, high = min(prices.search_sweep), max(prices.search_sweep)
    sweep = [low * (high / low) ** (i / 60) for i in range(61)]
    for name in ("push", "pull_gated"):
        costs = [result.cost(name, price, factor) for price in sweep]
        axis.plot(sweep, costs, color=COLORS[name], linewidth=2, solid_capstyle="round")
        axis.plot(
            *(sweep[-1:], costs[-1:]),
            **{"marker": "o", "markersize": 8, "markeredgewidth": 2},
            **{"color": COLORS[name], "markeredgecolor": SURFACE},
        )
        axis.annotate(
            f"{NAMES[name]}  ${costs[-1]:,.3g}",
            (sweep[-1], costs[-1]),
            **{"xytext": (0, 9), "textcoords": "offset points", "ha": "right", "color": INK},
        )
    axis.axvline(prices.search, color=MUTED, linewidth=1.5, linestyle=(0, (4, 2.7)), zorder=1)
    axis.annotate(
        f"Assumed ${prices.search:g}",
        (prices.search, 0.03),
        xycoords=("data", "axes fraction"),
        **{"xytext": (5, 0), "textcoords": "offset points", "color": MUTED, "fontsize": 9},
    )
    axis.set_xscale("log")
    axis.set_yscale("log")
    for ruler in (axis.xaxis, axis.yaxis):
        ruler.set_major_formatter(FuncFormatter(lambda value, _: _dollars(value)))
        ruler.set_minor_formatter(NullFormatter())
    axis.margins(y=0.14)
    axis.set_xlabel("Price of one search (log scale)")
    axis.set_ylabel(f"Cost of {result.hours:.0f} hours (log scale)")
    _clean(axis, title, "y")


def _dollars(value: float) -> str:
    """Without an exponent, which `g` uses for small numbers."""
    return f"${value:,.0f}" if value >= 1 else "$" + f"{value:.6f}".rstrip("0")


def _rows(axis: Any, names: Sequence[str]) -> None:
    axis.set_yticks(range(len(names)), [NAMES[name] for name in names], color=INK)
    axis.set_ylim(len(names) - 0.5, -0.5)


def _recall_panel(axis: Any, result: Result) -> None:
    names = [n for n in NAMES if n in result.paths]
    _rows(axis, names)
    for row, name in enumerate(names):
        recall = result.paths[name].recall
        if recall is None or recall.value is None:
            continue
        if recall.low is not None and recall.high is not None:
            axis.plot([recall.low, recall.high], [row, row], color=COLORS[name], linewidth=2)
        axis.plot(
            *([recall.value], [row], "o"),
            **{"color": COLORS[name], "markersize": 10},
            **{"markeredgecolor": SURFACE, "markeredgewidth": 2},
        )
        axis.annotate(
            f"{recall.value:.0%}",
            (recall.value, row),
            **{"xytext": (0, 9), "textcoords": "offset points", "ha": "center", "color": INK},
        )
    axis.set_xlim(0, 1.02)
    axis.set_xticks([0, 0.25, 0.5, 0.75, 1], ["0%", "25%", "50%", "75%", "100%"])
    shared = len(result.view.shared)
    axis.set_xlabel(f"Share alerted, {shared} monitors, with 95% interval")
    _clean(axis, f"Recall of the {result.wanted} pieces of news that any path found", "x")


def _latency_panel(axis: Any, result: Result) -> None:
    names = [n for n in NAMES if n in result.paths]
    _rows(axis, names)
    for row, name in enumerate(names):
        latency = result.paths[name].latency
        if latency is None:
            continue
        axis.plot(latency, [row, row], color=COLORS[name], linewidth=2)
        axis.plot(
            *(latency[:1], [row], "o"),
            **{"color": COLORS[name], "markersize": 10},
            **{"markeredgecolor": SURFACE, "markeredgewidth": 2},
        )
        axis.annotate(
            f"{compare.duration(latency[0])}, p95 {compare.duration(latency[1])}",
            (latency[0], row),
            **{"xytext": (0, 9), "textcoords": "offset points", "ha": "center", "color": INK},
        )
    axis.set_xscale("log")
    axis.set_xlim(0.5, 3600 * 4)
    axis.set_xticks([1, 10, 60, 600, 3600], ["1 s", "10 s", "1 min", "10 min", "1 h"])
    axis.minorticks_off()
    axis.set_xlabel("Crawl to alert, p50 to p95, without queueing (log scale)")
    _clean(axis, "Pipeline latency", "x")
