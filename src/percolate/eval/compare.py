"""The push-vs-pull table behind `percolate compare`."""

import json
from collections.abc import Collection, Sequence
from datetime import datetime, timedelta

from percolate import ledger
from percolate.config import ROOT, Prices
from percolate.eval import cost_model, metrics
from percolate.eval.labels import load_labels
from percolate.eval.split import Split, load_split
from percolate.rundir import Run

SAMPLING = "sampling.json"  # beside the pages of a thinned slice: {"fraction": 0.05}


class View:
    """What every report needs to know about a run: which monitors each path covered."""

    def __init__(self, run: Run) -> None:
        self.run = run
        self.paths = list(run.summary["paths"])
        routed = [r for r in run.records if r.type == "monitor_routed"]
        self.types = {str(r.monitor_id): r.mtype for r in routed}
        # Only push-type monitors are compared: the push system sends the others to pull too.
        self.compared = {m for m, mtype in self.types.items() if mtype == "push"}
        covered = {
            path: {r.monitor_id for r in routed if r.path == path and r.route != "not_sampled"}
            for path in self.paths
        }
        self.sampled = {path for path in self.paths if self.compared - covered[path]}
        self.shared = {m for m in self.compared if all(m in covered[p] for p in self.paths)}
        # An absolute path stays as it is.
        self.fixture = ROOT / run.summary["fixture"]

    def alerts(self, path: str, monitors: Collection[str]) -> list:
        return [a for a in self.run.alerts if a.path == path and a.monitor_id in monitors]

    def ops(self, path: str) -> dict[str, int]:
        """Charged operations for the compared monitors, and for work shared by all of them."""
        mine = [
            r
            for r in self.run.records
            if r.path == path and (r.monitor_id is None or r.monitor_id in self.compared)
        ]
        return ledger.count_ops(mine, charged=True)

    def latencies(self, path: str, monitors: Collection[str]) -> list[float]:
        return [
            r.latency_s
            for r in self.run.records
            if r.type == "alert_sent" and r.path == path and r.monitor_id in monitors
        ]

    @property
    def sampling_fraction(self) -> float:
        """The share of the news in this window that the slice holds. 1 if it is not thinned."""
        path = self.fixture / SAMPLING
        return json.loads(path.read_text(encoding="utf-8"))["fraction"] if path.exists() else 1.0


def report(
    run: Run,
    *,
    search_price: float | None = None,
    show_misses: bool = False,
    side: Split = "dev",
) -> str:
    """Scores the dev monitors unless asked for the held-out ones, which no tuning session
    should see (D-009)."""
    config = run.config
    prices = config.prices
    if search_price is not None:
        prices = Prices.model_validate({**prices.model_dump(), "search": search_price})
    view = View(run)
    paths, compared = view.paths, view.compared
    split = load_split(view.fixture, view.types, config.eval.dev_fraction, config.seed)
    scored = {m for m in view.shared if split[m] == side}
    labels = load_labels(view.fixture)
    sampling = {
        "bootstrap_samples": config.eval.bootstrap_samples,
        "confidence": config.eval.confidence,
        "seed": config.seed,
    }

    def score(path: str, monitors: set[str]) -> metrics.Scores:
        return metrics.score(view.alerts(path, monitors), labels or [], monitors, **sampling)

    scores = {path: score(path, scored) for path in paths}
    full = [path for path in paths if path not in view.sampled]
    ops = {path: view.ops(path) for path in full}
    costs = {path: cost_model.cost_by_operation(ops[path], prices) for path in full}

    def row(name: str, cell, over: Collection[str] = tuple(full)) -> tuple[str, list[str]]:
        return name, [cell(path) if path in over else "sample" for path in paths]

    def delay(path: str) -> str:
        ingested = [r for r in run.records if r.type == "event_ingested" and r.path == path]
        known = [r.source_delay_s for r in ingested if r.source_delay_s is not None]
        return f"{durations(metrics.percentiles(known))} ({len(ingested) - len(known)} unknown)"

    rows = [row("alerts", lambda p: str(len(view.alerts(p, compared))))]
    if labels is None:
        rows.append(("recall, precision", ["no labels"] * len(paths)))
    else:
        rows += [
            row(f"recall ({side})", lambda p: ratio(scores[p].recall), paths),
            row(f"precision ({side})", lambda p: ratio(scores[p].precision), paths),
            row(f"duplicate alerts ({side})", lambda p: str(scores[p].duplicates), paths),
        ]
    rows += [
        row(
            "pipeline latency p50 / p95",
            lambda p: durations(metrics.percentiles(view.latencies(p, compared))),
        ),
        row("source delay p50 / p95", delay, paths),
    ]
    for op in sorted({op for path in full for op in ops[path]}):
        rows.append(row(f"ops: {op}", lambda p, op=op: f"{ops[p].get(op, 0):,}"))
    for op in sorted({op for path in full for op in costs[path]}):
        rows.append(row(f"cost: {op}", lambda p, op=op: f"${costs[p].get(op, 0):.6f}"))
    rows.append(row("cost: total", lambda p: f"${sum(costs[p].values()):.6f}"))
    rows.append(
        row(
            "cost: total with index upkeep",
            lambda p: f"${sum(costs[p].values()) + cost_model.index_upkeep(ops[p], prices):.6f}",
        )
    )
    fraction = view.sampling_fraction
    whole = {path: cost_model.at_change_rate(ops[path], 1 / fraction) for path in full}
    if fraction < 1:
        rows.append(
            row(
                f"cost: total at the full change rate (x{1 / fraction:.3g})",
                lambda p: f"${cost_model.total_cost(whole[p], prices):.6f}",
            )
        )

    fakes = [name for name, kind in run.summary["components"].items() if kind == "fake"]
    start, end = run.summary["window"]
    hours = (datetime.fromisoformat(end) - datetime.fromisoformat(start)) / timedelta(hours=1)
    changes = max(run.summary["paths"][p]["events_ingested"] for p in paths)
    rate = f" ({changes / hours:.1f} per hour)" if hours else ""
    others = len(view.types) - len(compared)
    lines = []
    if fakes:
        lines += [f"*** FAKE COMPONENTS ({', '.join(fakes)}): these numbers are not results ***"]
    lines += [
        f"run {run.name} | {run.summary['fixture']} | {start[:16]} to {end[:16]} | "
        f"{changes:,} changes{rate}",
        f"{len(compared)} push-type monitors compared, {len(scored)} {side} monitors for recall; "
        f"{others} other monitors not compared",
        "alerts, latency, operations and cost cover all compared monitors",
        f"pull every {config.pull.interval_minutes:g} min | search price ${prices.search:g} | "
        f"gate: {config.rerank.scorer}, tau {config.rerank.tau:g} | "
        "latency is service time, without queueing",
        "",
        table(["", *paths], [[name, *cells] for name, cells in rows]),
    ]
    if fraction < 1:
        lines.append(
            "costs at the full change rate assume that a search returns as many times more pages "
            "at the same price. With these limits pull reads less, see `percolate intervals`"
        )
    if "push" in paths:
        rivals = [path for path in paths if path != "push"]
        if labels is not None:
            lines.append(f"recall of push minus the other path ({side}, paired by monitor):")
            for path in rivals:
                found = metrics.recall_difference(scores["push"], scores[path], **sampling)
                lines.append(f"  against {path}: {difference(found)}")
        shared = f"{len(view.shared)} monitors that every path ran"
        lines.append(f"stories alerted, on the {shared} (agreement, not recall):")
        for path in rivals:
            same = metrics.agreement(
                view.alerts("push", view.shared), view.alerts(path, view.shared)
            )
            lines.append(
                f"  push and {path}: {same.both} both, {same.only_first} push only, "
                f"{same.only_second} {path} only"
            )
        lines.append("break-even search price, for this change rate and these monitors only:")
        for path in rivals:
            if path in view.sampled:
                lines.append(f"  against {path}: not compared, it ran only a sample of monitors")
                continue
            price = cost_model.break_even_search_price(ops["push"], ops[path], prices)
            lines.append(f"  against {path}: {_price(price)}")
            if fraction < 1:
                price = cost_model.break_even_search_price(whole["push"], whole[path], prices)
                lines.append(f"  against {path}, at the full change rate: {_price(price)}")
    searches = max((ops[p].get(ledger.SEARCH, 0) for p in full), default=0)
    if searches:
        flat = searches * prices.pull_run_all_in
        lines.append(f"reference: the same pull runs at Exa's list price would cost ${flat:.4f}")
    if show_misses and labels is not None:
        dev = {m for m in view.shared if split[m] == "dev"}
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
                for unit in score(path, dev).missed
            ] or ["  none"]
    return "\n".join(lines)


def difference(found: metrics.Difference | None) -> str:
    if found is None:
        return "n/a"
    return f"{found.value:+.2f} [{found.low:+.2f}, {found.high:+.2f}]"


def _price(price: float | None) -> str:
    if price is None:
        return "n/a"
    return (
        f"${price:.3g} per search" if price > 0 else "none, push costs less even with free searches"
    )


def durations(values: tuple[float, float] | None) -> str:
    return "n/a" if values is None else " / ".join(duration(value) for value in values)


def duration(seconds: float) -> str:
    for unit, size in (("h", 3600), ("min", 60), ("s", 1)):
        if seconds >= size:
            return f"{seconds / size:.3g}{unit}"
    return f"{seconds * 1000:.3g}ms"


def ratio(ratio: metrics.Ratio) -> str:
    if ratio.value is None:
        return "n/a"
    text = f"{ratio.value:.2f} ({ratio.hits}/{ratio.total})"
    return text if ratio.low is None else f"{text} [{ratio.low:.2f}, {ratio.high:.2f}]"


def table(header: list[str], rows: list[list[str]]) -> str:
    widths = [max(len(row[i]) for row in [header, *rows]) for i in range(len(header))]
    rule = ["-" * width for width in widths]
    return "\n".join(
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in [header, rule, *rows]
    )


def markdown_table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    return [
        "| " + " | ".join(header) + " |",
        "|" + "---|" * len(header),
        *("| " + " | ".join(row) + " |" for row in rows),
    ]
