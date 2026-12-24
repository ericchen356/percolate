"""Fits the calibrator and chooses tau on dev monitors (D-009, D-027).

It reads a run made with tau 0, so every pair above `match.min_score` was judged. The cut is
chosen on the raw score, counting news after the judge. tau is the fitted probability just
below that cut.
"""

import math
from collections.abc import Collection, Sequence
from typing import NamedTuple

import numpy as np

from percolate.eval import metrics
from percolate.eval.compare import View
from percolate.eval.labels import load_labels
from percolate.eval.split import load_split
from percolate.push.calibrate import Calibration, identity
from percolate.rundir import Run

DIGITS = 4  # of tau, which a person copies into configs/default.yaml


class Row(NamedTuple):
    monitor_id: str
    score: float
    positive: bool
    unit: metrics.Unit | None  # the news it reports, if push alerted on that news in this run


class Cut(NamedTuple):
    score: float
    kept: int  # pieces of news
    judged: int  # pairs


class Data(NamedTuple):
    rows: list[Row]
    dev: set[str]
    news: int  # labelled pieces of news of these monitors
    pull_found: int  # of those, alerted by ungated pull


def collect(run: Run) -> Data:
    """The dev pairs that reached the gate on the push path."""
    config = run.config
    if config.rerank.tau > 0:
        raise ValueError("calibrate needs a run made with rerank.tau 0, or it misses pairs")
    view = View(run)
    if not {"push", "pull"} <= set(view.paths) or view.sampled:
        raise ValueError("calibrate needs a run of push and of ungated pull on all monitors")
    split = load_split(view.fixture, view.types, config.eval.dev_fraction, config.seed)
    dev = {m for m in view.compared if split[m] == "dev"}
    labels = [x for x in load_labels(view.fixture) or [] if x.label.monitor_id in dev]
    if not labels:
        raise ValueError(f"no labels for dev monitors in {view.fixture}")

    def score(path: str) -> metrics.Scores:
        options = {"bootstrap_samples": 1, "confidence": 0.5, "seed": 0}
        return metrics.score(view.alerts(path, dev), labels, dev, **options)

    push, pull = score("push"), score("pull")
    units = {
        (x.label.monitor_id, x.event_id): (
            x.label.monitor_id,
            x.label.story or x.label.page,
            x.label.update,
        )
        for x in labels
        if x.label.label == "positive"
    }
    similarity = config.rerank.scorer == "similarity"
    rows = []
    for r in run.records:
        if r.type == "candidate_scored" and r.path == "push" and r.monitor_id in dev:
            unit = units.get((str(r.monitor_id), str(r.event_id)))
            value = r.similarity if similarity else r.score
            rows.append(
                Row(
                    str(r.monitor_id), value, unit is not None, unit if unit in push.found else None
                )
            )
    return Data(rows, dev, push.recall.total, pull.recall.hits)


def cuts(rows: Sequence[Row]) -> list[Cut]:
    """What each possible cut keeps, from the strictest to the loosest."""
    best: dict[metrics.Unit, float] = {}
    for row in rows:
        if row.unit is not None:
            best[row.unit] = max(best.get(row.unit, -math.inf), row.score)
    levels = sorted(set(best.values()), reverse=True)
    return [
        Cut(x, sum(b >= x for b in best.values()), sum(row.score >= x for row in rows))
        for x in levels
    ]


def choose(rows: Sequence[Row], wanted: int) -> Cut:
    """The strictest cut that keeps at least `wanted` pieces of news."""
    for cut in cuts(rows):
        if cut.kept >= wanted:
            return cut
    raise ValueError(f"push cannot reach {wanted} pieces of news, even with no cut at all")


def fit(data: Data, run: Run, recall_target: float) -> Calibration:
    if others := sorted({row.monitor_id for row in data.rows} - data.dev):
        raise ValueError(f"held-out monitors must not be used for fitting: {', '.join(others)}")
    from sklearn.isotonic import IsotonicRegression  # takes seconds to import

    scores = [row.score for row in data.rows]
    model = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1)
    model.fit(scores, [float(row.positive) for row in data.rows])
    wanted = math.ceil(recall_target * data.pull_found)
    cut = choose(data.rows, wanted)
    xs, ys = model.X_thresholds_, model.y_thresholds_
    at_cut = float(np.interp(cut.score, xs, ys))
    below = float(ys[ys < at_cut].max(initial=0.0))
    # Between two steps of the curve, so that rounding cannot cut off a whole step.
    tau = round((at_cut + below) / 2, DIGITS)
    if not below < tau <= at_cut:
        raise ValueError(f"the curve has no step below the cut at {cut.score:.3f}")
    passed = [row for row in data.rows if np.interp(row.score, xs, ys) >= tau]
    kept = {row.unit for row in passed} - {None}
    return Calibration(
        **identity(run.config),  # type: ignore[arg-type]
        scores=tuple(map(float, xs)),
        probabilities=tuple(map(float, ys)),
        cut=cut.score,
        tau=tau,
        fitted_on={
            "run": run.name,
            "fixture": run.summary["fixture"],
            "dev_monitors": len(data.dev),
            "pairs": len(data.rows),
            "positive_pairs": sum(row.positive for row in data.rows),
            "news": data.news,
            "news_found_by_pull": data.pull_found,
            "news_kept": len(kept),
            "pairs_judged": len(passed),
        },
    )


def left_out(data: Data, recall_target: float) -> tuple[int, int]:
    """News kept and pairs judged if each monitor gets the cut chosen on all others. This is
    what the choice of the cut is worth on monitors it has not seen."""
    kept = judged = 0
    share = recall_target * data.pull_found / max(len(_units(data.rows, data.dev)), 1)
    for monitor in data.dev:
        rest = [row for row in data.rows if row.monitor_id != monitor]
        mine = [row for row in data.rows if row.monitor_id == monitor]
        news = len(_units(rest, data.dev))
        # Without any news in the others there is nothing to choose a cut by.
        cut = choose(rest, min(math.ceil(share * news), news)).score if news else -math.inf
        passed = [row for row in mine if row.score >= cut]
        kept += len(_units(passed, data.dev))
        judged += len(passed)
    return kept, judged


def _units(rows: Sequence[Row], monitors: Collection[str]) -> set[metrics.Unit]:
    return {row.unit for row in rows if row.unit is not None and row.monitor_id in monitors}


def report(data: Data, fitted: Calibration, recall_target: float) -> str:
    facts = fitted.fitted_on
    kept, judged = left_out(data, recall_target)
    lines = [
        f"scorer {fitted.scorer} ({fitted.model}), min_score {fitted.min_score:g}",
        f"{facts['dev_monitors']} dev monitors: {facts['pairs']} pairs above min_score, "
        f"{facts['positive_pairs']} of them positive; {data.news} pieces of news, "
        f"{data.pull_found} found by ungated pull",
        "",
        "  score cut   news kept   pairs judged",
    ]
    for cut in cuts(data.rows)[-8:]:
        mark = "  <- chosen" if cut.score == fitted.cut else ""
        lines.append(f"  {cut.score:>9.3f}   {cut.kept:>9}   {cut.judged:>12}{mark}")
    return "\n".join(
        [
            *lines,
            "",
            f"tau {fitted.tau}: keeps {facts['news_kept']} pieces of news and judges "
            f"{facts['pairs_judged']} pairs",
            f"with each monitor left out in turn: {kept} pieces of news, {judged} pairs",
        ]
    )
