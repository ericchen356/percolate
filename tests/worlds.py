"""A small hand-made world: one page set per behaviour the pipeline must show."""

from datetime import UTC, datetime, timedelta
from typing import Any

from percolate import fakes, ids
from percolate.clock import FixedStopwatch
from percolate.config import FAKES, Config, load_config
from percolate.types import Monitor, PageVersion

T0 = datetime(2026, 12, 14, tzinfo=UTC)

FUNDING = (
    "Acme AI said on Monday that it closed a $20M round led by Sequoia.\n"
    "The company builds planning software for warehouses and will use the money to open an "
    "office in Toronto."
)
UPDATE = (
    "Acme AI has raised its new funding total to $35M after a second investor joined the round "
    "led by Sequoia.\nThe company builds planning software for warehouses and will use the money "
    "to open an office in Toronto."
)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def page(url: str, minutes: float, title: str, text: str, **kwargs: Any) -> PageVersion:
    fields = {"source": "testsite", "published": None, **kwargs}
    return PageVersion(
        url=f"https://{url}", time_seen=at(minutes), title=title, text=text, **fields
    )


def monitor(monitor_id: str, query: str, *examples: str, mtype: str = "push") -> Monitor:
    fields: dict[str, Any] = {"mtype": mtype, "created_at": T0}
    return Monitor(monitor_id=monitor_id, query=query, examples=examples, **fields)


ACME = monitor(
    "acme-funding", "Acme AI raises funding", "Acme AI closes $15M round led by investors"
)
QUAKE = monitor("quakes", "Earthquake kills people in China", "Strong earthquake hits China")
FILLER = page("filler.example/start", 0, "Town council meets", "The council discussed parking.")
END = page("filler.example/end", 180, "Library hours", "The library opens at nine on weekdays.")


def fixed_config(**overrides: Any) -> Config:
    """Fakes for every stage, and fixed durations so latencies can be asserted exactly."""
    fixed = {"latency": {"stopwatch": "fixed", "fixed_s": 0.5}, **overrides}
    return load_config(overlay=FAKES, overrides=fixed)


def event_of(version: PageVersion) -> str:
    return ids.event_id(version.url, ids.content_hash(version.title, version.text))


class ScriptedJudge(fakes.FakeJudge):
    """Applies queued changes to the fake verdicts, in call order, and keeps the requests."""

    def __init__(self, *changes):
        self.config = fixed_config()
        super().__init__(self.config, FixedStopwatch(2.0))
        self.changes = list(changes)
        self.batches = []

    def judge(self, requests):
        self.batches.append(list(requests))
        ok = {"relevant": True, "legitimate": True, "new_info": True, "timely": True}
        return [
            v.model_copy(update={**ok, **(self.changes.pop(0) if self.changes else {})})
            for v in super().judge(requests)
        ]
