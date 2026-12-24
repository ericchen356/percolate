"""Builds the components, wires both paths and replays recorded pages on a simulated clock."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from percolate import fakes, ids, ledger
from percolate.clock import FixedStopwatch, LiveStopwatch, SimClock
from percolate.config import ROOT, Config
from percolate.decide import DecisionStage
from percolate.gate import RelevanceGate
from percolate.judge.cache import ModelCalls
from percolate.judge.judge import LlmJudge
from percolate.monitors.state import SqliteSentState
from percolate.pull.cron import CronScheduler, PullSearcher
from percolate.pull.doc_index import HybridDocIndex
from percolate.push.embed import E5Embedder
from percolate.push.pipeline import PushMatcher
from percolate.stream.diff import BlockDiffer
from percolate.stream.ingest import IngestedEvent, Ingestor
from percolate.types import (
    Alert,
    Calibrator,
    ChangeEvent,
    Differ,
    DocHit,
    DocIndex,
    Embedder,
    Judge,
    JudgeRequest,
    Monitor,
    MonitorIndex,
    PageVersion,
    PathName,
    Reranker,
    ScheduledRun,
    SentState,
    Stopwatch,
    StoryClusterer,
    Vectors,
    Verdict,
)

ALL_PATHS: tuple[PathName, ...] = ("push", "pull", "pull_gated")
BUILT = {
    "differ",
    "embedder",
    "sent_state",
    "doc_index",
    "judge",
}  # stages that have a real implementation


@dataclass(frozen=True)
class Components:
    """One path's own set of stages. Paths never share an instance."""

    differ: Differ
    embedder: Embedder
    monitor_index: MonitorIndex
    reranker: Reranker
    calibrator: Calibrator
    story_clusterer: StoryClusterer
    sent_state: SentState
    doc_index: DocIndex
    judge: Judge


def build_stopwatch(config: Config) -> Stopwatch:
    if config.latency.stopwatch == "fixed":
        return FixedStopwatch(config.latency.fixed_s)
    return LiveStopwatch()


def build_model_calls(config: Config, stopwatch: Stopwatch, purpose: str = "judge") -> ModelCalls:
    """The cached API client of one run. All paths share it, so the spending limit holds for
    the whole run. Its cache cannot make paths differ: it only repeats answers."""
    return ModelCalls(
        ROOT / config.paths.cache / purpose,
        config.prices.judge_per_mtok,
        max_spend_usd=config.judge.max_spend_usd,
        max_retries=config.judge.max_retries,
        stopwatch=stopwatch,
    )


def build_components(
    config: Config, stopwatch: Stopwatch, calls: ModelCalls | None = None
) -> Components:
    kinds = config.components
    real = {name for name, kind in kinds.model_dump().items() if kind == "real"}
    if missing := sorted(real - BUILT):
        raise NotImplementedError(f"no real implementation yet for: {', '.join(missing)}")
    stories = config.stories
    return Components(
        differ=BlockDiffer(config.diff) if kinds.differ == "real" else fakes.FakeDiffer(),
        embedder=(
            _embedder(config) if kinds.embedder == "real" else fakes.FakeEmbedder(config.embed.dim)
        ),
        monitor_index=fakes.FakeMonitorIndex(),
        reranker=fakes.FakeReranker(),
        calibrator=fakes.FakeCalibrator(),
        story_clusterer=fakes.FakeStoryClusterer(
            stories.window_hours, stories.near_copy_similarity, stories.cluster_similarity
        ),
        sent_state=(
            SqliteSentState(config.state.ttl_days)
            if kinds.sent_state == "real"
            else fakes.FakeSentState(config.state.ttl_days)
        ),
        doc_index=(
            HybridDocIndex(config.pull) if kinds.doc_index == "real" else fakes.FakeDocIndex()
        ),
        judge=(
            LlmJudge(config.judge, calls or build_model_calls(config, stopwatch))
            if kinds.judge == "real"
            else fakes.FakeJudge(config, stopwatch)
        ),
    )


def _embedder(config: Config) -> Embedder:
    embedder = E5Embedder(config.embed)
    embedder.load()
    return embedder


@dataclass(frozen=True)
class RunResult:
    alerts: list[Alert]
    records: list[ledger.LedgerRecord]
    summary: dict[str, Any]


def replay(
    pages: Sequence[PageVersion],
    monitors: Sequence[Monitor],
    config: Config,
    paths: Sequence[PathName] = ALL_PATHS,
) -> RunResult:
    if not pages:
        raise ValueError("nothing to replay: no page versions")
    pages = sorted(pages, key=lambda page: page.time_seen)
    late = [m.monitor_id for m in monitors if m.created_at > pages[0].time_seen]
    if late:
        raise ValueError(f"monitors created after the replay starts: {', '.join(late)}")

    repeated = [m for m, n in Counter(m.monitor_id for m in monitors).items() if n > 1]
    if repeated:
        raise ValueError(f"monitor IDs used more than once: {', '.join(repeated)}")
    stuck = [
        m.monitor_id for m in monitors if m.schedule is not None and m.schedule <= timedelta(0)
    ]
    if stuck:
        raise ValueError(f"schedules must be positive: {', '.join(stuck)}")

    alerts: list[Alert] = []
    records: list[ledger.LedgerRecord] = []
    calls = build_model_calls(config, build_stopwatch(config))
    with LiveStopwatch().measure() as wall:
        for path in paths:
            sent, written = _replay_path(path, pages, monitors, config, calls)
            alerts += sent
            records += written
    summary = {
        "config_hash": ids.config_hash(config.model_dump(mode="json")),
        "components": config.components.model_dump(),
        "window": [pages[0].time_seen.isoformat(), pages[-1].time_seen.isoformat()],
        "monitors": len(monitors),
        "wall_s": round(wall.seconds, 3),
        "model_calls": {
            "live": calls.live,
            "cached": calls.cached,
            "spent_usd": round(calls.spent_usd, 4),
        },
        "paths": {path: summarize(path, alerts, records) for path in paths},
    }
    return RunResult(alerts, records, summary)


def ingest_all(
    pages: Sequence[PageVersion], config: Config, parts: Components
) -> list[IngestedEvent]:
    """The change events of these pages, for commands that run one stage alone."""
    ingestor = Ingestor(
        "pull",
        config,
        parts.differ,
        parts.embedder,
        parts.story_clusterer,
        parts.sent_state,
        build_stopwatch(config),
        ledger.MemoryLedger(),
    )
    ordered = sorted(pages, key=lambda page: page.time_seen)
    return [item for page in ordered if (item := ingestor.ingest(page))]


def search(
    pages: Sequence[PageVersion], config: Config, texts: Sequence[str], at: datetime | None, k: int
) -> list[tuple[DocHit, ChangeEvent]]:
    """What pull's document search returns for one monitor (query first, then its examples)."""
    parts = build_components(config, build_stopwatch(config))
    until = at or max(page.time_seen for page in pages)
    events: dict[str, ChangeEvent] = {}
    for item in ingest_all([p for p in pages if p.time_seen <= until], config, parts):
        events[item.event.event_id] = item.event
        parts.doc_index.add(item.event, item.vectors)
    vectors = parts.embedder.embed(texts, "query")
    since = until - timedelta(hours=config.pull.min_lookback_hours)
    hits = parts.doc_index.search(texts[0], vectors, since, until, k)
    return [(hit, events[hit.event_id]) for hit in hits]


def judge(
    pages: Sequence[PageVersion],
    config: Config,
    monitor: Monitor,
    event_id: str,
    sent_facts: tuple[str, ...],
) -> Verdict | None:
    """The judge's verdict on one change. None if the page version was dropped at ingest."""
    stage, events = judge_and_events(pages, config)
    if event_id not in events:
        return None
    item = events[event_id]
    request = JudgeRequest(
        event=item.event, monitor=monitor, story_id=item.story.story_id, sent_facts=sent_facts
    )
    return stage.judge([request])[0]


def judge_and_events(
    pages: Sequence[PageVersion], config: Config
) -> tuple[Judge, dict[str, IngestedEvent]]:
    """The judge and all change events, without loading the embedding model."""
    fast = config.components.model_copy(update={"embedder": "fake", "doc_index": "fake"})
    config = config.model_copy(update={"components": fast})
    parts = build_components(config, build_stopwatch(config))
    items = ingest_all(pages, config, parts)
    return parts.judge, {item.event.event_id: item for item in items}


def summarize(
    path: PathName, alerts: Sequence[Alert], records: Sequence[ledger.LedgerRecord]
) -> dict[str, Any]:
    mine = [r for r in records if r.path == path]
    return {
        "events_ingested": sum(r.type == "event_ingested" for r in mine),
        "events_dropped": sum(r.type == "event_dropped" for r in mine),
        "alerts": sum(a.path == path for a in alerts),
        "ops": ledger.count_ops(mine, charged=True),
        "ops_after_window": ledger.count_ops(mine, charged=False),
    }


def _replay_path(
    path: PathName,
    pages: Sequence[PageVersion],
    monitors: Sequence[Monitor],
    config: Config,
    calls: ModelCalls,
) -> tuple[list[Alert], list[ledger.LedgerRecord]]:
    start, end = pages[0].time_seen, pages[-1].time_seen
    log = ledger.MemoryLedger()
    stopwatch = build_stopwatch(config)
    parts = build_components(config, stopwatch, calls)
    log.write(
        ledger.RunStarted(
            path=path,
            at=start,
            config_hash=ids.config_hash(config.model_dump(mode="json")),
            judge_config_hash=parts.judge.config_hash,
            components=config.components.model_dump(),
            window_start=start,
            window_end=end,
        )
    )
    vectors: dict[str, Vectors] = {}
    for monitor in monitors:
        texts = [monitor.query, *monitor.examples]
        vectors[monitor.monitor_id] = parts.embedder.embed(texts, "query")
        log.write(
            ledger.MonitorRouted(
                path=path,
                at=start,
                monitor_id=monitor.monitor_id,
                query=monitor.query,
                mtype=monitor.mtype,
                route="push" if path == "push" and monitor.mtype == "push" else "pull",
                ops={ledger.EMBED_MONITOR: len(texts)},
            )
        )

    events: dict[str, IngestedEvent] = {}
    ingestor = Ingestor(
        path,
        config,
        parts.differ,
        parts.embedder,
        parts.story_clusterer,
        parts.sent_state,
        stopwatch,
        log,
    )
    by_id = {m.monitor_id: m for m in monitors}
    stage = DecisionStage(path, by_id, events, parts.sent_state, parts.judge, log)
    gate = RelevanceGate(path, config.rerank.tau, parts.reranker, parts.calibrator, stopwatch, log)
    clock = SimClock(start)
    alerts: list[Alert] = []

    if path == "push":
        # Monitors routed to pull are logged but not run here; the router arrives in M3.
        matcher = PushMatcher(config, parts.monitor_index, gate, stopwatch, log)
        matcher.add_monitors([(m, vectors[m.monitor_id]) for m in monitors if m.mtype == "push"])
        for page in pages:
            clock.advance_to(page.time_seen)
            if item := ingestor.ingest(page):
                events[item.event.event_id] = item
                candidates, lead_s = matcher.match(item)
                alerts += stage.decide(candidates, at=clock.now(), lead_s=lead_s)
        return alerts, log.records

    searcher = PullSearcher(
        path,
        config,
        {m.monitor_id: (m, vectors[m.monitor_id]) for m in monitors},
        events,
        parts.doc_index,
        gate if path == "pull_gated" else None,
        stopwatch,
        log,
    )
    interval = timedelta(minutes=config.pull.interval_minutes)
    runs = CronScheduler(interval, config.seed).runs(monitors, start, end)
    for item in _in_time_order(pages, runs):
        if isinstance(item, PageVersion):
            clock.advance_to(item.time_seen)
            if ingested := ingestor.ingest(item):
                events[ingested.event.event_id] = ingested
                parts.doc_index.add(ingested.event, ingested.vectors)
        else:
            clock.advance_to(item.at)
            charged = item.at <= end
            candidates, lead_s = searcher.search(item, charged=charged)
            alerts += stage.decide(candidates, at=clock.now(), lead_s=lead_s, charged=charged)
    return alerts, log.records


def _in_time_order(pages: Sequence[PageVersion], runs: Any) -> list[PageVersion | ScheduledRun]:
    """Pages before runs at equal times, so a page is searchable from its time_seen."""
    timeline = [(page.time_seen, 0, page) for page in pages]
    timeline += [(run.at, 1, run) for run in runs]
    return [item for _, _, item in sorted(timeline, key=lambda entry: entry[:2])]
