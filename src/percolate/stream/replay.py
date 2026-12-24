"""Read recorded page versions in event-time order."""

from pathlib import Path

from percolate.types import Monitor, PageVersion


def load_pages(path: Path) -> list[PageVersion]:
    """Pages in the order the crawler saw them. File order breaks ties."""
    lines = path.read_text().splitlines()
    pages = [PageVersion.model_validate_json(line) for line in lines]
    return sorted(pages, key=lambda page: page.time_seen)


def load_monitors(path: Path) -> list[Monitor]:
    return [Monitor.model_validate_json(line) for line in path.read_text().splitlines()]
