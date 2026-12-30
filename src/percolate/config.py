"""Schema of configs/default.yaml. Unknown keys are an error.

Only the main session edits this file (docs/AGENT_WORKFLOW.md §4).
"""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    model_validator,
)

ROOT = Path(__file__).parents[2]
DEFAULT_CONFIG = ROOT / "configs/default.yaml"
FAKES = ROOT / "configs/fakes.yaml"  # overlay: every stage a fake, so no key, model or network

Kind = Literal["fake", "real"]
Effort = Literal["low", "medium", "high"]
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


class Diff(Section):
    min_block_words: PositiveInt
    typo_min_letters: PositiveInt


class Embed(Section):
    model: str
    revision: str
    device: str
    dim: PositiveInt
    batch_size: PositiveInt
    max_vectors_per_change: PositiveInt
    chunk_words: PositiveInt


class Match(Section):
    top_k: PositiveInt
    min_score: float


class Rerank(Section):
    scorer: Literal["cross_encoder", "similarity"]
    model: str
    revision: str
    device: str
    # Runs made before these three settings existed worked as their defaults say.
    dtype: Literal["float32", "bfloat16"] = "float32"
    prompt: str | None = None
    reads: Literal["query_and_example", "request"] = "query_and_example"
    batch_size: PositiveInt
    calibration: Path
    recall_target: float = Share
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
    effort: Effort
    thinking: Literal["adaptive", "disabled"]
    max_tokens: PositiveInt
    concurrency: PositiveInt
    max_retries: NonNegativeInt
    max_spend_usd: PositiveFloat
    escalate_between: tuple[float, float]
    timely_days: PositiveFloat


class Pull(Section):
    interval_minutes: PositiveFloat
    lookback_periods: PositiveFloat
    min_lookback_hours: PositiveFloat
    first_run_candidates: PositiveInt
    later_run_candidates: PositiveInt
    max_judged_per_run: PositiveInt
    ungated_sample: PositiveInt | None
    rrf_k: PositiveInt
    fusion_depth: PositiveInt

    @model_validator(mode="after")
    def fusion_covers_the_results(self) -> "Pull":
        if self.fusion_depth < max(self.first_run_candidates, self.later_run_candidates):
            raise ValueError("fusion_depth must be at least the number of candidates per run")
        return self


class Generate(Section):
    model: str
    effort: Effort
    max_tokens: PositiveInt
    non_push_share: float = Share
    max_query_similarity: float = Share


class Blind(Section):
    controls: PositiveInt
    model: str
    effort: Effort
    max_tokens: PositiveInt


class SweepGrid(Section):
    intervals_minutes: tuple[PositiveFloat, ...]
    monitors: tuple[PositiveInt, ...]


class TimingSizes(Section):
    pages: tuple[PositiveInt, ...]
    monitors: tuple[PositiveInt, ...]
    calls: PositiveInt
    rounds: PositiveInt
    best: PositiveInt


class Eval(Section):
    dev_fraction: float = Share
    reference: Path
    bootstrap_samples: PositiveInt
    confidence: float = Share
    blind: Blind
    sweep: SweepGrid
    timing: TimingSizes


class TokenPrice(Section):
    input: PositiveFloat
    output: PositiveFloat


class Prices(Section):
    search: PositiveFloat
    search_compute: PositiveFloat
    search_compute_per_page: PositiveFloat
    lookup_compute_per_monitor: PositiveFloat
    search_listed: PositiveFloat
    search_listed_results: PositiveInt
    search_sweep: tuple[PositiveFloat, ...]
    pull_run_all_in: PositiveFloat
    embed_passage: PositiveFloat
    ce_pair: PositiveFloat
    ann_per_million_vectors: PositiveFloat
    judge_per_mtok: dict[str, TokenPrice]


class Config(Section):
    seed: int
    paths: Paths
    components: Components
    latency: Latency
    diff: Diff
    embed: Embed
    match: Match
    rerank: Rerank
    stories: Stories
    state: State
    judge: JudgeConfig
    pull: Pull
    generate: Generate
    eval: Eval
    prices: Prices

    @model_validator(mode="after")
    def models_have_prices(self) -> "Config":
        for model in (
            self.judge.model,
            self.judge.escalation_model,
            self.generate.model,
            self.eval.blind.model,
        ):
            if model not in self.prices.judge_per_mtok:
                raise ValueError(f"prices.judge_per_mtok has no entry for {model}")
        return self


def _merge(base: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in overrides.items():
        nested = isinstance(value, dict) and isinstance(merged.get(key), dict)
        merged[key] = _merge(merged[key], value) if nested else value
    return merged


def load_saved(text: str) -> Config:
    """The config of a saved run. What is applied after a run (scoring, prices) may have gained
    settings since then, and those come from the defaults. A missing pipeline setting is an
    error, because the run was made without it."""
    today = yaml.safe_load(DEFAULT_CONFIG.read_text(encoding="utf-8"))
    later = {name: today[name] for name in ("eval", "prices")}
    return Config.model_validate(_merge(later, json.loads(text)))


def load_config(
    path: Path = DEFAULT_CONFIG,
    *,
    overlay: Path | Sequence[Path] | None = None,
    overrides: dict[str, Any] | None = None,
) -> Config:
    """`overlay` replaces single values of `path`, later files win over earlier ones, and
    `overrides` wins over all."""
    values = yaml.safe_load(path.read_text(encoding="utf-8"))
    for file in [overlay] if isinstance(overlay, Path) else overlay or ():
        values = _merge(values, yaml.safe_load(file.read_text(encoding="utf-8")))
    return Config.model_validate(_merge(values, overrides or {}))
