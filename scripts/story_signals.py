"""How well a signal tells that two pages are about the same event (docs/plans/stories.md).

Works on the pairs of wanted pages of one monitor in a blind-labelled run, and refuses the
monitors that results are scored on. Prints the pairs that each given run put into one story, then
the signals, then what ways of joining a story would do. Needs the stored embeddings and about
8,000 cross-encoder pairs (5 minutes on a GPU, stored afterwards), and no API calls.

    python scripts/story_signals.py runs/news48_fit_wide runs/st_fake runs/st_92
"""

import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.model_selection import GroupKFold, cross_val_predict

from percolate import rundir, runner
from percolate.config import ROOT
from percolate.eval import blind
from percolate.stream.ingest import IngestedEvent
from percolate.stream.replay import load_pages

THRESHOLDS = (0.86, 0.88, 0.90, 0.92, 0.94)
FAKE = ("reranker", "calibrator", "doc_index", "judge", "story_clusterer")


def ingested(run: rundir.Run) -> list[IngestedEvent]:
    kinds = run.config.components.model_copy(update=dict.fromkeys(FAKE, "fake"))
    config = run.config.model_copy(update={"components": kinds})
    parts = runner.build_components(config, runner.build_stopwatch(config))
    return runner.ingest_all(
        load_pages(ROOT / run.summary["fixture"] / "pages.jsonl"), config, parts
    )


def text(item: IngestedEvent) -> str:
    return f"{item.event.title}\n{item.event.new_text}"


def shared(pattern: str, a: str, b: str) -> float:
    first, second = set(re.findall(pattern, a)), set(re.findall(pattern, b))
    return len(first & second) / max(1, len(first | second))


def joined(name: str, story: dict[str, str], pairs: list, same: np.ndarray) -> None:
    together = np.array([story[a] == story[b] for _, a, b in pairs])
    hits = int((together & same).sum())
    print(
        f"{name:<16} joins {hits:>3} of {same.sum()} pairs about one event, "
        f"{hits} of {together.sum()} pairs it joins are right"
    )


def nearest(vectors: np.ndarray, threshold: float) -> list[int]:
    stories: list[int] = []
    for row, vector in enumerate(vectors):
        scores = vectors[:row] @ vector
        best = int(scores.argmax()) if row else 0
        stories.append(stories[best] if row and scores[best] >= threshold else row)
    return stories


def centre(vectors: np.ndarray, threshold: float) -> list[int]:
    sums, centres = np.zeros_like(vectors), np.zeros_like(vectors)
    stories: list[int] = []
    count = 0
    for vector in vectors:
        scores = centres[:count] @ vector
        best = int(scores.argmax()) if count else 0
        if not count or scores[best] < threshold:
            best, count = count, count + 1
        sums[best] += vector
        centres[best] = sums[best] / np.linalg.norm(sums[best])
        stories.append(best)
    return stories


def main() -> None:
    labelled, *others = (rundir.load(Path(name)) for name in sys.argv[1:])
    blind.refuse_reference(labelled)
    items = ingested(labelled)
    page = {item.event.event_id: item for item in items}
    news: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for x in blind.load(labelled.folder) or []:
        if x.wanted and x.news:
            news[x.monitor_id].append((x.event_id, x.news))
    found = [
        ((m, a, b), g == h)
        for m, mine in news.items()
        for row, (a, g) in enumerate(mine)
        for b, h in mine[:row]
    ]
    pairs = [pair for pair, _ in found]
    same = np.array([x for _, x in found])
    print(f"{len(pairs):,} pairs of wanted pages of one monitor, {same.sum()} about one event\n")
    for run in others:
        story = {r.event_id: r.story_id for r in run.records if r.type == "story_assigned"}
        joined(run.name, story, pairs, same)

    reranker = runner.build_reranker(labelled.config, runner.build_stopwatch(labelled.config))
    texts = [(text(page[a]), text(page[b])) for _, a, b in pairs]
    both = reranker.score([*texts, *((b, a) for a, b in texts)])
    signals = {
        "e5": np.array([page[a].vectors[0] @ page[b].vectors[0] for _, a, b in pairs]),
        "cross-encoder": np.array(both).reshape(2, -1).max(axis=0),
        "names": np.array([shared(r"\b[A-Z][a-zA-Z]{2,}\b", a, b) for a, b in texts]),
        "numbers": np.array([shared(r"\d[\d.,]*", a, b) for a, b in texts]),
    }
    monitor = np.array([m for m, _, _ in pairs])
    sizes = Counter(monitor.tolist())
    weight = np.array([1 / sizes[m] for m in monitor.tolist()])
    alone = {(name,): values for name, values in signals.items()}
    for names in (("e5", "cross-encoder"), ("e5", "names", "numbers"), tuple(signals)):
        columns = np.stack([signals[n] / signals[n].std() for n in names], axis=1)
        alone[names] = cross_val_predict(
            LogisticRegression(),
            columns,
            same,
            groups=monitor,
            cv=GroupKFold(10),
            method="predict_proba",
            params={"sample_weight": weight},
        )[:, 1]
    print(f"\n{'signal':<36}{'AUC':>6}{'AP':>6}   every monitor alike{'AUC':>6}{'AP':>6}")
    for names, scores in alone.items():
        cells = [f(same, scores) for f in (roc_auc_score, average_precision_score)]
        alike = [
            f(same, scores, sample_weight=weight) for f in (roc_auc_score, average_precision_score)
        ]
        print(
            f"{' + '.join(names):<36}{cells[0]:>6.2f}{cells[1]:>6.2f}"
            f"{alike[0]:>28.2f}{alike[1]:>6.2f}"
        )

    print()
    vectors = np.stack([item.vectors[0] for item in items])
    for way in (nearest, centre):
        for threshold in THRESHOLDS:
            stories = way(vectors, threshold)
            story = {i.event.event_id: str(s) for i, s in zip(items, stories, strict=True)}
            largest = Counter(stories).most_common(1)[0][1]
            joined(f"{way.__name__} {threshold:.2f}", story, pairs, same)
            print(f"{'':<17}{len(set(stories)):,} stories, the largest has {largest} pages")


if __name__ == "__main__":
    main()
