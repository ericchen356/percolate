"""The back half that both paths share: candidates -> near-copy skip -> judge -> alert (D-012).

Everything here depends only on the candidates and simulated time, so push and pull can only
differ in what triggers them and in how they find candidates.
"""

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta

from percolate import ids, ledger
from percolate.stream.ingest import IngestedEvent
from percolate.types import (
    Alert,
    Candidate,
    Judge,
    JudgeRequest,
    Ledger,
    Monitor,
    PathName,
    SentRecord,
    SentState,
    Verdict,
)


class DecisionStage:
    def __init__(
        self,
        path: PathName,
        monitors: Mapping[str, Monitor],
        events: Mapping[str, IngestedEvent],
        state: SentState,
        judge: Judge,
        log: Ledger,
    ) -> None:
        self._path: PathName = path
        self._monitors = monitors
        self._events = events
        self._state = state
        self._judge = judge
        self._log = log

    def decide(
        self, candidates: Sequence[Candidate], *, at: datetime, lead_s: float, charged: bool = True
    ) -> list[Alert]:
        """Judge the candidates and return the alerts sent.

        `at` is when the path acted and `lead_s` how long its candidate step took. Changes in
        the same story for the same monitor are judged one after another, oldest first, because
        each alert changes the facts already sent. Everything else is judged in parallel.
        """
        lanes: dict[tuple[str, str], list[IngestedEvent]] = defaultdict(list)
        for candidate in candidates:
            item = self._events[candidate.event_id]
            lanes[candidate.monitor_id, item.story.story_id].append(item)
        for lane in lanes.values():
            lane.sort(key=lambda i: (i.event.time_seen, i.event.event_id), reverse=True)

        waited = dict.fromkeys(lanes, lead_s)
        alerts = []
        while lanes:
            batch: list[tuple[tuple[str, str], IngestedEvent]] = []
            for key in list(lanes):
                item = self._next_to_judge(key, lanes[key], at, charged)
                if item is None:
                    del lanes[key]
                else:
                    batch.append((key, item))
            if not batch:
                break
            requests = [
                JudgeRequest(
                    event=item.event,
                    monitor=self._monitors[monitor_id],
                    story_id=story_id,
                    sent_facts=self._state.sent_facts(monitor_id, story_id, at),
                )
                for (monitor_id, story_id), item in batch
            ]
            for (key, item), verdict in zip(batch, self._judge.judge(requests), strict=True):
                waited[key] += verdict.duration_s
                self._log_verdict(verdict, at, charged)
                if verdict.status == "ok":
                    self._state.mark_judged(*key, item.story.copy_group)
                if alert := self._act(item, verdict, at, waited[key], charged):
                    alerts.append(alert)
        return alerts

    def _next_to_judge(
        self, key: tuple[str, str], lane: list[IngestedEvent], at: datetime, charged: bool
    ) -> IngestedEvent | None:
        monitor_id, story_id = key
        while lane:
            item = lane.pop()
            if not self._state.was_judged(monitor_id, story_id, item.story.copy_group):
                return item
            self._log.write(
                ledger.JudgeSkipped(
                    path=self._path,
                    at=at,
                    event_id=item.event.event_id,
                    story_id=story_id,
                    monitor_id=monitor_id,
                    reason="near_copy",
                    copy_group=item.story.copy_group,
                    charged=charged,
                )
            )
        return None

    def _log_verdict(self, verdict: Verdict, at: datetime, charged: bool) -> None:
        # Cache hits are charged too: a cache is a development saving, not a saving of the path.
        ops = Counter({ledger.JUDGE_CALL: 1})
        for usage in verdict.usage:
            ops[ledger.JUDGE_IN + usage.model] += usage.input_tokens
            ops[ledger.JUDGE_OUT + usage.model] += usage.output_tokens
        self._log.write(
            ledger.Judged(
                path=self._path,
                at=at,
                event_id=verdict.event_id,
                story_id=verdict.story_id,
                monitor_id=verdict.monitor_id,
                judge_config_hash=self._judge.config_hash,
                verdict=verdict,
                ops=ops,
                charged=charged,
                duration_s=verdict.duration_s,
                duration_source=verdict.duration_source,
            )
        )

    def _act(
        self, item: IngestedEvent, verdict: Verdict, at: datetime, elapsed_s: float, charged: bool
    ) -> Alert | None:
        event = item.event
        facts = verdict.facts or (event.title,)
        digest = ids.facts_digest(facts)
        alert_id = ids.alert_id(verdict.monitor_id, verdict.story_id, digest)
        key = {
            "path": self._path,
            "at": at,
            "event_id": event.event_id,
            "story_id": verdict.story_id,
            "monitor_id": verdict.monitor_id,
            "charged": charged,
        }
        reasons = verdict.failed_checks
        if not reasons:
            sent = SentRecord(
                alert_id=alert_id,
                monitor_id=verdict.monitor_id,
                story_id=verdict.story_id,
                facts=facts,
                facts_digest=digest,
                sent_at=at,
            )
            if not self._state.record_sent(sent):
                reasons = ["already_sent"]
        if reasons:
            self._log.write(ledger.AlertSuppressed(**key, reasons=tuple(reasons)))
            return None
        alert = Alert(
            alert_id=alert_id,
            monitor_id=verdict.monitor_id,
            story_id=verdict.story_id,
            path=self._path,
            event_time=event.time_seen,
            alert_time=at + timedelta(seconds=elapsed_s),
            source_event_ids=(event.event_id,),
            sources=(event.url,),
            facts=facts,
            summary=event.title,
        )
        latency = (alert.alert_time - alert.event_time).total_seconds()
        self._log.write(ledger.AlertSent(**key, alert_id=alert_id, latency_s=latency))
        return alert
