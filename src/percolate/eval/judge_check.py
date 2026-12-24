"""Scores the judge on labelled rows of dev monitors, to tune its prompt (D-009).

It never touches a held-out monitor. Rows of one story are judged in order, each with the
facts that the judge itself sent before, as in the pipeline.
"""

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

from percolate import ledger
from percolate.config import Prices
from percolate.eval.cost_model import total_cost
from percolate.eval.labels import ResolvedLabel
from percolate.eval.split import Split
from percolate.types import ChangeEvent, Judge, JudgeRequest, Monitor, Verdict


class Row(NamedTuple):
    label: ResolvedLabel
    verdict: Verdict
    expected: bool  # should this change alert, given what was sent before it?

    @property
    def alerted(self) -> bool:
        return not self.verdict.failed_checks


def check(
    labels: Sequence[ResolvedLabel],
    events: Mapping[str, ChangeEvent],
    monitors: Mapping[str, Monitor],
    split: Mapping[str, Split],
    judge: Judge,
    concurrency: int,
) -> list[Row]:
    """Judge every labelled row of the given monitors. All of them must be dev monitors."""
    if heldout := sorted(m for m in monitors if split[m] != "dev"):
        raise ValueError(f"held-out monitors must not be used for tuning: {', '.join(heldout)}")
    lanes: dict[tuple[str, str], list[ResolvedLabel]] = defaultdict(list)
    seen: set[tuple[str, str]] = set()
    for row in labels:
        # A page version that was dropped at ingest never reaches the judge. A page delivered
        # twice has two labels but one event, and the second delivery is dropped.
        pair = (row.label.monitor_id, row.event_id)
        if row.label.monitor_id in monitors and row.event_id in events and pair not in seen:
            seen.add(pair)
            lanes[row.label.monitor_id, row.label.story or row.event_id].append(row)
    for lane in lanes.values():
        lane.sort(key=lambda row: (events[row.event_id].time_seen, row.event_id))

    def judge_lane(key: tuple[str, str]) -> list[Row]:
        monitor = monitors[key[0]]
        facts: tuple[str, ...] = ()
        reported: set[int] = set()
        rows = []
        for row in lanes[key]:
            request = JudgeRequest(
                event=events[row.event_id], monitor=monitor, story_id=key[1], sent_facts=facts
            )
            [verdict] = judge.judge([request])
            positive = row.label.label == "positive"
            found = Row(row, verdict, positive and row.label.update not in reported)
            rows.append(found)
            if found.alerted:
                facts += verdict.facts or (request.event.title,)  # as in decide.py
                reported.add(row.label.update)
        return rows

    with ThreadPoolExecutor(concurrency) as pool:
        return [row for lane in pool.map(judge_lane, lanes) for row in lane]


def report(rows: Sequence[Row], prices: Prices, *, show_all: bool = False) -> str:
    counts = Counter((row.expected, row.alerted) for row in rows)
    asked = [usage for row in rows for usage in row.verdict.usage]
    ops: Counter[str] = Counter()
    for usage in asked:
        ops[ledger.JUDGE_IN + usage.model] += usage.input_tokens
        ops[ledger.JUDGE_OUT + usage.model] += usage.output_tokens
    calls = Counter(usage.model for usage in asked)
    escalated = sum(len({u.model for u in row.verdict.usage}) > 1 for row in rows)
    failed = Counter(row.verdict.status for row in rows if row.verdict.status != "ok")
    lines = []
    for row in rows:
        if show_all or row.expected != row.alerted:
            label, verdict = row.label.label, row.verdict
            kind = {(True, False): "MISSED", (False, True): "WRONG "}
            got = ", ".join(verdict.failed_checks) or "alert"
            lines += [
                f"{kind.get((row.expected, row.alerted), 'ok    ')}  {label.monitor_id}  "
                f"{label.page} ({label.label}, {label.story or '-'} {label.update})",
                f"        {got}; confidence {verdict.confidence:.2f}; {verdict.reason}",
                *(f"        - {fact}" for fact in verdict.facts),
            ]
    wanted = counts[True, True] + counts[True, False]
    unwanted = counts[False, True] + counts[False, False]
    lines += [
        f"{len(rows)} dev rows: {counts[True, True]} of {wanted} wanted alerts sent, "
        f"{counts[False, True]} of {unwanted} unwanted alerts sent",
        f"escalated: {escalated} of {len(rows)} ({escalated / len(rows):.0%}); "
        f"without a usable answer: {dict(failed) or 'none'}",
    ]
    for model, number in calls.items():
        tokens_in = ops[ledger.JUDGE_IN + model] / number
        tokens_out = ops[ledger.JUDGE_OUT + model] / number
        lines.append(
            f"{model}: {number} calls of {tokens_in:.0f} input and {tokens_out:.0f} output tokens"
        )
    lines.append(f"cost of these calls: ${total_cost(ops, prices):.4f}")
    return "\n".join(lines)
