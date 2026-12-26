"""Draw fresh monitors of a news slice to score recall on, and list them as a reference.

They are taken from the push-type monitors that are neither in a reference already nor among those
the gate was fitted on. The IDs are added to eval.reference, so that no later fit can use them.

    uv run python scripts/draw_reference.py data/raw/news48 data/raw/news48-ref2 --count 200
"""

import argparse
import shutil
from pathlib import Path

from percolate import ids
from percolate.config import ROOT, load_config
from percolate.push.calibrate import Calibration
from percolate.stream.replay import load_monitors


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--count", type=int, required=True)
    args = parser.parse_args()
    config = load_config()
    listed = ROOT / config.eval.reference
    text = listed.read_text(encoding="utf-8")
    fitted = Calibration.model_validate_json(
        (ROOT / config.rerank.calibration).read_text(encoding="utf-8")
    )
    used = {*text.splitlines(), *fitted.monitors}
    free = [
        m
        for m in load_monitors(args.source / "monitors.jsonl")
        if m.mtype == "push" and m.monitor_id not in used
    ]
    salt = f"{args.out.name}-{config.seed}"
    free.sort(key=lambda m: (ids.stable_bucket(m.monitor_id, 2**32, salt), m.monitor_id))
    chosen = free[: args.count]
    args.out.mkdir(parents=True)  # an existing slice is never replaced
    for name in ("pages.jsonl", "sampling.json"):
        shutil.copyfile(args.source / name, args.out / name)
    (args.out / "monitors.jsonl").write_text(
        "".join(m.model_dump_json() + "\n" for m in chosen), encoding="utf-8", newline="\n"
    )
    names = "".join(f"{m}\n" for m in sorted(m.monitor_id for m in chosen))
    header = f"# {len(chosen)} monitors of {args.out.name}, drawn by scripts/draw_reference.py\n"
    listed.write_text(text + header + names, encoding="utf-8", newline="\n")
    print(f"{len(chosen)} of {len(free)} unused monitors -> {args.out} and {listed}")


if __name__ == "__main__":
    main()
