"""The decision log. One record type per kind of decision, one JSON line per record.

Costs and latencies are computed from these records alone, so every stage that does billable
work must report it in `ops`.
"""

from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter

from percolate.types import DurationSource, MonitorType, PathName, Record, UtcDatetime, Verdict

# Operation names used in `ops`. Judge tokens are counted per model as judge_in:<model> and
# judge_out:<model>.
SEARCH = "search"
EMBED_PASSAGE = "embed_passage"
INDEX_PASSAGE = "index_passage"  # building pull's document index; reported, not charged
EMBED_MONITOR = "embed_monitor"  # one-off setup; reported, not charged
ANN_LOOKUP = "ann_lookup"
CE_PAIR = "ce_pair"
JUDGE_CALL = "judge_call"
JUDGE_IN = "judge_in:"
JUDGE_OUT = "judge_out:"


class Base(Record):
    path: PathName
    at: UtcDatetime  # simulated time of the decision
    duration_s: float = 0.0
    duration_source: DurationSource | None = None
    ops: dict[str, int] = {}
    charged: bool = True  # False for pull runs after the event window (D-016)
    event_id: str | None = None
    story_id: str | None = None
    monitor_id: str | None = None
    alert_id: str | None = None


class RunStarted(Base):
    type: Literal["run_started"] = "run_started"
    config_hash: str
    judge_config_hash: str
    components: dict[str, str]
    window_start: UtcDatetime
    window_end: UtcDatetime


class MonitorRouted(Base):
    type: Literal["monitor_routed"] = "monitor_routed"
    query: str
    mtype: MonitorType
    route: Literal["push", "pull"]


class EventIngested(Base):
    type: Literal["event_ingested"] = "event_ingested"
    url: str
    title: str
    is_update: bool
    source_delay_s: float | None


class EventDropped(Base):
    type: Literal["event_dropped"] = "event_dropped"
    url: str
    reason: Literal["duplicate", "no_new_text"]


class StoryAssigned(Base):
    type: Literal["story_assigned"] = "story_assigned"
    tier: Literal["new", "near_copy", "cluster"]
    similarity: float
    copy_group: str


class MonitorsMatched(Base):
    type: Literal["monitors_matched"] = "monitors_matched"
    hits: tuple[tuple[str, float], ...]  # the whole top k; those below min_score go no further
    top_k: int
    min_score: float


class SearchRun(Base):
    type: Literal["search_run"] = "search_run"
    since: UtcDatetime
    k: int
    new_hits: tuple[tuple[str, float], ...]  # in rank order, without pages already seen
    already_seen: int
    below_min_score: tuple[str, ...] = ()  # pull_gated only: new hits cut before the gate


class CandidateScored(Base):
    type: Literal["candidate_scored"] = "candidate_scored"
    ce_score: float
    p_relevant: float
    tau: float
    passed: bool


class JudgeSkipped(Base):
    type: Literal["judge_skipped"] = "judge_skipped"
    reason: Literal["near_copy", "over_cap"]  # over the per-run cap: left for a later run
    copy_group: str


class Judged(Base):
    type: Literal["judged"] = "judged"
    judge_config_hash: str
    verdict: Verdict


class AlertSent(Base):
    type: Literal["alert_sent"] = "alert_sent"
    latency_s: float  # alert time - event time


class AlertSuppressed(Base):
    type: Literal["alert_suppressed"] = "alert_suppressed"
    reasons: tuple[str, ...]  # failed judge checks, or "already_sent"


LedgerRecord = Annotated[
    RunStarted
    | MonitorRouted
    | EventIngested
    | EventDropped
    | StoryAssigned
    | MonitorsMatched
    | SearchRun
    | CandidateScored
    | JudgeSkipped
    | Judged
    | AlertSent
    | AlertSuppressed,
    Field(discriminator="type"),
]
_ADAPTER: TypeAdapter[LedgerRecord] = TypeAdapter(LedgerRecord)


class MemoryLedger:
    def __init__(self) -> None:
        self.records: list[LedgerRecord] = []

    def write(self, record: LedgerRecord) -> None:
        self.records.append(record)


def dump(records: Iterable[Record], path: Path) -> None:
    path.write_text(
        "".join(record.model_dump_json() + "\n" for record in records),
        encoding="utf-8",
        newline="\n",
    )


def read_lines(path: Path) -> list[str]:
    """The lines of a JSONL file. `str.splitlines` would also split inside a string that
    contains U+2028 or U+0085, which web pages do."""
    return [line for line in path.read_text(encoding="utf-8").split("\n") if line]


def load(path: Path) -> list[LedgerRecord]:
    return [_ADAPTER.validate_json(line) for line in read_lines(path)]


def count_ops(records: Iterable[LedgerRecord], *, charged: bool | None = None) -> dict[str, int]:
    total: Counter[str] = Counter()
    for record in records:
        if charged is None or record.charged == charged:
            total.update(record.ops)
    return dict(sorted(total.items()))
