"""Estimate the wanted news that a run made with configs/fit_below_cut.yaml did not judge.

Draws random pairs of a monitor and a page from what the run left out: pairs in its similarity
band that scored below the prefilter, and pairs below the band. Those below the band are read by
the cross-encoder first, and the judge gets the ones above the prefilter. What the judge would
alert on gets a blind label.

    .cache/venv-gpu/Scripts/python scripts/sample_below_cut.py runs/news48_fit_wide
"""

import argparse
import json
from pathlib import Path

import numpy as np

from percolate import gate, rundir, runner
from percolate.config import ROOT, load_config
from percolate.eval import blind
from percolate.stream.replay import load_monitors, load_pages
from percolate.types import JudgeRequest

BANDS = (0.70, 0.75, 0.76, 0.77, 0.78)  # below the run's cut; what is under the first is not sampled


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--judged", type=int, default=2000, help="from the band, below the filter")
    parser.add_argument("--read", type=int, default=5000, help="from each band below the cut")
    args = parser.parse_args()
    run = rundir.load(args.run)
    blind.refuse_reference(run)
    config, labeller = run.config, load_config()
    prefilter, floor = config.rerank.tau, config.match.min_score
    folder = ROOT / run.summary["fixture"]
    monitors = load_monitors(folder / "monitors.jsonl")
    parts = runner.build_components(config, runner.build_stopwatch(config))
    items = runner.ingest_all(load_pages(folder / "pages.jsonl"), config, parts)
    vectors = [parts.embedder.embed([m.query, *m.examples], "query") for m in monitors]
    pages = np.concatenate([item.vectors for item in items])
    starts = np.cumsum([0, *(len(item.vectors) for item in items[:-1])])
    similarity = np.stack(
        [np.maximum.reduceat((pages @ mine.T).max(axis=1), starts) for mine in vectors]
    )
    rng = np.random.default_rng(config.seed)

    def draw(places: np.ndarray, count: int) -> list[tuple[int, int]]:
        picked = rng.choice(len(places), min(count, len(places)), replace=False)
        return [(int(m), int(e)) for m, e in places[picked]]

    row = {m.monitor_id: i for i, m in enumerate(monitors)}
    column = {item.event.event_id: i for i, item in enumerate(items)}
    low = np.array(
        [
            (row[str(r.monitor_id)], column[str(r.event_id)])
            for r in run.records
            if r.type == "candidate_scored" and not r.passed
        ]
    )
    strata = [(f"{floor:g} and above, score below {prefilter:g}", len(low), draw(low, args.judged))]
    reranker = runner.build_reranker(config, runner.build_stopwatch(config))
    for start, end in zip(BANDS, (*BANDS[1:], floor), strict=True):
        places = np.argwhere((similarity >= start) & (similarity < end))
        drawn = draw(places, args.read)
        texts = []
        for m, e in drawn:
            nearest = gate.match(items[e].vectors, vectors[m]).example
            texts.append(gate.pair_texts(monitors[m], items[e].event, nearest, config.rerank.reads))
        scores = iter(reranker.score([text for each in texts for text in each]))
        best = [max(next(scores) for _ in each) for each in texts]
        kept = [pair for pair, score in zip(drawn, best, strict=True) if score >= prefilter]
        name = f"{start:g} to {end:g}, score {prefilter:g} and above ({len(drawn):,} read)"
        strata.append((name, round(len(places) * len(kept) / len(drawn)), kept))

    calls = runner.build_model_calls(labeller, runner.build_stopwatch(labeller), purpose="blind")
    for name, size, drawn in strata:
        requests = [
            JudgeRequest(
                event=items[e].event,
                monitor=monitors[m],
                story_id=items[e].story.story_id,
                sent_facts=(),
            )
            for m, e in drawn
        ]
        verdicts = parts.judge.judge(requests)
        alerted = [
            blind.Pair(str(v.monitor_id), str(v.event_id), str(v.story_id), True)
            for v in verdicts
            if not v.failed_checks
        ]
        labels = blind.label(
            alerted,
            {m.monitor_id: m for m in monitors},
            {item.event.event_id: item.event for item in items},
            labeller.eval.blind,
            calls,
            labeller.judge.concurrency,
        )
        found = [x for x in labels if x.wanted]
        with (args.run / "below_cut.jsonl").open("a", encoding="utf-8", newline="\n") as file:
            record = {"stratum": name, "pairs": size, "judged": len(drawn)}
            wanted = [x.model_dump(mode="json") for x in found]
            file.write(json.dumps({**record, "alerts": len(alerted), "wanted": wanted}) + "\n")
        share = len(found) / len(drawn) if drawn else 0.0
        print(
            f"{name}: {len(drawn):,} of about {size:,} pairs judged, {len(alerted)} alerts, "
            f"{len(found)} wanted, so about {share * size:.0f} wanted pages in all",
            flush=True,
        )


if __name__ == "__main__":
    main()
