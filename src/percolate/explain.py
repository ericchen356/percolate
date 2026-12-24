"""Answers "why did this match?" and "why did this miss?" from the ledger alone."""

from collections.abc import Sequence

from percolate.ledger import PREFIX, LedgerRecord, MonitorsMatched, SearchRun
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
        if r.type == "search_run"
        and r.monitor_id == monitor_id
        and (event_id in dict(r.new_hits) or event_id[:PREFIX] in r.below_min_score)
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
    if routed.route == "not_sampled":
        return "not run: ungated pull covers only a sample of the monitors"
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
            if record.reason == "over_cap":
                return "no alert: over the judge cap in every run that returned it"
            return "no alert: near-copy of a change already judged for this monitor and story"
        if record.type == "candidate_scored" and not record.passed:
            return f"no alert: p={record.p_relevant:.2f} is below tau={record.tau}"
    if path == "push":
        if routed.route == "pull":
            return f"no alert: {routed.mtype} monitors are routed to pull"
        matched = next(r for r in about_event if r.type == "monitors_matched")
        score = dict(matched.hits).get(monitor_id)
        if score is None:
            return f"no alert: {_unlisted(matched)}"
        return f"no alert: similarity {score:.3f} is below min_score {matched.min_score}"
    if searches:
        return "no alert: similarity is below min_score"
    seen_at = about_event[0].at
    covering = [
        r
        for r in records
        if r.type == "search_run" and r.monitor_id == monitor_id and r.since <= seen_at <= r.at
    ]
    if not covering:
        return "no alert: no scheduled search covered this change"
    return (
        f"no alert: {len(covering)} searches covered this change, and it never ranked in "
        f"their top {max(r.k for r in covering)}"
    )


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
                if score is None:
                    return _unlisted(record)
                verdict = "matched" if score >= record.min_score else "cut"
                return f"{verdict}: similarity {score:.3f}, min_score {record.min_score}"
            matched = sum(score >= record.min_score for _, score in record.hits)
            return f"{matched} monitors at or above {record.min_score}"
        case "search_run":
            hits = dict(record.new_hits)
            cut = len(record.below_min_score.split())
            if event_id is not None and event_id not in hits:
                return f"found, and cut by min_score with {cut - 1} others"
            if event_id is not None:
                rank = list(hits).index(event_id) + 1
                return f"new hit {rank} of {len(hits)}, score {hits[event_id]:.3f}"
            below = f", {cut} cut by min_score" if cut else ""
            return f"{len(hits)} new{below}, {record.excluded} settled before, k={record.k}"
        case "candidate_scored":
            verdict = "passed" if record.passed else "cut"
            parts = [f"similarity {record.similarity:.3f}"]
            if record.query_score is not None:
                parts.append(f"cross-encoder on query {record.query_score:.2f}")
            if record.example_score is not None:
                parts.append(f"on example {record.example} {record.example_score:.2f}")
            return f"{verdict}: {', '.join(parts)}; p={record.p_relevant:.2f}"
        case "judge_skipped":
            if record.reason == "over_cap":
                return "over the per-run judge cap, left for a later run"
            return f"near-copy group {record.copy_group[:12]}"
        case "judged":
            verdict = record.verdict
            checks = ", ".join(verdict.failed_checks) or "none"
            return f"failed checks: {checks}; confidence {verdict.confidence:.2f}; {verdict.reason}"
        case "alert_sent":
            return f"{str(record.alert_id)[:12]} after {record.latency_s:.1f}s"
        case "alert_suppressed":
            return ", ".join(record.reasons)


def _unlisted(record: MonitorsMatched) -> str:
    """Why a monitor is not in the hits of a lookup, which hold only a few below min_score."""
    if record.hits and record.hits[-1][1] < record.min_score:
        lowest = record.hits[-1][1]
        return f"similarity is at most {lowest:.3f}, below min_score {record.min_score}"
    return f"not among the top {record.top_k} monitors for this change"
