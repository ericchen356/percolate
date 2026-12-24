"""Deterministic stand-ins for every stage, built on word overlap.

They exercise the plumbing: a real model decides what is relevant, a fake only decides
something repeatable. No result from a fake says anything about push against pull.
"""

import difflib
import re
from array import array
from collections import defaultdict
from collections.abc import Collection, Hashable, Sequence
from datetime import datetime, timedelta
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from percolate import ids
from percolate.config import Config
from percolate.types import (
    ChangeEvent,
    DocHit,
    JudgeRequest,
    Lap,
    ModelUsage,
    MonitorHit,
    SentRecord,
    Stopwatch,
    StoryAssignment,
    Vectors,
    Verdict,
)

_STOPWORDS = frozenset(
    "a an and any are as at be by for from has have in into is it its new of on or that the "
    "their this to was were what when which who will with".split()
)


def words(text: str) -> list[str]:
    """Lower-case content words, with plural and possessive endings removed."""
    found = re.findall(r"[$£€]?\d[\d.,]*\d|[$£€]?\d|[a-z]+", text.lower().replace("’", "'"))
    kept = [w for w in found if w not in _STOPWORDS and (len(w) > 1 or not w.isalpha())]
    return [w[:-1] if len(w) > 3 and w.endswith("s") and w[-2] != "s" else w for w in kept]


def numbers(text: str) -> set[str]:
    return {w for w in words(text) if any(c.isdigit() for c in w)}


def overlap(query: str, text: str) -> float:
    """Share of the query's words that occur in the text."""
    wanted = set(words(query))
    return len(wanted & set(words(text))) / len(wanted) if wanted else 0.0


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


def containment(part: set, whole: set) -> float:
    return len(part & whole) / len(part) if part else 0.0


class FakeDiffer:
    """Keeps paragraphs that are new. Drops a paragraph whose only change is a typo fix.

    A changed number is never treated as a typo.
    """

    def __init__(self, typo_similarity: float = 0.75) -> None:
        self._typo_similarity = typo_similarity

    def diff(self, old: str | None, new: str) -> str | None:
        new_blocks = [b.strip() for b in new.split("\n") if b.strip()]
        old_blocks = [b.strip() for b in (old or "").split("\n") if b.strip()]
        kept = [
            block
            for block in new_blocks
            if block not in old_blocks and not any(self._is_typo_fix(o, block) for o in old_blocks)
        ]
        return "\n".join(kept) or None

    def _is_typo_fix(self, old: str, new: str) -> bool:
        a, b = old.split(), new.split()
        if len(a) != len(b):
            return False
        changed = [(x, y) for x, y in zip(a, b, strict=True) if x != y]
        return all(
            not re.search(r"\d", x + y)
            and difflib.SequenceMatcher(None, x, y).ratio() >= self._typo_similarity
            for x, y in changed
        )


class FakeEmbedder:
    def __init__(self, dim: int) -> None:
        self._dim = dim

    def embed(
        self, texts: Sequence[str], kind: Literal["query", "passage"], lap: Lap | None = None
    ) -> Vectors:
        matrix = np.zeros((len(texts), self._dim), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in words(text):
                matrix[row, ids.stable_bucket(word, self._dim, "embed")] += 1.0
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        return (matrix / np.where(norms == 0, 1, norms)).astype(np.float32)


class FakeMonitorIndex:
    def __init__(self) -> None:
        self._vectors: dict[str, Vectors] = {}

    def add(self, monitor_id: str, vectors: Vectors) -> None:
        self._vectors[monitor_id] = vectors

    def remove(self, monitor_id: str) -> None:
        del self._vectors[monitor_id]

    def search(self, vectors: Vectors, k: int) -> list[MonitorHit]:
        hits = [MonitorHit(m, float((vectors @ v.T).max())) for m, v in self._vectors.items()]
        return sorted(hits, key=lambda h: (-h.score, h.monitor_id))[:k]


class FakeReranker:
    def score(self, pairs: Sequence[tuple[str, str]], lap: Lap | None = None) -> list[float]:
        return [overlap(query, text) for query, text in pairs]


class FakeCalibrator:
    fit_hash: str | None = None

    def predict(self, scores: Sequence[float]) -> list[float]:
        return [min(max(s, 0.0), 1.0) for s in scores]


class _Overlap:
    """How many items a set shares with each earlier set, without comparing them one by one."""

    def __init__(self) -> None:
        self._holders: dict[Hashable, array[int]] = {}
        self._sizes: array[int] = array("q")

    def shared(self, items: set) -> NDArray[np.int64]:
        rows = [np.array(self._holders[x], dtype=np.int64) for x in items if x in self._holders]
        return np.bincount(np.concatenate(rows or [_NONE]), minlength=len(self._sizes))

    def jaccard(self, items: set) -> NDArray[np.float64]:
        shared = self.shared(items)
        return shared / np.maximum(len(items) + np.array(self._sizes) - shared, 1)

    def add(self, items: set) -> None:
        for item in items:
            self._holders.setdefault(item, array("q")).append(len(self._sizes))
        self._sizes.append(len(items))


_NONE = np.empty(0, dtype=np.int64)


class FakeStoryClusterer:
    """Near-copies share almost all three-word sequences and every number."""

    def __init__(self, window_hours: float, near_copy: float, cluster: float) -> None:
        self._window = timedelta(hours=window_hours)
        self._near_copy = near_copy
        self._cluster = cluster
        self._members: list[tuple[ChangeEvent, StoryAssignment, set[str]]] = []
        self._pages: dict[str, list[int]] = defaultdict(list)  # members of each URL
        self._bags, self._shingles = _Overlap(), _Overlap()

    def assign(self, event: ChangeEvent, vectors: Vectors) -> StoryAssignment:
        text = f"{event.title} {event.new_text}"
        tokens = words(text)
        bag, shingles = set(tokens), set(zip(tokens, tokens[1:], tokens[2:], strict=False))
        figures = numbers(text)
        found = self._find(event, bag, shingles, figures) or StoryAssignment(
            story_id=ids.story_id(event.event_id),
            tier="new",
            similarity=0.0,
            copy_group=event.event_id,
        )
        self._pages[event.url].append(len(self._members))
        self._members.append((event, found, figures))
        self._bags.add(bag)
        self._shingles.add(shingles)
        return found

    def _find(
        self, event: ChangeEvent, bag: set, shingles: set, figures: set[str]
    ) -> StoryAssignment | None:
        if not self._members:
            return None

        def recent(row: int) -> bool:
            return event.time_seen - self._members[row][0].time_seen <= self._window

        copies = self._shingles.jaccard(shingles)
        for row in np.flatnonzero(copies >= self._near_copy).tolist():
            _, assigned, other_figures = self._members[row]
            if recent(row) and figures == other_figures:
                update = {"tier": "near_copy", "similarity": float(copies[row])}
                return assigned.model_copy(update=update)
        similarity = self._bags.jaccard(bag)
        if event.is_update and bag:
            # An edit carries only its changed paragraph, so against its own page the
            # question is whether that paragraph belongs, not whether the texts are alike.
            own = self._pages[event.url]
            similarity[own] = self._bags.shared(bag)[own] / len(bag)
        rows = [r for r in np.flatnonzero(similarity >= self._cluster).tolist() if recent(r)]
        if not rows:
            return None
        best = max(rows, key=lambda row: (similarity[row], -row))  # the earliest of equals
        return StoryAssignment(
            story_id=self._members[best][1].story_id,
            tier="cluster",
            similarity=float(similarity[best]),
            copy_group=event.event_id,
        )


class FakeSentState:
    def __init__(self, ttl_days: float) -> None:
        self._ttl = timedelta(days=ttl_days)
        self._events: set[str] = set()
        self._judged: set[tuple[str, str, str]] = set()
        self._sent: dict[str, SentRecord] = {}

    def mark_event(self, event_id: str) -> bool:
        is_new = event_id not in self._events
        self._events.add(event_id)
        return is_new

    def sent_facts(self, monitor_id: str, story_id: str, at: datetime) -> tuple[str, ...]:
        return tuple(
            fact
            for record in self._sent.values()
            if (record.monitor_id, record.story_id) == (monitor_id, story_id)
            and at - record.sent_at <= self._ttl
            for fact in record.facts
        )

    def was_judged(self, monitor_id: str, story_id: str, copy_group: str) -> bool:
        return (monitor_id, story_id, copy_group) in self._judged

    def mark_judged(self, monitor_id: str, story_id: str, copy_group: str) -> None:
        self._judged.add((monitor_id, story_id, copy_group))

    def record_sent(self, record: SentRecord) -> bool:
        if record.alert_id in self._sent:
            return False
        self._sent[record.alert_id] = record
        return True


class FakeJudge:
    """Relevant = enough shared words. New = first alert for the story, or an unseen number."""

    def __init__(self, config: Config, stopwatch: Stopwatch, relevant_overlap: float = 0.5) -> None:
        self._config = config.judge
        self._stopwatch = stopwatch
        self._relevant_overlap = relevant_overlap

    @property
    def config_hash(self) -> str:
        return ids.config_hash({**self._config.model_dump(mode="json"), "component": "fake"})

    def judge(self, requests: Sequence[JudgeRequest]) -> list[Verdict]:
        return [self._judge_one(request) for request in requests]

    def _judge_one(self, request: JudgeRequest) -> Verdict:
        payload = request.payload()
        with self._stopwatch.measure() as lap:
            text = f"{payload['title']} {payload['text']}"
            confidence = overlap(payload["query"], text)
            sent_facts = payload["sent_facts"]
            fresh = numbers(text) - {n for fact in sent_facts for n in numbers(fact)}
            facts = sorted(fresh) if sent_facts else [payload["title"], *sorted(fresh)]
            published = payload["published"]
            age = (
                datetime.fromisoformat(payload["time_seen"]) - datetime.fromisoformat(published)
                if published and not payload["is_update"]
                else timedelta(0)
            )
        return Verdict(
            event_id=request.event.event_id,
            story_id=request.story_id,
            monitor_id=request.monitor.monitor_id,
            status="ok",
            relevant=confidence >= self._relevant_overlap,
            legitimate="sponsored" not in text.lower(),
            new_info=bool(facts),
            timely=age <= timedelta(days=self._config.timely_days),
            confidence=confidence,
            facts=tuple(facts),
            reason=f"fake: {confidence:.0%} of the query's words",
            model=self._config.model,
            usage=(
                ModelUsage(
                    model=self._config.model,
                    input_tokens=len(str(payload)) // 4,
                    output_tokens=len(" ".join(facts)) // 4 + 1,
                ),
            ),
            cache_key=ids.cache_key({**self._config.model_dump(mode="json"), "input": payload}),
            cache_hit=False,
            duration_s=lap.seconds,
            duration_source=lap.source,
        )


class FakeDocIndex:
    """Exact search over all indexed changes: vector similarity plus word overlap."""

    def __init__(self) -> None:
        self._docs: list[tuple[ChangeEvent, Vectors, set[str]]] = []

    def add(self, event: ChangeEvent, vectors: Vectors) -> None:
        self._docs.append((event, vectors, set(words(f"{event.title} {event.new_text}"))))

    def search(
        self,
        texts: Sequence[str],
        vectors: Vectors,
        since: datetime,
        until: datetime,
        k: int,
        exclude: Collection[str] = (),
    ) -> list[DocHit]:
        wanted = set(words(texts[0]))
        hits = []
        for event, passages, bag in self._docs:
            if since <= event.time_seen <= until and event.event_id not in exclude:
                dense = float((passages @ vectors.T).max())
                hits.append(DocHit(event.event_id, dense + len(wanted & bag) / len(wanted)))
        return sorted(hits, key=lambda h: (-h.score, h.event_id))[:k]
