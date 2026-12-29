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
from percolate.config import ROOT, Prices
from percolate.eval import blind, compare, cost_model, metrics, stories
from percolate.push.calibrate import Calibration
from percolate.rundir import Run

NAMES = {"push": "Push", "pull_gated": "Gated pull", "pull": "Ungated pull"}
NO_CE = "without the cross-encoder"
KEPT_SHARES = (0.5, 0.75, 0.9, 0.95)
POOL = "pool"  # stands among the paths for the run that recall is counted against

# Each limit with the side it favours. The run's own numbers are not repeated here.
LIMITS = (
    "Recall is pooled: it counts news that at least one path alerted on. News that all paths "
    "missed is not in it, so the true recall of every path is lower. The control pages bound the "
    "news that the judge turned down, but only among the pages that it read.",
    "The labels come from a language model that saw neither the path nor the judge's answer. "
    "It is the model that the judge escalates to, with another prompt and more effort, so it may "
    "share the judge's mistakes. No person has checked the labels.",
    "**The price of a search decides the cost result, and it is an assumption.** Push's lookup is "
    "priced at measured compute. A search at measured compute over this small index would cost "
    "nearly nothing too, and both gated paths would then cost the same. The assumed price stands "
    "for a search over a web-scale index, bought as a service. Quote a cost ratio only together "
    "with its search price. Favours push.",
    "The costs hold at the recall shown. A gate that keeps more news makes both gated paths "
    "dearer by the same amount, so the ratio between them shrinks (table above). Favours push.",
    "Pages are cut to their first 60 words on every path.",
    "One search carries up to six query texts for the price of one. Favours pull.",
    "Embedding pull's document index is not charged in the chart. Favours pull. The table has a "
    "line with it. Updating either index is not timed.",
    "Judge and model results were replayed from a cache. Their cost and duration are those of the "
    "original calls, on every path.",
    "Costs for the whole feed assume that the rest of the news has the same mix, and that a "
    "search returns as many times more pages at the same price. With the limits of these runs, "
    "pull would read less, cost less, find less and alert later. `docs/results/intervals.md` "
    "measures that.",
    "Prices of search, embedding, lookup and cross-encoder are assumptions (D-007, D-026). Only "
    "the judge's token prices are list prices.",
    "Latency is service time without queueing, with the embedder and the cross-encoder on one "
    "consumer GPU. The delay between publication and crawl is not "
    "known for these pages and is not included.",
)


STORIES = {
    "fake": "Stories are grouped by a word-overlap stand-in, the same one on every path. It "
    "splits most events, so monitors get the same news more than once and all paths pay for about "
    "the same extra judge calls. Recall does not use these groups: the labeller grouped the wanted "
    "pages by event.",
    "real": "Every path groups pages into the same stories, by the similarity of their "
    "embeddings. An event that is split over two stories can be told twice. Recall does not use "
    "these groups: the labeller grouped the wanted pages by event.",
}
UNGATED = (
    "Ungated pull judges the most pages and so finds nearly the whole pool by construction. Its "
    "latency covers only its sample of the monitors, the others cover all."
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
class Cut:
    """A lower (or higher) threshold for the gate that push and gated pull share."""

    kept: int  # pieces of wanted news
    pages: int  # that would pass, on the monitors that all paths ran
    judging: tuple[float, float] | None  # change in judge cost on all monitors, low and high


@dataclass(frozen=True)
class Result:
    run: Run
    view: compare.View
    paths: dict[str, PathResult]
    versus: dict[str, metrics.Difference | None]  # recall of push minus the other path
    labels: list[blind.BlindLabel] | None
    near_misses: int  # pages above the similarity cut that the judge turned down
    curve: list[Cut]  # at ever lower thresholds
    wanted: int
    changes: int
    hours: float
    prices: Prices  # today's, not those saved with the run
    search_s: float  # mean measured time of one search
    repeats: tuple[int, int]  # push's wanted alerts, and those about news it had already sent
    judged_now: int  # pages of the shared monitors that passed the gate as it is
    pool: Run | None = None  # a push run with a looser gate, on the monitors recall is scored on

    @property
    def scale(self) -> float:
        """How many times more changes the whole feed has than this slice."""
        return 1 / self.view.sampling_fraction

    def cost(
        self,
        path: str,
        search_price: float | None = None,
        factor: float = 1,
        judging: float = 0,
    ) -> float:
        """`factor` is the change rate against this run, `judging` what another gate would add
        to the judge's cost in this run."""
        prices = self.prices
        if search_price is not None:
            prices = prices.model_copy(update={"search": search_price})
        ops = self.paths[path].ops
        assert ops is not None, f"{path} ran only a sample of the monitors"
        whole = cost_model.total_cost(cost_model.at_change_rate(ops, factor), prices)
        return whole + factor * judging

    def break_even(self, path: str, factor: float = 1) -> float | None:
        """The search price at which this pull path costs as much as push."""
        push, pull = (self.paths[p].ops for p in ("push", path))
        assert push is not None and pull is not None
        push, pull = (cost_model.at_change_rate(ops, factor) for ops in (push, pull))
        return cost_model.break_even_search_price(push, pull, self.prices)


def collect(run: Run, prices: Prices, pool: Run | None = None) -> Result:
    """With `pool`, recall is scored on that run's monitors and counts what it found as well."""
    view = compare.View(run)
    config = run.config
    if pool is not None:
        view.shared &= _pooled(run, pool)
    # Today's prices, but a pair costs what it costs with the cross-encoder of this run.
    prices = prices.model_copy(update={"ce_pair": config.prices.ce_pair})
    start, end = (datetime.fromisoformat(t) for t in run.summary["window"])
    if not {"push", "pull_gated"} <= set(view.paths) - view.sampled or start == end:
        raise ValueError("a report needs push and gated pull on all monitors, over some time")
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
            for a in [*run.alerts, *(pool.alerts if pool else ())]
            if a.monitor_id in view.shared
            for e in a.source_event_ids
        }
        if unknown := cited - {(x.monitor_id, x.event_id) for x in labels}:
            raise ValueError(f"{len(unknown)} alerted pages have no label: run blind-label again")
        truth = blind.as_labels(labels)
        scores = {
            path: metrics.score(view.alerts(path, view.shared), truth, view.shared, **sampling)
            for path in view.paths
        }
        if pool is not None:
            found = [a for a in pool.alerts if a.monitor_id in view.shared]
            scores[POOL] = metrics.score(found, truth, view.shared, **sampling)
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
    searches = [
        r.duration_s for r in run.records if r.type == "search_run" and r.path == "pull_gated"
    ]
    return Result(
        run=run,
        view=view,
        paths=paths,
        versus={
            path: metrics.recall_difference(scores["push"], scores[path], **sampling)
            for path in scores
            if path != "push"
        },
        labels=labels,
        near_misses=len(blind.near_misses([run, *([pool] if pool else [])], view.shared)),
        curve=gate_curve(run.records, labels or (), view.shared, view.compared, prices, pool),
        wanted=len({(x.monitor_id, x.news) for x in labels or () if x.alerted and x.wanted}),
        changes=max(s["events_ingested"] for s in run.summary["paths"].values()),
        hours=(end - start) / timedelta(hours=1),
        prices=prices,
        search_s=sum(searches) / len(searches) if searches else 0.0,
        repeats=_repeats(view.alerts("push", view.shared), labels or ()),
        judged_now=sum(
            r.type == "candidate_scored"
            and r.path == "pull_gated"
            and r.passed
            and r.monitor_id in view.shared
            for r in run.records
        ),
        pool=pool,
    )


def _pooled(run: Run, pool: Run) -> set[str]:
    """The monitors of the pool, after checking that it is a looser version of the run's push."""
    seen, there = (
        {r.event_id for r in x.records if r.type == "event_ingested" and r.path == "push"}
        for x in (run, pool)
    )
    if seen != there:
        raise ValueError("the pool was made on other pages")
    if blind.load(run.folder) is None:
        raise ValueError("a pool needs labels: give both runs to one blind-label call")
    mine, other = run.config, pool.config
    if other.rerank.tau > 0 and other.components.calibrator != "fake":
        raise ValueError("the pool must come from a run without a fitted threshold")
    if other.match.min_score > mine.match.min_score:
        raise ValueError("the pool has a stricter similarity cut than the run")
    if [r.judge_config_hash for r in run.records if r.type == "run_started"][:1] != [
        r.judge_config_hash for r in pool.records if r.type == "run_started"
    ]:
        raise ValueError("the pool needs a run of push alone, with the same judge")
    monitors = compare.View(pool).compared
    if not monitors & compare.View(run).compared:
        raise ValueError("the pool and the run have no monitor in common")
    return monitors


def _repeats(alerts: Sequence[Any], labels: Sequence[blind.BlindLabel]) -> tuple[int, int]:
    """Alerts about wanted news, and how many of them told news that an earlier one had told."""
    news = {(x.monitor_id, x.event_id): x.news for x in labels if x.alerted and x.wanted}
    told = [
        (a.monitor_id, news[a.monitor_id, a.source_event_ids[0]])
        for a in alerts
        if (a.monitor_id, a.source_event_ids[0]) in news
    ]
    return len(told), len(told) - len(set(told))


def gate_curve(
    records: Sequence[ledger.LedgerRecord],
    labels: Sequence[blind.BlindLabel],
    shared: Collection[str],
    compared: Collection[str],
    prices: Prices,
    pool: Run | None = None,
) -> list[Cut]:
    """For each piece of wanted news that the gate scored, in order of score: what a threshold at
    its score would keep and cost.

    Ungated pull, or the pool's run, judged nearly all pages of the shared monitors, so the cost
    of the pages that a lower threshold adds is known there. One estimate takes their mean cost
    for all monitors. The other corrects it by how much more or less a page that passes today
    costs on all monitors than on the shared ones.
    """
    news = {(x.monitor_id, x.event_id): x.news for x in labels if x.alerted and x.wanted}
    scored = {
        (str(r.monitor_id), str(r.event_id)): (r.score, r.passed)
        for r in records
        if r.type == "candidate_scored" and r.path == "pull_gated" and r.monitor_id in compared
    }
    best: dict[tuple[str, str], float] = {}
    for key, (score, _) in scored.items():
        if key[0] in shared and (event := news.get(key)):
            best[key[0], event] = max(score, best.get((key[0], event), score))
    today = _judge_costs(records, "pull_gated", prices)
    ungated = (
        _judge_costs(pool.records, "push", prices)
        if pool
        else _judge_costs(records, "pull", prices)
    )
    here, everywhere = (
        _mean([cost for (monitor, _), cost in today.items() if monitor in monitors])
        for monitors in (shared, compared)
    )
    ratio = everywhere / here if here and everywhere else 1.0

    def judging(threshold: float) -> tuple[float, float] | None:
        added = [k for k, (score, passed) in scored.items() if score >= threshold and not passed]
        saved = sum(
            today.get(key, 0.0)
            for key, (score, passed) in scored.items()
            if passed and score < threshold
        )
        if not added:
            return -saved, -saved
        each = _mean([ungated[key] for key in added if key in ungated])
        if each is None:
            return None
        low, high = sorted((len(added) * each, len(added) * each * ratio))
        return low - saved, high - saved

    return [
        Cut(
            kept=kept,
            pages=sum(
                score >= cut for (monitor, _), (score, _) in scored.items() if monitor in shared
            ),
            judging=judging(cut),
        )
        for kept, cut in enumerate(sorted(best.values(), reverse=True), start=1)
    ]


def _judge_costs(
    records: Sequence[ledger.LedgerRecord], path: str, prices: Prices
) -> dict[tuple[str, str], float]:
    """What the judge cost for each page that reached it. A near-copy of a judged page is free."""
    costs: dict[tuple[str, str], float] = {}
    for r in records:
        if r.path != path:
            continue
        if r.type == "judged" or (r.type == "judge_skipped" and r.reason == "near_copy"):
            key = (str(r.monitor_id), str(r.event_id))
            costs[key] = costs.get(key, 0.0) + cost_model.total_cost(r.ops, prices)
    return costs


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def markdown(result: Result, ablation: Result | None, chart: str) -> str:
    """The report: headline table, prices, chart, caption and limits."""
    run, view = result.run, result.view
    prices = result.prices
    columns: list[tuple[str, Result, str]] = [
        (NAMES[path], result, path) for path in ("push", "pull_gated", "pull") if path in view.paths
    ]
    if ablation is not None:
        if (ablation.run.summary["fixture"], ablation.labels) != (
            run.summary["fixture"],
            result.labels,
        ):
            raise ValueError("the runs were labelled apart: give both to one blind-label call")
        _threshold(ablation.run, ablation.view)  # refuses one fitted on the reference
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
        [f"Cost at {_per_1000(prices.search)}", *priced(lambda r, p: f"${r.cost(p):.3g}")],
        [
            f"Cost at {_per_1000(prices.search_compute)} (measured compute)",
            *priced(lambda r, p: f"${r.cost(p, prices.search_compute):.3g}"),
        ],
        [
            f"Cost at {_per_1000(prices.search)}, with pull's index charged",
            *priced(
                lambda r, p: (
                    f"${r.cost(p) + cost_model.index_upkeep(r.paths[p].ops or {}, prices):.3g}"
                )
            ),
        ],
        [
            f"Cost at {_per_1000(prices.search)}, whole feed (x{result.scale:.3g}), if a search "
            "then returns as many times more pages",
            *priced(lambda r, p: f"${r.cost(p, factor=r.scale):.3g}"),
        ],
    ]
    sweep = [
        [
            _dollars(1000 * price),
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
        f"Costs are for {result.hours:.0f} hours and {len(view.compared):,} monitors. Recall and "
        f"precision use the {len(view.shared)} monitors that "
        f"{'the pool covers' if result.pool else 'every path ran'}.",
        "",
    ]
    lines += _pool_section(result)
    lines += _target(result)
    lines += _typical(result)
    if result.versus:
        lines += ["Recall of push minus the other path, paired by monitor:", ""]
        lines += [
            f"- against {NAMES[path].lower() if path in NAMES else 'the loose gate'}: "
            f"{compare.difference(found)}"
            for path, found in result.versus.items()
        ]
        lines.append("")
    sent, again = result.repeats
    if sent:
        lines += [
            f"{again} of push's {sent} alerts about wanted news repeat news that it had already "
            "sent to the same monitor, by the labeller's grouping. Precision counts them as "
            f"right. {_later(run)}",
            "",
        ]
    lines += _control_section(result)
    lines += _gate_section(result, ablation)
    lines += [
        "## Cost by search price",
        "",
        "The lowest price is the measured compute of a search over an index of only this slice "
        f"(D-032), at the hardware price that push's lookup is charged. In this run a search took "
        f"{1000 * result.search_s:.1f} ms. The "
        "others are assumptions for a web-scale search bought as a service. Exa lists $2 per 1,000 "
        "monitor runs, which includes more than retrieval.",
        "",
        *_table(
            [
                "Price of 1,000 searches",
                "Push, sampled news",
                "Gated pull, sampled news",
                "Push, whole feed",
                "Gated pull, whole feed",
            ],
            sweep,
        ),
        "",
        "Break-even price of 1,000 searches: "
        f"{_price(result.break_even('pull_gated'))} on the sampled "
        f"news, {_price(result.break_even('pull_gated', result.scale))} at the full change rate. "
        "Push is cheaper above it. The columns and the price for the whole feed assume that a "
        "search returns as many times more pages at the same price.",
        "",
        "## What limits this result",
        "",
        f"- {_threshold(run, view)}",
        f"- {STORIES[run.config.components.story_clusterer]}",
        *(f"- {limit}" for limit in LIMITS),
        *([f"- {UNGATED}"] if "pull" in view.paths else []),
        "",
    ]
    return "\n".join(lines)


def _later(run: Run) -> str:
    """What the labeller said about them, if `percolate stories --ask` has read this run. Pages
    held back are not quoted: most have no label unless the run itself was labelled."""
    sent = [x for x in stories.load(run) or () if x.path == "push" and x.sent]
    if not sent:
        return "Some report a later development."
    return (
        f"Of {len(sent)} such alerts, {sum(x.adds is True for x in sent)} added something new for "
        "the user, by another blind label."
    )


def _threshold(run: Run, view: compare.View) -> str:
    """Where the threshold of this run comes from, as far as its calibration file tells."""
    used = {r.calibration for r in run.records if r.type == "run_started"}
    for path in sorted((ROOT / "configs/calibration").glob("*.json")):
        fitted = Calibration.model_validate_json(path.read_text(encoding="utf-8"))
        if used != {fitted.hash} or not fitted.monitors:
            continue
        if leaked := view.shared & set(fitted.monitors):
            raise ValueError(f"the threshold was fitted on {len(leaked)} monitors of the reference")
        facts = fitted.fitted_on
        text = (
            f"The threshold was fitted on {len(fitted.monitors)} monitors (`{facts['fixture']}`), "
            f"none of them among the {len(view.shared)} that recall is scored on. It keeps "
            f"{facts['news_kept']} of the {facts['news']} pieces of news that a loose gate, or "
            "none, found there. No person has checked those labels either."
        )
        if both := len(view.compared & set(fitted.monitors)):
            text += f" Cost, latency and alert counts cover {both} of the fitting monitors as well."
        return text
    return (
        "No file in `configs/calibration` names the monitors that the threshold of this run was "
        "fitted on, so this page cannot say which monitors they are. See `docs/results/README.md`."
    )


def _target(result: Result) -> list[str]:
    """Whether push reaches the design's recall target against ungated pull."""
    push, pull = (result.paths[p].recall if p in result.paths else None for p in ("push", "pull"))
    if push is None or pull is None or not pull.hits:
        return []
    share, target = push.hits / pull.hits, result.run.config.rerank.recall_target
    verdict = "The target is met." if share >= target else "**The target is missed.**"
    return [
        f"The design asks push for {target:.0%} of ungated pull's recall (context doc §16.4). It "
        f"reaches {share:.0%}. {verdict}",
        "",
    ]


def _pool_section(result: Result) -> list[str]:
    """What recall is counted against, and whether push reaches the target against it."""
    recall = result.paths["push"].recall
    if result.pool is None or recall is None or recall.value is None:
        return []
    config, target = result.pool.config, result.run.config.rerank.recall_target
    loose = f"a similarity of {config.match.min_score:g} or more"
    if config.rerank.tau > 0:
        loose += f" and a cross-encoder score of {config.rerank.tau:g} or more"
    alerts = sum(a.monitor_id in result.view.shared for a in result.pool.alerts)
    verdict = "The target is met." if recall.value >= target else "**The target is missed.**"
    return [
        f"The pool is the news found by these paths or by push with a loose gate (run "
        f"`{result.pool.name}`, {alerts} alerts). There the judge read every page with {loose}, "
        "except near-copies of a page it had read. News on other pages is not in the pool, and the "
        "loose gate uses the same models as the real one, so recall is an upper estimate. Push "
        f"should keep {target:.0%} of the pool and keeps {recall.value:.0%}. {verdict}",
        "",
    ]


def _typical(result: Result) -> list[str]:
    """Whether the monitors that recall rests on see as much news as the others."""
    view = result.view
    if view.shared == view.compared or not view.shared:
        return []
    size = len(view.shared)
    average = len(view.alerts("push", view.compared)) / len(view.compared) * size
    return [
        f"Push sent {result.paths['push'].alerts} alerts for these {size} monitors. The average "
        f"over all {len(view.compared):,} is {average:.0f} per {size} monitors, so read recall "
        "with this difference in mind. A few busy monitors get much of the news.",
        "",
    ]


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
        f"which is up to {top * result.near_misses:,.0f} pages that no path sent. This says "
        f"nothing about pages below the similarity cut{_unread(result)}.",
        "",
    ]


def _unread(result: Result) -> str:
    """Pages above the pool's similarity cut that its judge never saw."""
    if result.pool is None:
        return ""
    left = sum(
        r.type == "candidate_scored" and not r.passed and r.monitor_id in result.view.shared
        for r in result.pool.records
    )
    tau = result.pool.config.rerank.tau
    return f", or about the {left:,} pages that scored below {tau:g} and were not judged"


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
        cuts = [next((cut for cut in r.curve if cut.kept >= need), None) for _, r in columns]
        row = [f"{share:.0%} ({need} of {result.wanted})"]
        row += ["-" if cut is None else f"{cut.pages:,}" for cut in cuts]
        judging = cuts[0].judging if cuts[0] else None
        for factor in (1, result.scale):
            for path in ("push", "pull_gated"):
                ends = [f"${result.cost(path, None, factor, x):,.3g}" for x in judging or ()]
                row.append(" to ".join(dict.fromkeys(ends)) or "-")
        rows.append(row)
    return [
        "## What a looser gate would cost",
        "",
        f"Pages that would pass the gate for the {len(result.view.shared)} monitors, by the "
        f"share of wanted news that the gate keeps. Today {result.judged_now:,} pages pass. A "
        "dash means that the similarity cut before the gate already lost too many. The costs are "
        f"estimates for the first gate and all monitors, at {_per_1000(result.prices.search)}. "
        f"They price the added pages from what "
        f"{'the loose gate' if result.pool else 'ungated pull'} paid the judge for those of the "
        f"{len(result.view.shared)} monitors. One end takes that mean cost for all monitors. The "
        "other corrects it by how much more or less a page that passes today costs on all "
        "monitors than on these. The two ends are two methods, not an interval. This is read off "
        "the result itself: it shows the size of the problem and must not be used to choose a "
        "threshold.",
        "",
        *_table(
            [
                "Wanted news kept",
                *(f"Pages, gate: {name}" for name, _ in columns),
                "Push, sampled news",
                "Gated pull, sampled news",
                "Push, whole feed",
                "Gated pull, whole feed",
            ],
            rows,
        ),
        "",
    ]


def caption(result: Result) -> str:
    run, view = result.run, result.view
    fakes = [name for name, kind in run.summary["components"].items() if kind == "fake"]
    stand_ins = f" Stand-ins: {', '.join(fakes)}." if fakes else ""
    if result.labels is not None:
        stand_ins += " Wanted news was labelled by a model and not checked by a person."
    fraction = view.sampling_fraction
    share = f", a {fraction:.1%} sample of the feed" if fraction < 1 else ""
    samples = "".join(
        f" {NAMES[path]} ran for {len(view.shared)} of them, so it has no cost here."
        for path in sorted(view.sampled)
    )
    if result.pool is not None:
        samples += (
            f" Recall covers {len(view.shared)} of them and counts what push with a looser gate "
            f"found there (run `{result.pool.name}`, with the models of the gate)."
        )
    if fraction < 1:
        samples += (
            f" Costs for the whole feed assume that a search then returns {result.scale:.3g} "
            "times as many pages at the same price."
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
    return _dollars(1000 * price) if price > 0 else "none (push is cheaper even with free searches)"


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
        (
            axes[0, 1],
            result.scale,
            f"Estimate at the full change rate ({_rate(result, result.scale)})",
        ),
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

    prices = result.prices
    low, high = min(prices.search_sweep), max(prices.search_sweep)
    sweep = [low * (high / low) ** (i / 60) for i in range(61)]
    shown = [1000 * price for price in sweep]
    for name, side in (("push", "top"), ("pull_gated", "bottom")):
        costs = [result.cost(name, price, factor) for price in sweep]
        axis.plot(shown, costs, color=COLORS[name], linewidth=2, solid_capstyle="round")
        # A value is only shown on one of the two marked prices: it means nothing without one.
        cost = result.cost(name, prices.search, factor)
        axis.plot(
            *([1000 * prices.search], [cost]),
            **{"marker": "o", "markersize": 8, "markeredgewidth": 2, "zorder": 3},
            **{"color": COLORS[name], "markeredgecolor": SURFACE},
        )
        axis.annotate(
            f"{NAMES[name]}  ${cost:,.3g}",
            (1000 * prices.search, cost),
            **{"xytext": (-9, -5 if side == "top" else 5), "textcoords": "offset points"},
            **{"ha": "right", "va": side, "color": INK},
        )
    both = [
        f"{NAMES[name]}  ${result.cost(name, prices.search_compute, factor):,.3g}"
        for name in ("pull_gated", "push")
    ]
    axis.annotate(
        "\n".join(both),
        (1000 * prices.search_compute, result.cost("pull_gated", prices.search_compute, factor)),
        **{"xytext": (7, 7), "textcoords": "offset points", "va": "bottom", "color": INK},
    )
    for price, name in ((prices.search_compute, "Measured"), (prices.search, "Assumed")):
        axis.axvline(1000 * price, color=MUTED, linewidth=1.5, linestyle=(0, (4, 2.7)), zorder=1)
        axis.annotate(
            f"{name} {_dollars(1000 * price)}",
            (1000 * price, 0.03),
            xycoords=("data", "axes fraction"),
            **{"xytext": (5, 0), "textcoords": "offset points", "color": MUTED, "fontsize": 9},
        )
    axis.set_xscale("log")
    axis.set_yscale("log")
    for ruler in (axis.xaxis, axis.yaxis):
        ruler.set_major_formatter(FuncFormatter(lambda value, _: _dollars(value)))
        ruler.set_minor_formatter(NullFormatter())
    axis.margins(y=0.14)
    axis.set_xlabel("Price of 1,000 searches (log scale)")
    axis.set_ylabel(f"Cost of {result.hours:.0f} hours (log scale)")
    _clean(axis, title, "y")


def _dollars(value: float) -> str:
    """Without an exponent, which `g` uses for small numbers."""
    if value >= 1:
        return f"${value:,.2f}".removesuffix(".00")
    if value >= 0.1:
        return f"${value:.2f}"
    digits = 1 - math.floor(math.log10(value))  # two significant ones
    return "$" + f"{value:.{digits}f}".rstrip("0")


def _per_1000(price: float) -> str:
    return f"{_dollars(1000 * price)} per 1,000 searches"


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
        axis.annotate(  # left of the interval, where the line of the target cannot cross it
            f"{recall.value:.0%}",
            (recall.value if recall.low is None else recall.low, row),
            **{"xytext": (-9, 0), "textcoords": "offset points", "ha": "right", "va": "center"},
            color=INK,
        )
    if result.pool is not None:
        target = result.run.config.rerank.recall_target
        axis.axvline(target, color=MUTED, linewidth=1.5, linestyle=(0, (4, 2.7)), zorder=1)
        axis.annotate(
            f"Target {target:.0%}",
            (target, 0.03),
            xycoords=("data", "axes fraction"),
            **{"xytext": (-5, 0), "textcoords": "offset points", "ha": "right"},
            **{"color": MUTED, "fontsize": 9},
        )
    axis.set_xlim(0, 1.02)
    axis.set_xticks([0, 0.25, 0.5, 0.75, 1], ["0%", "25%", "50%", "75%", "100%"])
    shared = len(result.view.shared)
    axis.set_xlabel(f"Share alerted, {shared} monitors, with 95% interval")
    who = "any path or a looser gate" if result.pool else "any path"
    _clean(axis, f"Recall of the {result.wanted} pieces of news that {who} found", "x")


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
