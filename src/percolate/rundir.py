"""A run on disk: alerts.jsonl, ledger.jsonl, summary.json and the config that produced it."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from percolate import ledger
from percolate.config import Config
from percolate.runner import RunResult
from percolate.types import Alert


@dataclass(frozen=True)
class Run:
    folder: Path
    alerts: list[Alert]
    records: list[ledger.LedgerRecord]
    summary: dict[str, Any]
    config: Config

    @property
    def name(self) -> str:
        return self.folder.name


def save(result: RunResult, config: Config, fixture: str, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    ledger.dump(result.alerts, out / "alerts.jsonl")
    ledger.dump(result.records, out / "ledger.jsonl")
    summary = {"fixture": fixture, **result.summary}
    (out / "summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    (out / "config.json").write_text(
        config.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n"
    )


def load(path: Path) -> Run:
    return Run(
        folder=path,
        alerts=[
            Alert.model_validate_json(line) for line in ledger.read_lines(path / "alerts.jsonl")
        ],
        records=ledger.load(path / "ledger.jsonl"),
        summary=json.loads((path / "summary.json").read_text(encoding="utf-8")),
        config=Config.model_validate_json((path / "config.json").read_text(encoding="utf-8")),
    )
