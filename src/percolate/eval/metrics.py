"""Recall, precision and latency from alerts and labels."""

from collections import defaultdict
from collections.abc import Collection, Sequence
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
    )


def percentiles(values: Sequence[float]) -> tuple[float, float] | None:
    """p50 and p95, or None without data."""
    if not values:
        return None
    p50, p95 = np.percentile(values, [50, 95])
    return float(p50), float(p95)
