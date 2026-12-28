"""Groups changes by event (context doc §11.7). All paths share the result (D-012).

A story decides which facts the judge is told were already sent. One event in two stories costs a
repeated alert. Two events in one story cost news: the judge often calls a page old if it sees the
facts of a similar event. So the threshold is strict (D-035), and so is the near-copy check, which
skips the judge.
"""

from datetime import timedelta

import numpy as np

from percolate import ids
from percolate.arrays import Growing
from percolate.config import Stories
from percolate.overlap import Overlap, numbers, words
from percolate.types import ChangeEvent, StoryAssignment, Vectors


class NearestStoryClusterer:
    """A change joins the story of the most similar earlier change, or starts a new one.

    It is compared with changes and not with the centre of a story, so a story can follow an
    event as the news about it moves on. Only changes within the window before it count.
    """

    def __init__(self, config: Stories) -> None:
        self._config = config
        self._window = timedelta(hours=config.window_hours).total_seconds()
        self._stories: list[StoryAssignment] = []  # of each earlier change, in order of arrival
        self._numbers: list[set[str]] = []
        self._pages: dict[str, int] = {}  # URL -> its latest change
        self._times = Growing(np.empty(0, dtype=np.float64))
        self._vectors: Growing | None = None  # title and lead of each change
        self._shingles = Overlap()

    def assign(self, event: ChangeEvent, vectors: Vectors) -> StoryAssignment:
        text = f"{event.title} {event.new_text}"
        tokens = words(text)
        shingles = set(zip(tokens, tokens[1:], tokens[2:], strict=False))
        figures = numbers(text)
        found = self._find(event, vectors[0], shingles, figures) or StoryAssignment(
            story_id=ids.story_id(event.event_id),
            tier="new",
            similarity=0.0,
            copy_group=event.event_id,
        )
        if self._vectors is None:
            self._vectors = Growing(np.empty((0, vectors.shape[1]), dtype=np.float32))
        self._pages[event.url] = len(self._stories)
        self._stories.append(found)
        self._numbers.append(figures)
        self._times.extend(np.array([event.time_seen.timestamp()]))
        self._vectors.extend(vectors[:1])
        self._shingles.add(shingles)
        return found

    def _find(
        self, event: ChangeEvent, vector: np.ndarray, shingles: set, figures: set[str]
    ) -> StoryAssignment | None:
        if self._vectors is None:
            return None
        recent = event.time_seen.timestamp() - self._times.used <= self._window
        copies = self._shingles.jaccard(shingles)
        for row in np.flatnonzero(recent & (copies >= self._config.near_copy_similarity)).tolist():
            if figures == self._numbers[row]:  # another number is another fact
                update = {"tier": "near_copy", "similarity": float(copies[row])}
                return self._stories[row].model_copy(update=update)

        similarity = np.where(recent, self._vectors.used @ vector, -1.0)
        best = int(similarity.argmax())  # the earliest of equals
        tier = "cluster"
        own = self._pages.get(event.url)
        if event.is_update and own is not None and recent[own]:
            # An edit carries only its changed paragraph, which can look like nothing before it.
            # It still belongs to its page, so the facts sent about that page stay known.
            best, tier = own, "same_page"
        elif not similarity[best] >= self._config.cluster_similarity:  # also true for NaN
            return None
        return StoryAssignment(
            story_id=self._stories[best].story_id,
            tier=tier,
            similarity=float(similarity[best]),
            copy_group=event.event_id,
        )
