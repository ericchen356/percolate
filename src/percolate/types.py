"""Shared contracts: the data types and one Protocol per stage.

Only the main session edits this file (docs/AGENT_WORKFLOW.md §4). Stages are synchronous and
take batches; asyncio belongs to the live pipeline.
"""

from collections.abc import Collection, Iterator, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal, NamedTuple, Protocol

import numpy as np
from numpy.typing import NDArray
from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict

UtcDatetime = Annotated[AwareDatetime, AfterValidator(lambda d: d.astimezone(UTC))]
Vectors = NDArray[np.float32]  # one L2-normalised row per text

PathName = Literal["push", "pull", "pull_gated"]
MonitorType = Literal["push", "aggregate", "negative", "broad"]
DurationSource = Literal["live", "replayed", "fixed"]


class Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# --- Data ---------------------------------------------------------------------------------


class PageVersion(Record):
    """One observation of a page by the crawler. The diff step turns it into a ChangeEvent."""

    url: str
    source: str
    time_seen: UtcDatetime
    published: UtcDatetime | None
    title: str
    text: str
    key: str | None = None  # short name that fixture labels use


class ChangeEvent(Record):
    event_id: str
    url: str
    source: str
    time_seen: UtcDatetime
    published: UtcDatetime | None
    title: str
    new_text: str  # the diff for an edit, the full main text for a new page
    old_hash: str | None
    new_hash: str
    is_update: bool


class Monitor(Record):
    monitor_id: str
    query: str
    examples: tuple[str, ...]
    mtype: MonitorType
    schedule: timedelta | None = None  # overrides pull.interval
    webhook: str | None = None
    created_at: UtcDatetime


class StoryAssignment(Record):
    story_id: str
    tier: Literal["new", "near_copy", "same_page", "cluster"]
    similarity: float
    copy_group: str  # first event of this near-copy group


class Candidate(Record):
    """A (change, monitor) pair that a path sends to the shared decision stage."""

    event_id: str
    monitor_id: str
    path: PathName
    rank: int | None = None  # position in the pull search results
    similarity: float | None = None  # best pair of page vector and monitor vector
    score: float | None = None  # raw score of the gate, before calibration
    p_relevant: float | None = None


class JudgeRequest(Record):
    event: ChangeEvent
    monitor: Monitor
    story_id: str
    sent_facts: tuple[str, ...]

    def payload(self) -> dict[str, Any]:
        """Everything the judge may look at. It is also the cache input (D-010).

        `time_seen` stands in for "now" on both paths, so they send the same input (D-016). For
        an edit, `published` is the date of the original page and says nothing about the edit's
        age, so `is_update` tells the judge to go by `time_seen`.
        """
        return {
            "query": self.monitor.query,
            "url": self.event.url,
            "title": self.event.title,
            "text": self.event.new_text,
            "time_seen": self.event.time_seen.isoformat(),
            "published": self.event.published.isoformat() if self.event.published else None,
            "is_update": self.event.is_update,
            "sent_facts": sorted(self.sent_facts),
        }


class ModelUsage(Record):
    model: str
    input_tokens: int
    output_tokens: int


class Verdict(Record):
    event_id: str
    story_id: str
    monitor_id: str
    status: Literal["ok", "parse_error", "refused"]
    relevant: bool
    legitimate: bool
    new_info: bool
    timely: bool
    confidence: float
    facts: tuple[str, ...]
    reason: str
    model: str
    usage: tuple[ModelUsage, ...]  # one entry per model called, so escalation is priced
    cache_key: str
    cache_hit: bool
    duration_s: float  # of the original call, also on a cache hit (D-008)
    duration_source: DurationSource

    @property
    def failed_checks(self) -> list[str]:
        if self.status != "ok":
            return [self.status]
        checks = ("relevant", "legitimate", "new_info", "timely")
        return [name for name in checks if not getattr(self, name)]


class SentRecord(Record):
    alert_id: str
    monitor_id: str
    story_id: str
    facts: tuple[str, ...]
    facts_digest: str
    sent_at: UtcDatetime


class Alert(Record):
    alert_id: str
    monitor_id: str
    story_id: str
    path: PathName
    event_time: UtcDatetime  # when the earliest cited change was seen
    alert_time: UtcDatetime  # decision time + measured stage durations
    source_event_ids: tuple[str, ...]
    sources: tuple[str, ...]
    facts: tuple[str, ...]
    summary: str


class MonitorHit(NamedTuple):
    monitor_id: str
    score: float


class DocHit(NamedTuple):
    event_id: str
    score: float


class ScheduledRun(NamedTuple):
    monitor_id: str
    at: datetime
    is_first: bool
    interval: timedelta


@dataclass
class Lap:
    """Filled in when the measured block ends. A stage that returns a stored result adds the
    duration of the original work to `replayed_s`, or it would look instant (D-028)."""

    source: DurationSource
    seconds: float = 0.0
    replayed_s: float = 0.0


# --- Stages -------------------------------------------------------------------------------


class Clock(Protocol):
    def now(self) -> datetime: ...


class Stopwatch(Protocol):
    def measure(self) -> AbstractContextManager[Lap]: ...


class Differ(Protocol):
    def diff(self, old: str | None, new: str) -> str | None:
        """Return only the new text, or None if nothing meaningful changed."""
        ...


class Embedder(Protocol):
    def embed(
        self, texts: Sequence[str], kind: Literal["query", "passage"], lap: Lap | None = None
    ) -> Vectors: ...


class MonitorIndex(Protocol):
    def add(self, monitor_id: str, vectors: Vectors) -> None: ...
    def remove(self, monitor_id: str) -> None: ...
    def search(self, vectors: Vectors, k: int) -> list[MonitorHit]:
        """Top-k monitors, scored by the best pair of page vector and monitor vector."""
        ...


class Reranker(Protocol):
    def score(self, pairs: Sequence[tuple[str, str]], lap: Lap | None = None) -> list[float]:
        """Score (monitor text, page text) pairs."""
        ...


class Calibrator(Protocol):
    @property
    def fit_hash(self) -> str | None:
        """Names the fitted curve, so that runs with different curves can be told apart."""
        ...

    def predict(self, scores: Sequence[float]) -> list[float]: ...


class StoryClusterer(Protocol):
    def assign(self, event: ChangeEvent, vectors: Vectors) -> StoryAssignment: ...


class SentState(Protocol):
    """What one path has already ingested, judged and sent. Each path has its own instance."""

    def mark_event(self, event_id: str) -> bool:
        """False if this change was already ingested (delivery is at least once)."""
        ...

    def sent_facts(self, monitor_id: str, story_id: str, at: datetime) -> tuple[str, ...]: ...
    def was_judged(self, monitor_id: str, story_id: str, copy_group: str) -> bool: ...
    def mark_judged(self, monitor_id: str, story_id: str, copy_group: str) -> None: ...
    def record_sent(self, record: SentRecord) -> bool:
        """Store a sent alert. False if this alert_id was already sent."""
        ...


class Judge(Protocol):
    @property
    def config_hash(self) -> str: ...
    def judge(self, requests: Sequence[JudgeRequest]) -> list[Verdict]:
        """One verdict per request, in order. Requests in a batch do not affect each other."""
        ...


class DocIndex(Protocol):
    def add(self, event: ChangeEvent, vectors: Vectors) -> None: ...
    def search(
        self,
        texts: Sequence[str],
        vectors: Vectors,
        since: datetime,
        until: datetime,
        k: int,
        exclude: Collection[str] = (),
    ) -> list[DocHit]:
        """Hybrid search with the monitor's query and its example headlines, one row of
        `vectors` per text. Changes in `exclude` take no place in the results (D-024)."""
        ...


class Scheduler(Protocol):
    def runs(
        self, monitors: Sequence[Monitor], start: datetime, end: datetime
    ) -> Iterator[ScheduledRun]: ...


class Ledger(Protocol):
    def write(self, record: Any) -> None: ...
