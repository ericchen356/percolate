"""Hand-checked ground truth for a fixture. Only eval/ and tests/ may read it."""

from pathlib import Path
from typing import Literal

from percolate import ids
from percolate.ledger import read_lines
from percolate.stream.replay import load_pages
from percolate.types import Record


class Label(Record):
    """One (monitor, page) judgement. Pairs that are not listed are negative.

    `story` and `update` name the news: update 0 is the first report, 1 the first later
    development, and so on. Any one alert citing a positive page of a (monitor, story, update)
    satisfies it (D-015).
    """

    monitor_id: str
    page: str
    label: Literal["positive", "negative"]
    story: str | None = None
    update: int = 0
    note: str = ""


class ResolvedLabel(Record):
    event_id: str
    label: Label


def load_labels(fixture: Path) -> list[ResolvedLabel] | None:
    """Labels with page keys turned into event IDs. None if the fixture has no labels."""
    path = fixture / "labels.jsonl"
    if not path.exists():
        return None
    event_ids = {
        page.key: ids.event_id(page.url, ids.content_hash(page.text))
        for page in load_pages(fixture / "pages.jsonl")
    }
    labels = [Label.model_validate_json(line) for line in read_lines(path)]
    return [ResolvedLabel(event_id=event_ids[label.page], label=label) for label in labels]
