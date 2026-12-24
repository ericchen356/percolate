"""Deterministic stand-ins for every stage, built on word overlap.

They exercise the plumbing: a real model decides what is relevant, a fake only decides
something repeatable. No result from a fake says anything about push against pull.
"""

import difflib
import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Literal

import numpy as np

from percolate import ids
from percolate.config import Config
from percolate.types import (
    ChangeEvent,
    DocHit,
    JudgeRequest,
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

    def embed(self, texts: Sequence[str], kind: Literal["query", "passage"]) -> Vectors:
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
    def score(self, pairs: Sequence[tuple[str, str]]) -> list[float]:
        return [overlap(query, text) for query, text in pairs]


class FakeCalibrator:
    def predict(self, scores: Sequence[float]) -> list[float]:
        return [min(max(s, 0.0), 1.0) for s in scores]


class FakeStoryClusterer:
    """Near-copies share almost all three-word sequences and every number."""

    def __init__(self, window_hours: float, near_copy: float, cluster: float) -> None:
        self._window = timedelta(hours=window_hours)
        self._near_copy = near_copy
        self._cluster = cluster
        self._members: list[tuple[ChangeEvent, StoryAssignment, set, set, set]] = []

    def assign(self, event: ChangeEvent, vectors: Vectors) -> StoryAssignment:
        text = f"{event.title} {event.new_text}"
        tokens = words(text)
        bag, shingles = set(tokens), set(zip(tokens, tokens[1:], tokens[2:], strict=False))
        figures = numbers(text)
        best: tuple[float, StoryAssignment] | None = None
        for other, assigned, other_bag, other_shingles, other_figures in self._members:
            if event.time_seen - other.time_seen > self._window:
                continue
            copy = jaccard(shingles, other_shingles)
            if copy >= self._near_copy and figures == other_figures:
                found = assigned.model_copy(update={"tier": "near_copy", "similarity": copy})
                return self._remember(event, found, bag, shingles, figures)
            # An edit carries only its changed paragraph, so against its own page the
            # question is whether that paragraph belongs, not whether the texts are alike.
            same_page = event.is_update and event.url == other.url
            similarity = containment(bag, other_bag) if same_page else jaccard(bag, other_bag)
            if similarity >= self._cluster and (best is None or similarity > best[0]):
                best = similarity, assigned
        if best:
            similarity, assigned = best
            found = StoryAssignment(
                story_id=assigned.story_id,
                tier="cluster",
                similarity=similarity,
                copy_group=event.event_id,
            )
        else:
            found = StoryAssignment(
                story_id=ids.story_id(event.event_id),
                tier="new",
                similarity=0.0,
                copy_group=event.event_id,
            )
        return self._remember(event, found, bag, shingles, figures)

    def _remember(self, event: ChangeEvent, a: StoryAssignment, bag: set, sh: set, figures: set):
        self._members.append((event, a, bag, sh, figures))
        return a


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
        self, query: str, vectors: Vectors, since: datetime, until: datetime, k: int
    ) -> list[DocHit]:
        wanted = set(words(query))
        hits = []
        for event, passages, bag in self._docs:
            if since <= event.time_seen <= until:
                dense = float((passages @ vectors.T).max())
                hits.append(DocHit(event.event_id, dense + len(wanted & bag) / len(wanted)))
        return sorted(hits, key=lambda h: (-h.score, h.event_id))[:k]
