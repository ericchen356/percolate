"""What pull reads, finds and costs at other intervals, from a replay of each (E2).

The sweep prices any interval from the counts of one run, as if pull always read the same pages.
Here pull was replayed, so the pages it did not read are missing from its cost and from its news.
A replay can stand for the whole feed: on a slice that holds a tenth of the news, a tenth of the
results per search leaves pull the same share to read.

The headline is gated pull. A replay of pull without the gate is measured too, as a row of its own
(D-013): it sends the best results of each search straight to the judge.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from percolate.config import Config
from percolate.eval import compare, cost_model, metrics, stories, sweep
from percolate.rundir import Run
from percolate.types import PathName

PULL: tuple[PathName, ...] = ("pull_gated", "pull")  # the first one that a run has is measured
SAME = ("rerank", "match", "stories", "judge", "embed", "diff", "state")  # parts of the config


@dataclass(frozen=True)
class Row:
    """One replay of pull against push of the base run, on the same monitors and news."""

    name: str
    gated: bool  # False: pull without the gate
    minutes: float
    limits: tuple[int, int, int]  # results of the first run and of a later one, and the cap
    factor: float  # the change rate that the run stands for, against that of the slice
    scored: float  # share of the pages push scored that pull scored too, or judged without a gate
    passed: float  # the same for pages that passed the gate
    alerted: float  # and for pages that push alerted on
    found: int
    found_last: int  # of these, only in the last run of a monitor, which has no cap (D-025)
    push_found: int
    wanted: int
    difference: metrics.Difference | None  # recall of pull minus push, paired by monitor
    alerts: int
    unlabelled: int  # alerts on pages without a blind label. Their news is not counted
    delay_s: tuple[float, float] | None
    push_usd: float
    pull_usd: float
    pull_compute_usd: float  # with a search at its measured compute
    pull_listed_usd: float  # and at the lowest list price found
    even_at: float | None  # price of a search at which both cost the same (D-032)


def measure(base: Run, run: Run, labels: Run, config: Config, *, whole_feed: bool = False) -> Row:
    """`labels` is the run whose blind labels name the news. `config` gives today's prices.
    `whole_feed` prices the work at the full change rate, for a run with limits divided to fit."""
    if "push" not in base.summary["paths"]:
        raise ValueError(f"{base.name} has no path push to compare with")
    path: PathName | None = next((p for p in PULL if p in run.summary["paths"]), None)
    if path is None:
        raise ValueError(f"{run.name} has no path {' or '.join(PULL)}")
    if run.summary["fixture"] != base.summary["fixture"]:
        raise ValueError(f"{run.name} ran on another fixture than {base.name}")
    changed = [name for name in SAME if _part(run, name) != _part(base, name)]
    changed += [name for name, value in _built(run, path).items() if value != _built(base)[name]]
    if changed:
        raise ValueError(f"{run.name} differs from {base.name} in {', '.join(changed)}")

    view, against = compare.View(run), compare.View(base)
    covered, news = stories.read_labels(labels)
    monitors = view.compared
    if monitors != against.compared:
        raise ValueError(f"{run.name} ran other monitors than {base.name}")
    if path in view.sampled:
        raise ValueError(f"{run.name} ran {path} on a sample of the monitors, which has no cost")
    if missing := monitors - covered:
        raise ValueError(f"the labels do not cover {len(missing)} of the {len(monitors)} monitors")
    wanted = {(m, event) for (m, _), event in news.items() if event is not None and m in monitors}
    push = stories.outcome(base, "push", monitors, news, config.prices)
    pull = stories.outcome(run, path, monitors, news, config.prices)
    factor = 1 / view.sampling_fraction if whole_feed else 1.0

    push_ops, pull_ops = (
        cost_model.at_change_rate(source.ops(name), factor)
        for source, name in ((against, "push"), (view, path))
    )
    # The lookup and the measured search are priced like in the sweep.
    prices, limits = sweep.with_timed_lookup(against, config.prices), run.config.pull
    compute = sweep.search_compute(view, prices, limits.interval_minutes, factor)

    def at_price(search: float) -> float:
        return cost_model.total_cost(pull_ops, prices.model_copy(update={"search": search}))

    ours, theirs = _pages(base, "push"), _pages(run, path)
    return Row(
        name=run.name,
        gated=path == PULL[0],
        minutes=limits.interval_minutes,
        limits=(
            limits.first_run_candidates,
            limits.later_run_candidates,
            limits.max_judged_per_run,
        ),
        factor=factor,
        scored=_share(theirs.scored, ours.scored),
        passed=_share(theirs.passed, ours.passed),
        alerted=_share(theirs.passed, ours.alerted),
        found=len(pull.found),
        found_last=len(pull.found - _before_the_end(run, path, news)),
        push_found=len(push.found),
        wanted=len(wanted),
        difference=metrics.paired_difference(
            *(_by_monitor(x.found, wanted, monitors) for x in (pull, push)),
            bootstrap_samples=config.eval.bootstrap_samples,
            confidence=config.eval.confidence,
            seed=config.seed,
        ),
        alerts=pull.alerts,
        unlabelled=pull.unlabelled,
        delay_s=metrics.percentiles(view.latencies(path, monitors)),
        push_usd=cost_model.total_cost(push_ops, prices),
        pull_usd=at_price(prices.search),
        pull_compute_usd=at_price(compute),
        pull_listed_usd=at_price(prices.search_listed),
        even_at=cost_model.break_even_search_price(push_ops, pull_ops, prices),
    )


def _before_the_end(
    run: Run, path: PathName, news: Mapping[stories.News, str | None]
) -> set[stories.News]:
    """News that pull told before the last run of the monitor. That run comes at or after the end
    of the window, and has no cap."""
    end = datetime.fromisoformat(run.summary["window"][1])
    return {
        (str(r.monitor_id), event)
        for r in run.records
        if r.type == "alert_sent" and r.path == path and r.at < end
        if (event := news.get((str(r.monitor_id), str(r.event_id)))) is not None
    }


@dataclass(frozen=True)
class _Read:
    scored: set[tuple[str, str]]
    passed: set[tuple[str, str]]
    alerted: set[tuple[str, str]]


def _pages(run: Run, path: str) -> _Read:
    read = _Read(set(), set(), set())
    for r in run.records:
        if r.path != path:
            continue
        key = (str(r.monitor_id), str(r.event_id))
        if r.type == "candidate_scored":
            read.scored.add(key)
            if r.passed:
                read.passed.add(key)
        elif r.type == "alert_sent":
            read.alerted.add(key)
        # Without a gate nothing is scored: what the cap lets through goes straight to the judge.
        if path == "pull" and (
            r.type == "judged" or (r.type == "judge_skipped" and r.reason == "near_copy")
        ):
            read.scored.add(key)
            read.passed.add(key)
    return read


def _share(of: set[tuple[str, str]], among: set[tuple[str, str]]) -> float:
    return len(of & among) / len(among) if among else 1.0


def _part(run: Run, name: str) -> dict:
    """What can change a verdict. Speed, spending and push's own stop cannot."""
    free = {"device", "batch_size", "concurrency", "max_retries", "max_spend_usd", "top_k"}
    return getattr(run.config, name).model_dump(exclude=free)


def _built(run: Run, path: str = "push") -> dict:
    """Which stages did the work, and what they were fitted to."""
    started = next(r for r in run.records if r.type == "run_started" and r.path == path)
    return {
        "components": run.summary["components"],
        "calibration": started.calibration,
        "judge_config_hash": started.judge_config_hash,
    }


def _by_monitor(found: set, wanted: set, monitors: set[str]) -> dict[str, tuple[int, int]]:
    hits, all_news = (Counter(m for m, _ in news) for news in (found, wanted))
    return {m: (hits[m], all_news[m]) for m in monitors}


EXPLAINED = """
rate: what the run stands for. A run named with --whole-feed has to have the limits of a search
  divided like the news, and its work is priced at the full change rate. Dividing thins the news
  too: an event with one page here may have several in the feed, so pull may lose less news than
  shown. Its delay is uncertain: pages wait more often for a small cap, but the last run ends
  every wait.
scored, passed, alerted: of the pages that push scored, passed on and alerted on, the share that
  pull read and scored or passed on as well. Without a gate pull scores nothing, so there both are
  the pages it sent to the judge.
news: pieces of news found, of those wanted. against push: the difference in recall, with its
  interval over monitors.
last run: news told only in the last run of a monitor, which has no cap of judged pages. A service
  that never stops has no such run, so there pages over the cap would still wait. News of the last
  interval counts here too.
no label: alerts on pages that nobody labelled. Their news counts as not found.
even at: the price of 1,000 searches at which both paths cost the same. Pull is dearer above it.
A path that finds less news is not the same service, so do not quote its cost without the news."""


def report(
    base: Run, runs: Sequence[Run], whole_feed: Sequence[Run], labels: Run, config: Config
) -> str:
    """One line per run. The base has a line too if it ran gated pull."""
    listed = [*([base] if PULL[0] in base.summary["paths"] else []), *runs]
    rows = [measure(base, run, labels, config) for run in listed]
    rows += [measure(base, run, labels, config, whole_feed=True) for run in whole_feed]
    if not rows:
        raise ValueError(f"no run with the path {' or '.join(PULL)}")
    # Every run has the components of the base, or `measure` refuses it.
    fakes = [name for name, kind in base.summary["components"].items() if kind == "fake"]
    lines = []
    if fakes:
        lines += [f"*** FAKE COMPONENTS ({', '.join(fakes)}): these numbers are not results ***"]
    view = compare.View(base)
    listed = f"pull at ${1000 * config.prices.search_listed:g}"
    lines += [
        f"pull against push of {base.name} | {base.summary['fixture']} | "
        f"{len(view.compared)} push-type monitors",
        f"cost of the whole window at ${1000 * config.prices.search:g} per 1,000 searches "
        "(assumed), and of pull at the measured compute of a search and at a list price",
        "",
        compare.table(
            [
                *("run", "gate", "interval", "results, cap", "rate", "scored", "passed", "alerted"),
                *("news", "last run", "against push", "alerts", "no label", "delay p50 / p95"),
                *("push", "pull", "pull, compute", listed, "even at"),
            ],
            [_cells(row) for row in rows],
        ),
        EXPLAINED,
    ]
    return "\n".join(lines)


def _cells(row: Row) -> list[str]:
    first, later, cap = row.limits
    return [
        row.name,
        "yes" if row.gated else "no",
        f"{row.minutes / 60:g} h" if row.minutes >= 60 else f"{row.minutes:g} min",
        f"{first} then {later}, {cap}",
        "sampled" if row.factor == 1 else f"whole feed (x{row.factor:.3g})",
        *(f"{share:.1%}" for share in (row.scored, row.passed, row.alerted)),
        f"{row.found} of {row.wanted}",
        str(row.found_last),
        compare.difference(row.difference),
        str(row.alerts),
        str(row.unlabelled),
        compare.durations(row.delay_s),
        *(f"${usd:.3g}" for usd in _costs(row)),
        "n/a"
        if row.even_at is None
        else f"${1000 * row.even_at:.2g}"
        if row.even_at > 1e-6
        else "under $0.001",
    ]


def _costs(row: Row) -> tuple[float, ...]:
    return row.push_usd, row.pull_usd, row.pull_compute_usd, row.pull_listed_usd
