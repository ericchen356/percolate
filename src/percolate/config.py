"""Schema of configs/default.yaml. Unknown keys are an error.

Only the main session edits this file (docs/AGENT_WORKFLOW.md §4).
"""

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, PositiveInt, model_validator

ROOT = Path(__file__).parents[2]
DEFAULT_CONFIG = ROOT / "configs/default.yaml"

Kind = Literal["fake", "real"]
Share = Field(gt=0, lt=1)


class Section(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Paths(Section):
    fixtures: Path
    cache: Path


class Components(Section):
    differ: Kind
    embedder: Kind
    monitor_index: Kind
    reranker: Kind
    calibrator: Kind
    story_clusterer: Kind
    sent_state: Kind
    doc_index: Kind
    judge: Kind


class Latency(Section):
    stopwatch: Literal["live", "fixed"]
    fixed_s: PositiveFloat


class Embed(Section):
    model: str
    dim: PositiveInt
    batch_size: PositiveInt
    max_vectors_per_change: PositiveInt
    chunk_words: PositiveInt


class Match(Section):
    top_k: PositiveInt
    min_score: float


class Rerank(Section):
    model: str
    batch_size: PositiveInt
    tau: float = Field(ge=0, le=1)


class Stories(Section):
    window_hours: PositiveFloat
    near_copy_similarity: float = Share
    cluster_similarity: float = Share


class State(Section):
    ttl_days: PositiveFloat


class JudgeConfig(Section):
    model: str
    escalation_model: str
    prompt_version: str
    effort: Literal["low", "medium", "high"]
    escalate_between: tuple[float, float]
    timely_days: PositiveFloat


class Pull(Section):
    interval_minutes: PositiveFloat
    lookback_periods: PositiveFloat
    min_lookback_hours: PositiveFloat
    first_run_candidates: PositiveInt
    later_run_candidates: PositiveInt
    max_judged_per_run: PositiveInt


class Eval(Section):
    dev_fraction: float = Share
    bootstrap_samples: PositiveInt
    confidence: float = Share


class TokenPrice(Section):
    input: PositiveFloat
    output: PositiveFloat


class Prices(Section):
    search: PositiveFloat
    search_sweep: tuple[PositiveFloat, ...]
    pull_run_all_in: PositiveFloat
    embed_passage: PositiveFloat
    ce_pair: PositiveFloat
    ann_lookup: PositiveFloat
    judge_per_mtok: dict[str, TokenPrice]


class Config(Section):
    seed: int
    paths: Paths
    components: Components
    latency: Latency
    embed: Embed
    match: Match
    rerank: Rerank
    stories: Stories
    state: State
    judge: JudgeConfig
    pull: Pull
    eval: Eval
    prices: Prices

    @model_validator(mode="after")
    def judge_models_have_prices(self) -> "Config":
        for model in (self.judge.model, self.judge.escalation_model):
            if model not in self.prices.judge_per_mtok:
                raise ValueError(f"prices.judge_per_mtok has no entry for {model}")
        return self


def _merge(base: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in overrides.items():
        nested = isinstance(value, dict) and isinstance(merged.get(key), dict)
        merged[key] = _merge(merged[key], value) if nested else value
    return merged


def load_config(path: Path = DEFAULT_CONFIG, overrides: dict[str, Any] | None = None) -> Config:
    return Config.model_validate(_merge(yaml.safe_load(path.read_text()), overrides or {}))
