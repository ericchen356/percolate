---
name: prove
description: Collect evidence that the current change works. Runs the full checks and the tiny-fixture replay, invariants and compare, and prints an evidence block. Use before saying a slice or milestone is done.
---
Run these from the repo root and keep the outputs:

1. `./scripts/check.sh`
2. `uv run percolate replay --fixture tiny --path both --out runs/prove`
3. `uv run percolate invariants runs/prove`
4. `uv run percolate compare runs/prove`
5. Run the replay a second time to `runs/prove2` and confirm the alert_id sets are identical (determinism): `diff <(jq -r .alert_id runs/prove/alerts.jsonl | sort) <(jq -r .alert_id runs/prove2/alerts.jsonl | sort)`

If a lever is not built yet (early M0), say which one and run what exists.

Output an evidence block:

```
EVIDENCE (<branch>, <short commit>)
check.sh:   <ALL PASSED | FAILED + failing step>
replay:     <events, alerts push/pull, wall time>
invariants: <PASS | failures>
compare:    <the table>
determinism:<identical | differs>
```

If anything fails, stop and report it. Do not call the work done.
