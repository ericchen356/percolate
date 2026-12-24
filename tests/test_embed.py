"""The E5 embedder. The model itself is loaded only by the live test."""

import subprocess
import sys

import numpy as np
import pytest

from percolate import doctor
from percolate.config import load_config
from percolate.push import embed
from percolate.push.embed import E5Embedder

CONFIG = load_config(overrides={"embed": {"dim": 2, "batch_size": 3}}).embed


class StubModel:
    def __init__(self):
        self.calls = []

    def encode(self, inputs, **options):
        self.calls.append((list(inputs), options))
        return np.array([[len(text), 1.0] for text in inputs], dtype=np.float64)


def test_texts_get_the_prefix_of_their_kind_and_keep_their_order():
    model = StubModel()
    embedder = E5Embedder(CONFIG, model)
    vectors = embedder.embed(["a", "bbb"], "query")
    embedder.embed(["a"], "passage")
    assert [texts for texts, _ in model.calls] == [["query: a", "query: bbb"], ["passage: a"]]
    assert vectors.tolist() == [[8.0, 1.0], [10.0, 1.0]]
    assert vectors.dtype == np.float32


def test_batching_and_normalisation_are_left_to_the_model():
    model = StubModel()
    E5Embedder(CONFIG, model).embed(["a"], "query")
    options = model.calls[0][1]
    assert options["batch_size"] == 3 and options["normalize_embeddings"] is True


def test_no_texts_need_no_model():
    model = StubModel()
    assert E5Embedder(CONFIG, model).embed([], "query").shape == (0, 2)
    assert model.calls == []


def test_a_model_of_another_size_is_an_error():
    wrong = CONFIG.model_copy(update={"dim": 3})
    with pytest.raises(ValueError, match="embed.dim is 3, but the model gives 2"):
        E5Embedder(wrong, StubModel()).embed(["a"], "query")


def test_importing_the_pipeline_does_not_load_torch():
    code = "import sys, percolate.cli; sys.exit('torch' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


@pytest.mark.parametrize(("cached", "status"), [(True, "ok"), (False, "warn")])
def test_doctor_reports_whether_the_model_is_cached(monkeypatch, cached, status):
    monkeypatch.setattr(embed, "is_cached", lambda model, revision: cached)
    [found] = [f for f in doctor.diagnose() if "e5-small" in f.text]
    assert found.status == status


@pytest.mark.live
def test_the_real_model():
    config = load_config().embed
    embedder = E5Embedder(config)
    query = embedder.embed(["Earthquakes in China that kill people"], "query")
    pages = ["Quake in Gansu leaves 39 dead", "Quillbase raises its Pro plan to $59 per month"]
    vectors = embedder.embed(pages, "passage")
    assert vectors.shape == (2, config.dim)
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-5)
    assert (vectors @ query.T)[0, 0] > (vectors @ query.T)[1, 0] + 0.05
    assert np.array_equal(vectors, E5Embedder(config).embed(pages, "passage"))
