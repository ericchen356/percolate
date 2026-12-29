"""Recall, precision and latency from alerts and labels."""

import math
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from percolate.eval.labels import ResolvedLabel
from percolate.types import Alert

Unit = tuple[str, str, int]  # (monitor, story, update)


@dataclass(frozen=True)
class Ratio:
    hits: int
    total: int
    low: float | None = None
    high: float | None = None

    @property
    def value(self) -> float | None:
        return self.hits / self.total if self.total else None


@dataclass(frozen=True)
class Scores:
    recall: Ratio  # share of (monitor, story, update) units with at least one alert
    precision: Ratio  # share of alerts that cite a positive page
    duplicates: int  # further alerts for a unit that already had one
    missed: list[Unit]
    found: set[Unit]
    by_monitor: dict[str, tuple[int, int]]  # news found and news wanted, per scored monitor


@dataclass(frozen=True)
class Difference:
    value: float
    low: float
    high: float


@dataclass(frozen=True)
class Agreement:
    """Stories alerted per monitor, on two paths. It is not recall: a wrong alert of one path
    counts against the other."""

    both: int
    only_first: int
    only_second: int


def score(
    alerts: Sequence[Alert],
    labels: Sequence[ResolvedLabel],
    monitors: Collection[str],
    *,
    bootstrap_samples: int,
    confidence: float,
    seed: int,
) -> Scores:
    """Score one path on the given monitors. Intervals resample whole monitors."""
    units: dict[tuple[str, str], Unit] = {}
    for item in labels:
        label = item.label
        if label.label == "positive" and label.monitor_id in monitors:
            unit = (label.monitor_id, label.story or label.page, label.update)
            units[label.monitor_id, item.event_id] = unit
    wanted = set(units.values())

    found: set[Unit] = set()
    correct: dict[str, int] = defaultdict(int)
    sent: dict[str, int] = defaultdict(int)
    duplicates = 0
    for alert in sorted(alerts, key=lambda a: a.alert_time):
        if alert.monitor_id not in monitors:
            continue
        sent[alert.monitor_id] += 1
        cited = {units.get((alert.monitor_id, e)) for e in alert.source_event_ids} - {None}
        hit = {unit for unit in cited if unit is not None}
        correct[alert.monitor_id] += bool(hit)
        duplicates += bool(hit) and hit <= found
        found |= hit

    order = sorted(monitors)
    per_monitor = np.array(
        [
            [
                sum(u[0] == m for u in found),
                sum(u[0] == m for u in wanted),
                correct[m],
                sent[m],
            ]
            for m in order
        ]
    ).reshape(-1, 4)
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, max(len(order), 1), (bootstrap_samples, len(order)))
    totals = per_monitor[picks].sum(axis=1) if len(order) else np.zeros((1, 4))

    def ratio(hits: int, total: int, column: int) -> Ratio:
        valid = totals[totals[:, column + 1] > 0]
        if not total or not len(valid):
            return Ratio(hits, total)
        tail = (1 - confidence) / 2
        low, high = np.quantile(valid[:, column] / valid[:, column + 1], [tail, 1 - tail])
        return Ratio(hits, total, float(low), float(high))

    return Scores(
        recall=ratio(len(found), len(wanted), 0),
        precision=ratio(sum(correct.values()), sum(sent.values()), 2),
        duplicates=duplicates,
        missed=sorted(wanted - found),
        found=found,
        by_monitor={
            m: (int(row[0]), int(row[1])) for m, row in zip(order, per_monitor, strict=True)
        },
    )


def recall_difference(
    first: Scores, second: Scores, *, bootstrap_samples: int, confidence: float, seed: int
) -> Difference | None:
    """Recall of the first minus the second, on the same monitors. Each bootstrap sample takes
    the same monitors for both, so the interval is much narrower than two separate ones."""
    return paired_difference(
        first.by_monitor,
        second.by_monitor,
        bootstrap_samples=bootstrap_samples,
        confidence=confidence,
        seed=seed,
    )


def paired_difference(
    first: Mapping[str, tuple[int, int]],
    second: Mapping[str, tuple[int, int]],
    *,
    bootstrap_samples: int,
    confidence: float,
    seed: int,
) -> Difference | None:
    """The same from news found and news wanted per monitor."""
    order = sorted(first)
    if order != sorted(second):
        raise ValueError("the two paths were scored on different monitors")
    table = np.array([[*first[m], second[m][0]] for m in order])
    if not len(order) or not table[:, 1].sum():
        return None
    rng = np.random.default_rng(seed)
    totals = table[rng.integers(0, len(order), (bootstrap_samples, len(order)))].sum(axis=1)
    totals = totals[totals[:, 1] > 0]
    tail = (1 - confidence) / 2
    low, high = np.quantile((totals[:, 0] - totals[:, 2]) / totals[:, 1], [tail, 1 - tail])
    hits, wanted, others = table.sum(axis=0)
    return Difference(float((hits - others) / wanted), float(low), float(high))


def agreement(first: Sequence[Alert], second: Sequence[Alert]) -> Agreement:
    a, b = ({(alert.monitor_id, alert.story_id) for alert in side} for side in (first, second))
    return Agreement(len(a & b), len(a - b), len(b - a))


def percentiles(values: Sequence[float]) -> tuple[float, float] | None:
    """p50 and p95, or None without data."""
    if not values:
        return None
    p50, p95 = np.percentile(values, [50, 95])
    return float(p50), float(p95)


def upper_bound(hits: int, total: int, confidence: float) -> float:
    """The largest share that would still give so few hits with probability 1 - confidence
    (the exact one-sided binomial bound)."""

    def at_most(share: float) -> float:
        return sum(
            math.comb(total, k) * share**k * (1 - share) ** (total - k) for k in range(hits + 1)
        )

    low, high = hits / total, 1.0
    for _ in range(50):
        middle = (low + high) / 2
        low, high = (middle, high) if at_most(middle) > 1 - confidence else (low, middle)
    return high
