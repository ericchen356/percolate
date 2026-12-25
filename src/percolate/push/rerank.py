"""The cross-encoder: reads a monitor text and a page together (context doc §11.5)."""

from collections.abc import Sequence
from functools import lru_cache
from typing import Any, Protocol

from percolate.config import Rerank
from percolate.push.embed import is_cached
from percolate.types import Lap


class Model(Protocol):
    def predict(self, inputs: Any, **options: Any) -> Any: ...


class CrossEncoderReranker:
    def __init__(self, config: Rerank, model: Model | None = None) -> None:
        self._config = config
        self._model = model

    def score(self, pairs: Sequence[tuple[str, str]], lap: Lap | None = None) -> list[float]:
        """Raw model outputs. They order pairs but are not probabilities."""
        if not pairs:
            return []
        if self._model is None:
            self.load()
        assert self._model is not None
        prompt = {"prompt": self._config.prompt} if self._config.prompt else {}
        scores = self._model.predict(
            list(pairs), batch_size=self._config.batch_size, show_progress_bar=False, **prompt
        )
        return [float(score) for score in scores]

    def load(self) -> None:
        """Load the model now, so that the first measured call does not include it."""
        config = self._config
        offline = is_cached(config.model, config.revision)
        self._model = _load(config.model, config.revision, config.device, config.dtype, offline)


@lru_cache(maxsize=1)
def _load(name: str, revision: str, device: str, dtype: str, offline: bool) -> Model:
    import torch
    from sentence_transformers import CrossEncoder
    from transformers.utils import logging

    logging.disable_progress_bar()
    return CrossEncoder(
        name,
        revision=revision,
        device=device,
        local_files_only=offline,
        model_kwargs={"dtype": dtype},
        activation_fn=torch.nn.Identity(),  # some models would return a sigmoid by default
    )
