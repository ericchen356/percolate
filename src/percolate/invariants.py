"""Properties every run must have, whatever the components are."""

from collections import Counter
from typing import NamedTuple

from percolate import runner
from percolate.rundir import Run


class Check(NamedTuple):
    name: str
    problems: list[str]


def check_run(run: Run) -> list[Check]:
    checks = [
        ("every path ran", _paths_ran),
        ("no duplicate alerts", _no_duplicates),
        ("every alert has a full trace", _traced),
        ("one judge config", _one_judge),
        ("same stories on every path", _same_stories),
        ("no alert before its event", _causal),
        ("latency and source delay reported", _delays),
        ("summary matches the ledger", _summary_matches),
    ]
    return [Check(name, check(run)) for name, check in checks]


def _paths_ran(run: Run) -> list[str]:
    started = {r.path for r in run.records if r.type == "run_started"}
    ingested = {r.path for r in run.records if r.type == "event_ingested"}
    return [
        f"{path}: no {what}"
        for path in run.summary["paths"]
        for what, paths in (("run_started record", started), ("events ingested", ingested))
        if path not in paths
    ]


def _no_duplicates(run: Run) -> list[str]:
    counts = Counter((a.path, a.alert_id) for a in run.alerts)
    return [f"{path}: alert {i[:12]} sent {n} times" for (path, i), n in counts.items() if n > 1]


def _traced(run: Run) -> list[str]:
    ingested = {(r.path, r.event_id) for r in run.records if r.type == "event_ingested"}
    passed = {
        (r.path, r.event_id, r.monitor_id, r.story_id)
        for r in run.records
        if r.type == "judged" and not r.verdict.failed_checks
    }
    sent = Counter((r.path, r.alert_id) for r in run.records if r.type == "alert_sent")
    problems = []
    for alert in run.alerts:
        label = f"{alert.path}: alert {alert.alert_id[:12]}"
        if not alert.source_event_ids:
            problems.append(f"{label} cites no event")
        for event_id in alert.source_event_ids:
            if (alert.path, event_id) not in ingested:
                problems.append(f"{label} cites an event that was never ingested")
            if (alert.path, event_id, alert.monitor_id, alert.story_id) not in passed:
                problems.append(f"{label} has no passing verdict")
        if not sent[alert.path, alert.alert_id]:
            problems.append(f"{label} has no alert_sent record")
    if sum(sent.values()) != len(run.alerts):
        problems.append(f"{sum(sent.values())} alert_sent records for {len(run.alerts)} alerts")
    return problems


def _one_judge(run: Run) -> list[str]:
    hashes = {
        r.judge_config_hash for r in run.records if r.type == "run_started" or r.type == "judged"
    }
    return [f"{len(hashes)} judge configs in one run"] if len(hashes) > 1 else []


def _same_stories(run: Run) -> list[str]:
    by_path = {
        path: {
            r.event_id: r.story_id
            for r in run.records
            if r.type == "story_assigned" and r.path == path
        }
        for path in run.summary["paths"]
    }
    first, *others = by_path.items()
    return [f"{first[0]} and {path} differ" for path, stories in others if stories != first[1]]


def _causal(run: Run) -> list[str]:
    seen = {(r.path, r.event_id): r.at for r in run.records if r.type == "event_ingested"}
    problems = []
    for alert in run.alerts:
        times = [seen.get((alert.path, e)) for e in alert.source_event_ids]
        known = [t for t in times if t is not None]
        if alert.alert_time < alert.event_time or any(alert.alert_time < t for t in known):
            problems.append(f"{alert.path}: alert {alert.alert_id[:12]} precedes its event")
        if known and alert.event_time != min(known):
            problems.append(f"{alert.path}: alert {alert.alert_id[:12]} has a wrong event time")
    return problems


def _delays(run: Run) -> list[str]:
    alerts = {(a.path, a.alert_id): a for a in run.alerts}
    problems = []
    for r in run.records:
        if r.type == "alert_sent" and r.alert_id is not None:
            alert = alerts.get((r.path, r.alert_id))
            if alert is None:
                continue
            expected = (alert.alert_time - alert.event_time).total_seconds()
            if abs(r.latency_s - expected) > 1e-6:
                problems.append(f"{r.path}: alert {r.alert_id[:12]} logs a wrong latency")
        elif r.type == "event_ingested":
            if r.source_delay_s is not None and r.source_delay_s < 0:
                problems.append(f"{r.path}: event {str(r.event_id)[:12]} has a negative delay")
            if r.duration_source is None:
                problems.append(f"{r.path}: event {str(r.event_id)[:12]} has no duration")
        elif r.type == "judged" and r.duration_source is None:
            problems.append(f"{r.path}: a verdict has no duration")
    return problems


def _summary_matches(run: Run) -> list[str]:
    return [
        f"{path}: {key} is {recorded.get(key)}, the ledger gives {value}"
        for path, recorded in run.summary["paths"].items()
        for key, value in runner.summarize(path, run.alerts, run.records).items()
        if recorded.get(key) != value
    ]
