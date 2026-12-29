"""What gated pull reads, finds and costs at other intervals, from a replay of each (E2).

The sweep prices any interval from the counts of one run, as if pull always read the same pages.
Here pull was replayed, so the pages it did not read are missing from its cost and from its news.
A replay with smaller limits than the base stands for the whole feed: on a slice that holds a
tenth of the news, a tenth of the results per search leaves pull the same share to read.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from percolate.config import Config
from percolate.eval import compare, cost_model, metrics, stories
from percolate.rundir import Run

PULL = "pull_gated"
SAME = ("rerank", "match", "stories", "judge", "embed", "diff")  # parts of the config


@dataclass(frozen=True)
class Row:
    """One replay of gated pull against push of the base run, on the same monitors and news."""

    name: str
    minutes: float
    limits: tuple[int, int, int]  # results of the first run and of a later one, and the cap
    factor: float  # the change rate that the run stands for, against that of the slice
    scored: float  # share of the pages push scored that pull scored too
    passed: float  # the same for pages that passed the gate
    alerted: float  # and for pages that push alerted on
    found: int
    push_found: int
    wanted: int
    difference: metrics.Difference | None  # recall of pull minus push, paired by monitor
    alerts: int
    unlabelled: int  # alerts on pages without a blind label. Their news is not counted
    delay_s: tuple[float, float] | None
    push_usd: float
    pull_usd: float
    pull_compute_usd: float  # with a search at its measured compute


def measure(base: Run, run: Run, labels: Run, config: Config) -> Row:
    """`labels` is the run whose blind labels name the news. `config` gives today's prices."""
    if "push" not in base.summary["paths"]:
        raise ValueError(f"{base.name} has no path push to compare with")
    if PULL not in run.summary["paths"]:
        raise ValueError(f"{run.name} has no path {PULL}")
    if run.summary["fixture"] != base.summary["fixture"]:
        raise ValueError(f"{run.name} ran on another fixture than {base.name}")
    if changed := [name for name in SAME if _part(run, name) != _part(base, name)]:
        raise ValueError(f"{run.name} differs from {base.name} in {', '.join(changed)}")

    view, against = compare.View(run), compare.View(base)
    covered, news = stories.read_labels(labels)
    monitors = covered & view.compared & against.compared
    wanted = {(m, event) for (m, _), event in news.items() if event is not None and m in monitors}
    push = stories.outcome(base, "push", monitors, news, config.prices)
    pull = stories.outcome(run, PULL, monitors, news, config.prices)
    limited = run.config.pull.later_run_candidates < base.config.pull.later_run_candidates
    factor = 1 / view.sampling_fraction if limited else 1.0

    def usd(source: compare.View, path: str, search: float) -> float:
        prices = config.prices.model_copy(update={"search": search})
        return cost_model.total_cost(cost_model.at_change_rate(source.ops(path), factor), prices)

    prices, limits = config.prices, run.config.pull
    ours, theirs = _pages(base, "push"), _pages(run, PULL)
    return Row(
        name=run.name,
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
        delay_s=metrics.percentiles(view.latencies(PULL, monitors)),
        push_usd=usd(against, "push", prices.search),
        pull_usd=usd(view, PULL, prices.search),
        pull_compute_usd=usd(view, PULL, prices.search_compute),
    )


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
    return read


def _share(of: set[tuple[str, str]], among: set[tuple[str, str]]) -> float:
    return len(of & among) / len(among) if among else 1.0


def _part(run: Run, name: str) -> dict:
    """What can change a verdict. Speed, spending and push's own stop cannot."""
    free = {"device", "batch_size", "concurrency", "max_retries", "max_spend_usd", "top_k"}
    return getattr(run.config, name).model_dump(exclude=free)


def _by_monitor(found: set, wanted: set, monitors: set[str]) -> dict[str, tuple[int, int]]:
    hits, all_news = (Counter(m for m, _ in news) for news in (found, wanted))
    return {m: (hits[m], all_news[m]) for m in monitors}


EXPLAINED = """
rate: what the run stands for. "whole feed" ran with the limits of a search divided like the news,
  and its work is priced at the full change rate. Dividing thins the news too: an event with one
  page here may have several in the feed, and pull then has more chances to see it. So the news
  lost is likely less than shown, for pull and for push.
scored, passed, alerted: of the pages that push scored, passed on and alerted on, the share that
  pull read and scored or passed on as well.
news: pieces of news found, of those wanted. against push: the difference in recall, with its
  interval over monitors.
no label: alerts on pages that nobody labelled. Their news counts as not found.
A path that finds less news is not the same service, so do not quote its cost without the news."""


def report(base: Run, runs: Sequence[Run], labels: Run, config: Config) -> str:
    rows = [measure(base, run, labels, config) for run in (base, *runs) if _has_pull(run, base)]
    if not rows:
        measure(base, base, labels, config)  # says what is missing
    fakes = [name for name, kind in base.summary["components"].items() if kind == "fake"]
    lines = []
    if fakes:
        lines += [f"*** FAKE COMPONENTS ({', '.join(fakes)}): these numbers are not results ***"]
    view = compare.View(base)
    lines += [
        f"gated pull against push of {base.name} | {base.summary['fixture']} | "
        f"{len(view.compared)} push-type monitors",
        f"cost of the whole window at ${1000 * config.prices.search:g} per 1,000 searches "
        "(assumed), and of pull at the measured compute of a search",
        "",
        compare.table(
            [
                *("run", "interval", "results, cap", "rate", "scored", "passed", "alerted"),
                *("news", "against push", "alerts", "no label", "delay p50 / p95"),
                *("push", "pull", "pull, compute"),
            ],
            [_cells(row) for row in rows],
        ),
        EXPLAINED,
    ]
    return "\n".join(lines)


def _has_pull(run: Run, base: Run) -> bool:
    """The base may be a run of push alone. Any other run without gated pull is a mistake."""
    return run is not base or PULL in run.summary["paths"]


def _cells(row: Row) -> list[str]:
    first, later, cap = row.limits
    return [
        row.name,
        f"{row.minutes / 60:g} h" if row.minutes >= 60 else f"{row.minutes:g} min",
        f"{first} then {later}, {cap}",
        "sampled" if row.factor == 1 else f"whole feed (x{row.factor:.3g})",
        *(f"{share:.1%}" for share in (row.scored, row.passed, row.alerted)),
        f"{row.found} of {row.wanted}",
        compare.difference(row.difference),
        str(row.alerts),
        str(row.unlabelled),
        compare.durations(row.delay_s),
        *(f"${usd:.3g}" for usd in (row.push_usd, row.pull_usd, row.pull_compute_usd)),
    ]
