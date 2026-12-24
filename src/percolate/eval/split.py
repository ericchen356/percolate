"""Dev / held-out split by monitor (D-009). Tune on dev, report on held-out."""

from collections import defaultdict
from collections.abc import Mapping
from typing import Literal

from percolate import ids

Split = Literal["dev", "heldout"]


def split_monitors(types: Mapping[str, str], dev_fraction: float, seed: int) -> dict[str, Split]:
    """Assign each monitor a side, keeping the same share of every monitor type."""
    strata: dict[str, list[str]] = defaultdict(list)
    for monitor_id, mtype in types.items():
        strata[mtype].append(monitor_id)
    assigned: dict[str, Split] = {}
    for members in strata.values():
        members.sort(key=lambda m: (ids.stable_bucket(m, 2**32, f"split-{seed}"), m))
        dev = round(len(members) * dev_fraction)
        assigned |= {m: "dev" if i < dev else "heldout" for i, m in enumerate(members)}
    return assigned
