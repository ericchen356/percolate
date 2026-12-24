"""The front half that both paths share: page version -> change event -> vectors -> story."""

from dataclasses import dataclass
from datetime import time

from percolate import ids, ledger
from percolate.config import Config
from percolate.types import (
    ChangeEvent,
    Differ,
    Embedder,
    Ledger,
    PageVersion,
    PathName,
    SentState,
    Stopwatch,
    StoryAssignment,
    StoryClusterer,
    Vectors,
)


@dataclass(frozen=True)
class IngestedEvent:
    event: ChangeEvent
    vectors: Vectors
    story: StoryAssignment
    duration_s: float


def passages(event: ChangeEvent, chunk_words: int, limit: int) -> list[str]:
    """Title + lead first, then further chunks of the new text (context doc §11.3)."""
    body = event.new_text.split()
    starts = range(0, max(len(body), 1), chunk_words)
    chunks = [" ".join(body[i : i + chunk_words]) for i in starts][:limit]
    return [f"{event.title}\n{chunks[0]}", *chunks[1:]]


class Ingestor:
    def __init__(
        self,
        path: PathName,
        config: Config,
        differ: Differ,
        embedder: Embedder,
        clusterer: StoryClusterer,
        state: SentState,
        stopwatch: Stopwatch,
        log: Ledger,
    ) -> None:
        self._path: PathName = path
        self._config = config.embed
        self._differ = differ
        self._embedder = embedder
        self._clusterer = clusterer
        self._state = state
        self._stopwatch = stopwatch
        self._log = log
        self._latest: dict[str, tuple[str, str, str]] = {}  # url -> (hash, title, text)
        # Push pays for embedding a change. For pull it is upkeep of the search index.
        self._embed_op = ledger.EMBED_PASSAGE if path == "push" else ledger.INDEX_PASSAGE

    def ingest(self, page: PageVersion) -> IngestedEvent | None:
        new_hash = ids.content_hash(page.title, page.text)
        event_id = ids.event_id(page.url, new_hash)
        key = {"path": self._path, "at": page.time_seen, "event_id": event_id}
        if not self._state.mark_event(event_id):
            self._log.write(ledger.EventDropped(**key, url=page.url, reason="duplicate"))
            return None

        old_hash, old_title, old_text = self._latest.get(page.url, (None, None, None))
        self._latest[page.url] = new_hash, page.title, page.text
        with self._stopwatch.measure() as diffed:
            # If only the headline changed, the headline is the new text (D-021).
            new_text = self._differ.diff(old_text, page.text) or self._differ.diff(
                old_title, page.title
            )
        if new_text is None:
            dropped = ledger.EventDropped(
                **key,
                url=page.url,
                reason="no_new_text",
                duration_s=diffed.seconds,
                duration_source=diffed.source,
            )
            self._log.write(dropped)
            return None

        event = ChangeEvent(
            event_id=event_id,
            url=page.url,
            source=page.source,
            time_seen=page.time_seen,
            published=page.published,
            title=page.title,
            new_text=new_text,
            old_hash=old_hash,
            new_hash=new_hash,
            is_update=old_hash is not None,
        )
        texts = passages(event, self._config.chunk_words, self._config.max_vectors_per_change)
        with self._stopwatch.measure() as embedded:
            vectors = self._embedder.embed(texts, "passage", embedded)
        self._log.write(
            ledger.EventIngested(
                **key,
                url=event.url,
                title=event.title,
                is_update=event.is_update,
                source_delay_s=source_delay(event),
                ops={self._embed_op: len(texts)},
                duration_s=diffed.seconds + embedded.seconds,
                duration_source=embedded.source,
            )
        )
        with self._stopwatch.measure() as clustered:
            story = self._clusterer.assign(event, vectors)
        self._log.write(
            ledger.StoryAssigned(
                **key,
                story_id=story.story_id,
                tier=story.tier,
                similarity=story.similarity,
                copy_group=story.copy_group,
                duration_s=clustered.seconds,
                duration_source=clustered.source,
            )
        )
        total = diffed.seconds + embedded.seconds + clustered.seconds
        return IngestedEvent(event, vectors, story, total)


def source_delay(event: ChangeEvent) -> float | None:
    """Publication to first sight. None when unknown or impossible (published later).

    Midnight UTC means that the source gave a date without a time of day.
    """
    if event.published is None or event.published > event.time_seen:
        return None
    if event.published.time() == time(0):
        return None
    return (event.time_seen - event.published).total_seconds()
