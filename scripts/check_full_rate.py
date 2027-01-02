"""Does pull read the same share of the news if the news and its limits shrink by the same factor?

`configs/pull_full_rate.yaml` stands for the whole feed on a slice that holds a tenth of it. That
rests on this. Here all pages are replayed with three times small limits, and each random third of
the pages with the small limits. The shares that pull reads should agree. The time that a page
waits for the judge need not: small numbers bunch, and a cap of 1 fills more often. Needs the stored
embeddings and scores (a GPU environment) and makes no API call. One line per part, so that the
parts can run at the same time (part "all", 0, 1 or 2):

    python scripts/check_full_rate.py runs/ref2_stories runs/pool_ref2 360 all runs/cuda.yaml

Add `ungated` after the part for pull without the gate (D-037). Its news is then counted against all
that was labelled, because it can read pages that push turns down.
"""

import random
import sys
from pathlib import Path

from percolate import rundir, runner
from percolate.config import ROOT, load_config
from percolate.eval import compare, metrics, stories
from percolate.rundir import Run
from percolate.runner import RunResult
from percolate.stream.replay import load_monitors, load_pages
from percolate.types import PathName

PARTS = 3
SMALL = {  # of a third of the pages, near configs/pull_full_rate.yaml
    "first_run_candidates": 1,
    "later_run_candidates": 4,
    "max_judged_per_run": 1,
    "fusion_depth": 10,
}


def pairs(run: Run | RunResult, path: str) -> tuple[set, set]:
    """The (monitor, page) pairs that were scored, and those that passed the gate. Without a gate
    both are the pages that went to the judge."""
    if path == "pull":
        read = {
            (r.monitor_id, r.event_id)
            for r in run.records
            if r.type == "judged" or (r.type == "judge_skipped" and r.reason == "near_copy")
        }
        return read, read
    found = [r for r in run.records if r.type == "candidate_scored" and r.path == path]
    return (
        {(r.monitor_id, r.event_id) for r in found},
        {(r.monitor_id, r.event_id) for r in found if r.passed},
    )


def main(
    base: Path, labels: Path, minutes: float, part: str, path: PathName, overlays: list[Path]
) -> None:
    push = rundir.load(base)
    folder = ROOT / push.summary["fixture"]
    pages = load_pages(folder / "pages.jsonl")
    grow = PARTS if part == "all" else 1
    if part != "all":
        urls = sorted({page.url for page in pages})
        random.Random(push.config.seed).shuffle(urls)
        kept = set(urls[int(part) :: PARTS])
        pages = [page for page in pages if page.url in kept]
    pull = {name: grow * limit for name, limit in SMALL.items()} | {"interval_minutes": minutes}
    # Pull's candidates do not depend on a verdict, so the fake judge changes nothing here.
    config = load_config(
        overlay=overlays, overrides={"pull": pull, "components": {"judge": "fake"}}
    )
    result = runner.replay(pages, load_monitors(folder / "monitors.jsonl"), config, [path])

    seen = {r.event_id for r in result.records if r.type == "event_ingested"}
    scored, passed = pairs(result, path)
    all_scored, all_passed = ({k for k in x if k[1] in seen} for x in pairs(push, "push"))
    _, news = stories.read_labels(rundir.load(labels))
    wanted_from = all_passed if path == "pull_gated" else {k for k in news if k[1] in seen}
    ours, theirs = (
        {(m, news[m, e]) for m, e in side if news.get((m, e))} for side in (passed, wanted_from)
    )
    seen_at = {r.event_id: r.at for r in result.records if r.type == "event_ingested"}
    waits = [
        (r.at - seen_at[r.event_id]).total_seconds() for r in result.records if r.type == "judged"
    ]
    print(
        f"{path}, {minutes:g} min, part {part}: {len(pages)} pages, "
        f"scored {len(scored & all_scored) / len(all_scored):.1%} of {len(all_scored)}, "
        f"passed {len(passed & all_passed) / len(all_passed):.1%} of {len(all_passed)}, "
        f"news {len(ours)} of {len(theirs)}, "
        f"wait for the judge p50 / p95 {compare.durations(metrics.percentiles(waits))}"
    )


if __name__ == "__main__":
    base, labels, minutes, part, *overlays = sys.argv[1:]
    path: PathName = "pull_gated"
    if overlays[:1] == ["ungated"]:
        path, overlays = "pull", overlays[1:]
    main(Path(base), Path(labels), float(minutes), part, path, [Path(x) for x in overlays])
