"""Draw monitors of a news slice for fitting the gate, apart from the recall reference.

The pages stay the same. The 100 monitors that ungated pull runs (D-029) are left out, because
the result is scored on them.

    uv run python scripts/make_fit_slice.py data/raw/news48 data/raw/news48-fit --count 250
"""

import argparse
import shutil
from pathlib import Path

from percolate import ids
from percolate.config import load_config
from percolate.runner import recall_reference
from percolate.stream.replay import load_monitors


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument(
        "--with-reference", action="store_true", help="Add the reference, to score the gate on it."
    )
    args = parser.parse_args()
    config = load_config(overlay=Path("configs/slice.yaml"))
    assert config.pull.ungated_sample is not None
    monitors = load_monitors(args.source / "monitors.jsonl")
    reference = recall_reference(monitors, config.pull.ungated_sample, config.seed)
    free = [m for m in monitors if m.mtype == "push" and m.monitor_id not in reference]
    free.sort(key=lambda m: (ids.stable_bucket(m.monitor_id, 2**32, f"fit-{config.seed}"),))
    chosen = free[: args.count]
    if args.with_reference:
        chosen += [m for m in monitors if m.monitor_id in reference]
    args.out.mkdir(parents=True)  # an existing slice is never replaced
    for name in ("pages.jsonl", "sampling.json"):
        shutil.copyfile(args.source / name, args.out / name)
    text = "".join(m.model_dump_json() + "\n" for m in chosen)
    (args.out / "monitors.jsonl").write_text(text, encoding="utf-8", newline="\n")
    print(f"{len(chosen)} monitors, {len(reference)} in the reference -> {args.out}")


if __name__ == "__main__":
    main()
