"""Answers "why did this match?" and "why did this miss?" from the ledger alone."""

from collections.abc import Sequence

from percolate.ledger import LedgerRecord, SearchRun
from percolate.rundir import Run


def explain(run: Run, key: str, monitor_id: str | None = None) -> str | None:
    """Trace for an event, alert, story or monitor ID (or a unique prefix). None if unknown."""
    found = _resolve(run, key)
    if found is None:
        return None
    field, full = found
    if field == "alert_id":
        alerts = [a for a in run.alerts if a.alert_id == full]
        sections = []
        for alert in alerts:
            event_id = alert.source_event_ids[0]
            sections.append(_pair(run, alert.path, event_id, alert.monitor_id))
        return "\n\n".join([f"alert {full}", *sections])
    if field == "event_id" and monitor_id is not None:
        sections = [_pair(run, path, full, monitor_id) for path in run.summary["paths"]]
        return "\n\n".join([f"event {full}\nmonitor {monitor_id}", *sections])
    records = [r for r in run.records if getattr(r, field) == full]
    if field == "monitor_id":
        # Hourly searches that returned nothing new say nothing about a match.
        records = [r for r in records if not (r.type == "search_run" and not r.new_hits)]
        records = [r for r in records if not (r.type == "candidate_scored" and not r.passed)]
    lines = [f"{field.removesuffix('_id')} {full}"]
    for path in run.summary["paths"]:
        lines += ["", f"[{path}]", *(_line(r) for r in records if r.path == path)]
    return "\n".join(lines)


def _resolve(run: Run, key: str) -> tuple[str, str] | None:
    for field in ("alert_id", "event_id", "story_id", "monitor_id"):
        known = {getattr(r, field) for r in run.records} - {None}
        if key in known:
            return field, key
        matches = [k for k in known if len(key) >= 6 and k.startswith(key)]
        if len(matches) == 1:
            return field, matches[0]
    return None


def _pair(run: Run, path: str, event_id: str, monitor_id: str) -> str:
    """Everything one path did with one (event, monitor) pair, and where it ended."""
    records = [r for r in run.records if r.path == path]
    about_event = [r for r in records if r.event_id == event_id and r.monitor_id is None]
    decided = [r for r in records if r.event_id == event_id and r.monitor_id == monitor_id]
    searches = [
        r
        for r in records
        if r.type == "search_run" and r.monitor_id == monitor_id and event_id in dict(r.new_hits)
    ]
    lines = [_line(r, monitor_id) for r in about_event]
    lines += [_line(r, event_id=event_id) for r in searches]
    lines += [_line(r) for r in decided]
    outcome = _outcome(path, records, about_event, searches, decided, monitor_id)
    return "\n".join([f"[{path}]", *lines, f"  => {outcome}"])


def _outcome(
    path: str,
    records: Sequence[LedgerRecord],
    about_event: Sequence[LedgerRecord],
    searches: Sequence[SearchRun],
    decided: Sequence[LedgerRecord],
    monitor_id: str,
) -> str:
    routed = next(
        (r for r in records if r.type == "monitor_routed" and r.monitor_id == monitor_id), None
    )
    if routed is None:
        return "no such monitor in this run"
    if not any(r.type == "event_ingested" for r in about_event):
        return "dropped at ingest: " + ", ".join(
            r.reason for r in about_event if r.type == "event_dropped"
        )
    for record in reversed(decided):
        if record.type == "alert_sent":
            return "ALERT SENT"
        if record.type == "alert_suppressed":
            return "no alert: " + ", ".join(record.reasons)
        if record.type == "judge_skipped":
            return "no alert: near-copy of a change already judged for this monitor and story"
        if record.type == "candidate_scored" and not record.passed:
            return f"no alert: p={record.p_relevant:.2f} is below tau={record.tau}"
    if path == "push":
        if routed.route == "pull":
            return f"no alert: {routed.mtype} monitors are routed to pull"
        return "no alert: the monitor index did not return this monitor"
    if searches:
        return "no alert: returned by the search, but over the per-run judge cap"
    return "no alert: no scheduled search returned this change"


def _line(record: LedgerRecord, monitor_id: str | None = None, event_id: str | None = None) -> str:
    detail = _detail(record, monitor_id, event_id)
    return f"  {record.at:%m-%d %H:%M:%S}  {record.type:<17} {detail}"


def _detail(record: LedgerRecord, monitor_id: str | None, event_id: str | None) -> str:
    match record.type:
        case "run_started":
            return f"config {record.config_hash[:12]}"
        case "monitor_routed":
            return f"{record.mtype} -> {record.route}: {record.query}"
        case "event_ingested":
            return f"{'edit' if record.is_update else 'new page'}: {record.title} ({record.url})"
        case "event_dropped":
            return f"{record.reason}: {record.url}"
        case "story_assigned":
            return f"{record.tier} (similarity {record.similarity:.2f}) {str(record.story_id)[:12]}"
        case "monitors_matched":
            if monitor_id is not None:
                score = dict(record.hits).get(monitor_id)
                if score is not None:
                    return f"matched with score {score:.3f}"
                lowest = record.lowest_returned
                cutoff = "none returned" if lowest is None else f"lowest returned {lowest:.3f}"
                return f"not matched: min_score {record.min_score}, top {record.top_k}, {cutoff}"
            return f"{len(record.hits)} monitors at or above {record.min_score}"
        case "search_run":
            hits = dict(record.new_hits)
            if event_id is not None:
                rank = list(hits).index(event_id) + 1
                capped = ", over the judge cap" if event_id in record.over_cap else ""
                return f"new hit {rank} of {len(hits)}, score {hits[event_id]:.3f}{capped}"
            return f"{len(hits)} new, {record.already_seen} seen before, k={record.k}"
        case "candidate_scored":
            verdict = "passed" if record.passed else "cut"
            return f"{verdict}: cross-encoder {record.ce_score:.2f}, p={record.p_relevant:.2f}"
        case "judge_skipped":
            return f"near-copy group {record.copy_group[:12]}"
        case "judged":
            verdict = record.verdict
            checks = ", ".join(verdict.failed_checks) or "none"
            return f"failed checks: {checks}; confidence {verdict.confidence:.2f}; {verdict.reason}"
        case "alert_sent":
            return f"{str(record.alert_id)[:12]} after {record.latency_s:.1f}s"
        case "alert_suppressed":
            return ", ".join(record.reasons)
