"""Compares rankers for the gate on a run whose pages were all judged (`rerank.tau` 0).

The blind labels say which pages report wanted news. Each ranker scores every page above the
similarity cut again. A good one puts one page of every piece of wanted news above most others,
so its measure is how many pages must pass the gate to keep a given share of that news.
"""

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import numpy as np
import yaml

from percolate import gate
from percolate.config import Config, Rerank
from percolate.eval import blind
from percolate.rundir import Run
from percolate.types import ChangeEvent, Monitor, Reranker, Stopwatch

Key = tuple[str, str]  # monitor, event


class Page(NamedTuple):
    key: Key
    example: int | None  # the monitor's example nearest to the page
    news: str | None  # the piece of wanted news it reports
    similarity: float
    score: float  # of the ranker that the run used


@dataclass(frozen=True)
class Ranking:
    name: str
    scores: list[float]  # one per page, higher is better
    pairs: int
    seconds: float


def pages(run: Run) -> list[Page]:
    """Every page that reached the gate on the push path."""
    if run.config.rerank.tau > 0:
        raise ValueError("needs a run made with rerank.tau 0, or the judge did not read all pages")
    labels = blind.load(run.folder)
    if labels is None:
        raise ValueError(f"no blind labels in {run.folder}, run `percolate blind-label`")
    news = {(x.monitor_id, x.event_id): x.news for x in labels if x.alerted and x.wanted}
    return [
        Page(key, r.example, news.get(key), r.similarity, r.score)
        for r in run.records
        if r.type == "candidate_scored" and r.path == "push"
        for key in [(str(r.monitor_id), str(r.event_id))]
    ]


def read(path: Path, base: Config, only: Sequence[str] | None) -> dict[str, Config]:
    """The config of each listed ranker, in order."""
    listed = yaml.safe_load(path.read_text(encoding="utf-8"))
    names = list(only or listed["rankers"])
    if unknown := sorted(set(names) - set(listed["rankers"])):
        raise ValueError(f"not in {path}: {', '.join(unknown)}")
    rerank = {**base.rerank.model_dump(), "device": listed["device"]}
    return {
        name: base.model_copy(
            update={"rerank": Rerank.model_validate({**rerank, **listed["rankers"][name]})}
        )
        for name in names
    }


def rank(
    name: str,
    found: Sequence[Page],
    monitors: Mapping[str, Monitor],
    events: Mapping[str, ChangeEvent],
    reranker: Reranker,
    reads: str,
    stopwatch: Stopwatch,
) -> Ranking:
    """Score all pages in one batch. The time includes no loading if the model is loaded."""
    texts = [
        gate.pair_texts(monitors[page.key[0]], events[page.key[1]], page.example, reads)
        for page in found
    ]
    flat = [pair for each in texts for pair in each]
    with stopwatch.measure() as lap:
        read = iter(reranker.score(flat, lap))
    return Ranking(name, [max(next(read) for _ in each) for each in texts], len(flat), lap.seconds)


class _Monitor(NamedTuple):
    scores: np.ndarray  # of all its pages
    best: np.ndarray  # of each piece of its wanted news


def _by_monitor(found: Sequence[Page], scores: Sequence[float]) -> dict[str, _Monitor]:
    mine: dict[str, list[float]] = defaultdict(list)
    best: dict[str, dict[str, float]] = defaultdict(dict)
    for page, score in zip(found, scores, strict=True):
        monitor = page.key[0]
        mine[monitor].append(score)
        if page.news is not None:
            best[monitor][page.news] = max(score, best[monitor].get(page.news, -math.inf))
    return {m: _Monitor(np.array(mine[m]), np.array(list(best[m].values()))) for m in sorted(mine)}


def _needed(monitors: Sequence[_Monitor], share: float, equal: bool) -> int | None:
    best = np.concatenate([m.best for m in monitors])
    if not len(best):
        return None
    sizes = np.concatenate([np.full(len(m.best), len(m.best)) for m in monitors])
    weights = 1 / sizes if equal else np.ones(len(best))
    order = np.argsort(-best)
    kept = np.cumsum(weights[order])
    cut = best[order][np.searchsorted(kept, share * kept[-1] - 1e-9)]
    return int(sum((m.scores >= cut).sum() for m in monitors))


def needed(
    found: Sequence[Page], scores: Sequence[float], share: float, equal: bool = False
) -> int:
    """How many pages pass the strictest cut that keeps this share of the wanted news. With
    `equal`, the news of each monitor weighs 1 in total, so that a few busy monitors cannot
    decide the result."""
    count = _needed(list(_by_monitor(found, scores).values()), share, equal)
    if count is None:
        raise ValueError("no wanted news to rank")
    return count


def average_precision(found: Sequence[Page], scores: Sequence[float]) -> float:
    """Over single pages. A later page about news already told counts as wrong here."""
    from sklearn.metrics import average_precision_score  # takes seconds to import

    return float(average_precision_score([page.news is not None for page in found], scores))


def interval(
    found: Sequence[Page],
    scores: Sequence[float],
    base: Sequence[float],
    share: float,
    equal: bool,
    *,
    bootstrap_samples: int,
    confidence: float,
    seed: int,
) -> tuple[float, float]:
    """Pages needed, as a share of those that `base` needs, over resampled monitors."""
    mine, other = (list(_by_monitor(found, values).values()) for values in (scores, base))
    ratios = []
    rng = np.random.default_rng(seed)
    for pick in rng.integers(0, len(mine), (bootstrap_samples, len(mine))):
        first, second = (_needed([side[i] for i in pick], share, equal) for side in (mine, other))
        if first and second:
            ratios.append(first / second)
    tail = (1 - confidence) / 2
    low, high = np.quantile(ratios, [tail, 1 - tail])
    return float(low), float(high)


def report(run: Run, found: Sequence[Page], rankings: Sequence[Ranking]) -> str:
    """One line per ranker. The first one is what the others are compared with."""
    config = run.config
    target = config.rerank.recall_target
    shares = (0.8, 0.9, target, 1.0)
    news = len({(p.key[0], p.news) for p in found if p.news is not None})
    lines = [
        f"{len(found):,} pages above the similarity cut, {news} pieces of wanted news, "
        f"{len({p.key[0] for p in found})} monitors with a page (labels by a model, unchecked)",
        "pages that must pass to keep this share of the news, and pages against the first ranker:",
    ]
    options = {
        "bootstrap_samples": config.eval.bootstrap_samples,
        "confidence": config.eval.confidence,
        "seed": config.seed,
    }
    base = rankings[0].scores
    for equal, title in ((False, "every piece of news alike"), (True, "every monitor alike")):
        lines += [
            "",
            f"{title:<26}"
            + "".join(f"{share:>8.0%}" for share in shares)
            + f"{f'at {target:.0%}, against the first':>27}{'avg prec':>10}{'pairs/s':>9}",
        ]
        for ranking in rankings:
            counts = [needed(found, ranking.scores, share, equal) for share in shares]
            ratio = counts[2] / needed(found, base, target, equal)
            low, high = interval(found, ranking.scores, base, target, equal, **options)
            speed = f"{ranking.pairs / ranking.seconds:,.0f}" if ranking.seconds else "-"
            lines.append(
                f"{ranking.name:<26}"
                + "".join(f"{count:>8,}" for count in counts)
                + f"{f'x{ratio:.2f} [{low:.2f}, {high:.2f}]':>27}"
                + f"{average_precision(found, ranking.scores):>10.3f}{speed:>9}"
            )
    return "\n".join(lines)
