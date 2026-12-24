"""Text to vectors with an E5 model. Push and pull share it (D-017)."""

from collections.abc import Sequence
from functools import lru_cache
from typing import Any, Literal, Protocol

import numpy as np

from percolate.config import Embed
from percolate.types import Lap, Vectors


class Model(Protocol):
    def encode(self, inputs: Any, **options: Any) -> Any: ...


class E5Embedder:
    """E5 models are trained with these prefixes, and match poorly without them."""

    PREFIX = {"query": "query: ", "passage": "passage: "}

    def __init__(self, config: Embed, model: Model | None = None) -> None:
        self._config = config
        self._model = model

    def embed(
        self, texts: Sequence[str], kind: Literal["query", "passage"], lap: Lap | None = None
    ) -> Vectors:
        if not texts:
            return np.empty((0, self._config.dim), dtype=np.float32)
        if self._model is None:
            self.load()
        assert self._model is not None
        vectors = self._model.encode(
            [self.PREFIX[kind] + text for text in texts],
            batch_size=self._config.batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        if vectors.shape[1] != self._config.dim:
            raise ValueError(
                f"embed.dim is {self._config.dim}, but the model gives {vectors.shape[1]}"
            )
        return np.asarray(vectors, dtype=np.float32)

    def load(self) -> None:
        """Load the model now, so that the first measured call does not include it."""
        config = self._config
        self._model = _load(
            config.model, config.revision, config.device, is_cached(config.model, config.revision)
        )


def is_cached(model: str, revision: str) -> bool:
    """True if the pinned model is on this machine, so loading it needs no network."""
    from huggingface_hub import try_to_load_from_cache

    weights = try_to_load_from_cache(model, "model.safetensors", revision=revision)
    return isinstance(weights, str)


@lru_cache(maxsize=1)
def _load(name: str, revision: str, device: str, offline: bool) -> Model:
    """The weights are read-only, so all paths share one copy. Importing torch takes seconds."""
    from sentence_transformers import SentenceTransformer
    from transformers.utils import logging

    logging.disable_progress_bar()
    return SentenceTransformer(name, revision=revision, device=device, local_files_only=offline)
