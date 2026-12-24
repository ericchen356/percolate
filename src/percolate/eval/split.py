"""Dev / held-out split by monitor (D-009). Tune on dev, report on held-out.

A fixture freezes its split in split.json, so that adding a monitor never moves another one
from held-out to dev after a prompt or a threshold was tuned on dev.
"""

import json
from collections import defaultdict
from collections.abc import Mapping
from pathlib import Path
from typing import Literal, get_args

from percolate import ids

Split = Literal["dev", "heldout"]
FILE = "split.json"


def split_monitors(
    types: Mapping[str, str],
    dev_fraction: float,
    seed: int,
    frozen: Mapping[str, Split] | None = None,
) -> dict[str, Split]:
    """Assign each monitor a side, keeping the same share of every monitor type.

    Monitors in `frozen` keep their side. The others fill up the dev share of their type.
    """
    assigned: dict[str, Split] = {m: side for m, side in (frozen or {}).items() if m in types}
    strata: dict[str, list[str]] = defaultdict(list)
    for monitor_id, mtype in types.items():
        strata[mtype].append(monitor_id)
    for members in strata.values():
        target = round(len(members) * dev_fraction)
        missing = target - sum(assigned.get(m) == "dev" for m in members)
        new = [m for m in members if m not in assigned]
        new.sort(key=lambda m: (ids.stable_bucket(m, 2**32, f"split-{seed}"), m))
        assigned |= {m: "dev" if i < missing else "heldout" for i, m in enumerate(new)}
    return assigned


def load_split(
    fixture: Path, types: Mapping[str, str], dev_fraction: float, seed: int
) -> dict[str, Split]:
    """The frozen split of a fixture, or a computed one if the fixture has none."""
    path = fixture / FILE
    if not path.exists():
        return split_monitors(types, dev_fraction, seed)
    frozen = _read(path)
    if missing := sorted(set(types) - set(frozen)):
        raise ValueError(f"{path} lacks monitors, run `percolate freeze-split`: {missing[0]}")
    return {m: frozen[m] for m in types}


def freeze_split(
    fixture: Path, types: Mapping[str, str], dev_fraction: float, seed: int
) -> dict[str, Split]:
    """Write split.json. Monitors that it already holds keep their side."""
    path = fixture / FILE
    frozen = _read(path) if path.exists() else {}
    split = frozen | split_monitors(types, dev_fraction, seed, frozen)
    sides = {side: sorted(m for m in split if split[m] == side) for side in ("dev", "heldout")}
    path.write_text(json.dumps(sides, indent=2) + "\n", encoding="utf-8", newline="\n")
    return split


def _read(path: Path) -> dict[str, Split]:
    sides = json.loads(path.read_text(encoding="utf-8"))
    assigned: dict[str, Split] = {}
    for side in get_args(Split):
        assigned |= {m: side for m in sides[side]}
    return assigned
