"""The push-vs-pull table behind `percolate compare`."""

from datetime import datetime, timedelta
from pathlib import Path

from percolate import ledger
from percolate.config import ROOT, Prices
from percolate.eval import cost_model, metrics
from percolate.eval.labels import load_labels
from percolate.eval.split import split_monitors
from percolate.rundir import Run


def report(run: Run, *, search_price: float | None = None, show_misses: bool = False) -> str:
    config = run.config
    prices = config.prices
    if search_price is not None:
        prices = Prices.model_validate({**prices.model_dump(), "search": search_price})
    paths = list(run.summary["paths"])
    types = {
        r.monitor_id: r.mtype
        for r in run.records
        if r.type == "monitor_routed" and r.monitor_id is not None
    }
    compared = {m for m, mtype in types.items() if mtype == "push"}
    split = split_monitors(types, config.eval.dev_fraction, config.seed)
    heldout = {m for m in compared if split[m] == "heldout"}
    fixture = Path(run.summary["fixture"])
    labels = load_labels(fixture if fixture.is_absolute() else ROOT / fixture)

    def score(path: str, monitors: set[str]) -> metrics.Scores:
        return metrics.score(
            [a for a in run.alerts if a.path == path],
            labels or [],
            monitors,
            bootstrap_samples=config.eval.bootstrap_samples,
            confidence=config.eval.confidence,
            seed=config.seed,
        )

    scores = {path: score(path, heldout) for path in paths}
    # Costs cover the same monitors on every path, so pull is not charged for monitors that
    # the push system would also send to pull.
    records = {
        path: [
            r
            for r in run.records
            if r.path == path and (r.monitor_id is None or r.monitor_id in compared)
        ]
        for path in paths
    }
    ops = {path: ledger.count_ops(records[path], charged=True) for path in paths}
    costs = {path: cost_model.cost_by_operation(ops[path], prices) for path in paths}

    def latency(path: str) -> str:
        found = [r.latency_s for r in records[path] if r.type == "alert_sent"]
        return _durations(metrics.percentiles(found))

    def delay(path: str) -> str:
        ingested = [r for r in records[path] if r.type == "event_ingested"]
        known = [r.source_delay_s for r in ingested if r.source_delay_s is not None]
        return f"{_durations(metrics.percentiles(known))} ({len(ingested) - len(known)} unknown)"

    rows: list[tuple[str, list[str]]] = [
        ("alerts", [str(sum(r.type == "alert_sent" for r in records[p])) for p in paths]),
    ]
    if labels is None:
        rows.append(("recall, precision", ["no labels"] * len(paths)))
    else:
        rows += [
            ("recall (held-out)", [_ratio(scores[p].recall) for p in paths]),
            ("precision (held-out)", [_ratio(scores[p].precision) for p in paths]),
            ("duplicate alerts (held-out)", [str(scores[p].duplicates) for p in paths]),
        ]
    rows += [
        ("pipeline latency p50 / p95", [latency(p) for p in paths]),
        ("source delay p50 / p95", [delay(p) for p in paths]),
    ]
    operations = sorted({op for path in paths for op in ops[path]})
    rows += [(f"ops: {op}", [f"{ops[p].get(op, 0):,}" for p in paths]) for op in operations]
    charged = sorted({op for path in paths for op in costs[path]})
    rows += [(f"cost: {op}", [f"${costs[p].get(op, 0):.6f}" for p in paths]) for op in charged]
    rows.append(("cost: total", [f"${sum(costs[p].values()):.6f}" for p in paths]))

    fakes = [name for name, kind in run.summary["components"].items() if kind == "fake"]
    start, end = run.summary["window"]
    hours = (datetime.fromisoformat(end) - datetime.fromisoformat(start)) / timedelta(hours=1)
    changes = max(run.summary["paths"][p]["events_ingested"] for p in paths)
    rate = f" ({changes / hours:.1f} per hour)" if hours else ""
    others = len(types) - len(compared)
    lines = []
    if fakes:
        lines += [f"*** FAKE COMPONENTS ({', '.join(fakes)}): these numbers are not results ***"]
    lines += [
        f"run {run.name} | {run.summary['fixture']} | {start[:16]} to {end[:16]} | "
        f"{changes:,} changes{rate}",
        f"{len(compared)} push-type monitors compared, {len(heldout)} held out for recall; "
        f"{others} other monitors not compared",
        "alerts, latency, operations and cost cover all compared monitors",
        f"pull every {config.pull.interval_minutes:g} min | search price ${prices.search:g} | "
        "latency is service time, without queueing",
        "",
        _table(["", *paths], [[name, *cells] for name, cells in rows]),
    ]
    if "push" in paths:
        lines.append("break-even search price, for this change rate and these monitors only:")
        for path in paths:
            if path != "push":
                price = cost_model.break_even_search_price(ops["push"], ops[path], prices)
                lines.append(f"  against {path}: {_price(price)}")
    searches = max((ops[p].get(ledger.SEARCH, 0) for p in paths), default=0)
    if searches:
        flat = searches * prices.pull_run_all_in
        lines.append(f"reference: the same pull runs at Exa's list price would cost ${flat:.4f}")
    if show_misses and labels is not None:
        keys = {
            (x.label.monitor_id, x.label.story or x.label.page, x.label.update): x
            for x in reversed(labels)
            if x.label.label == "positive"
        }
        for path in paths:
            # Reading held-out misses while tuning would leak the held-out set (D-009).
            lines += ["", f"missed by {path} (dev monitors only):"]
            lines += [
                f"  {unit[0]}  {unit[1]} (update {unit[2]})  event {keys[unit].event_id[:12]}"
                for unit in score(path, compared - heldout).missed
            ] or ["  none"]
    return "\n".join(lines)


def _price(price: float | None) -> str:
    if price is None:
        return "n/a"
    return (
        f"${price:.3g} per search" if price > 0 else "none, push costs less even with free searches"
    )


def _durations(values: tuple[float, float] | None) -> str:
    return "n/a" if values is None else " / ".join(_duration(value) for value in values)


def _duration(seconds: float) -> str:
    for unit, size in (("h", 3600), ("min", 60), ("s", 1)):
        if seconds >= size:
            return f"{seconds / size:.3g}{unit}"
    return f"{seconds * 1000:.3g}ms"


def _ratio(ratio: metrics.Ratio) -> str:
    if ratio.value is None:
        return "n/a"
    text = f"{ratio.value:.2f} ({ratio.hits}/{ratio.total})"
    return text if ratio.low is None else f"{text} [{ratio.low:.2f}, {ratio.high:.2f}]"


def _table(header: list[str], rows: list[list[str]]) -> str:
    widths = [max(len(row[i]) for row in [header, *rows]) for i in range(len(header))]
    rule = ["-" * width for width in widths]
    return "\n".join(
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in [header, rule, *rows]
    )
