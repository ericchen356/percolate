"""Turns a raw relevance score into a probability, with a curve fitted on dev monitors.

`eval/fit.py` fits the curve, because only eval/ may read labels (D-009). This module defines
the file that carries it over, and refuses a file that was fitted for other scores.
"""

from collections.abc import Sequence
from pathlib import Path

import numpy as np

from percolate import ids
from percolate.config import Config
from percolate.types import Record


class Calibration(Record):
    scorer: str
    model: str  # the cross-encoder, or the embedder for the scorer `similarity`
    revision: str
    prompt: str | None = None  # curves fitted before these two settings existed used the defaults
    reads: str = "query_and_example"
    min_score: float  # the curve only saw pairs above this similarity
    scores: tuple[float, ...]  # increasing
    probabilities: tuple[float, ...]
    cut: float  # the raw score behind tau
    tau: float
    fitted_on: dict[str, int | float | str]  # run, pairs, positives, recall reached
    monitors: tuple[str, ...] = ()  # that it was fitted on; empty in files from before the field

    @property
    def hash(self) -> str:
        return ids.config_hash(self.model_dump(mode="json", exclude={"monitors"}))


def identity(config: Config) -> dict[str, str | float | None]:
    """What a curve depends on. It is valid only for scores made the same way."""
    crossed = config.rerank.scorer == "cross_encoder"
    source = config.rerank if crossed else config.embed
    how = {"prompt": config.rerank.prompt, "reads": config.rerank.reads} if crossed else {}
    return {
        "scorer": config.rerank.scorer,
        **how,
        "model": source.model,
        "revision": source.revision,
        "min_score": config.match.min_score,
    }


def load(path: Path, config: Config) -> Calibration:
    if not path.exists():
        raise ValueError(f"no calibration at {path}, run `percolate calibrate`")
    found = Calibration.model_validate_json(path.read_text(encoding="utf-8"))
    for name, wanted in identity(config).items():
        if (fitted := getattr(found, name)) != wanted:
            raise ValueError(f"{path} was fitted for {name} {fitted}, the config has {wanted}")
    return found


class IsotonicCalibrator:
    def __init__(self, calibration: Calibration) -> None:
        self._calibration = calibration

    @property
    def fit_hash(self) -> str | None:
        return self._calibration.hash

    def predict(self, scores: Sequence[float]) -> list[float]:
        fitted = self._calibration
        return np.interp(scores, fitted.scores, fitted.probabilities).tolist()
