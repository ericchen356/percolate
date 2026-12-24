"""Cross-encoder, calibrator and result store, on stub models."""

import numpy as np
import pytest

from percolate.clock import FixedStopwatch, LiveStopwatch
from percolate.config import ROOT, load_config
from percolate.push import calibrate
from percolate.push.calibrate import Calibration, IsotonicCalibrator
from percolate.push.rerank import CrossEncoderReranker
from percolate.push.store import ResultStore, StoredEmbedder, StoredReranker
from percolate.types import Lap

CONFIG = load_config()


class StubModel:
    def __init__(self):
        self.calls = []

    def predict(self, inputs, **options):
        self.calls.append((inputs, options))
        return np.array([len(a) - len(b) for a, b in inputs], dtype=np.float32)


class StubEmbedder:
    def __init__(self):
        self.asked = []

    def embed(self, texts, kind, lap=None):
        self.asked.append(list(texts))
        return np.array([[len(text), 1] for text in texts], dtype=np.float32)


def curve(**changes):
    fields = {
        **calibrate.identity(CONFIG),
        "scores": (-2.0, 0.0, 4.0),
        "probabilities": (0.0, 0.5, 1.0),
        "cut": 0.0,
        "tau": 0.5,
        "fitted_on": {"pairs": 3},
    }
    return Calibration.model_validate({**fields, **changes})


def test_scores_are_raw_and_in_order():
    model = StubModel()
    reranker = CrossEncoderReranker(CONFIG.rerank, model)
    assert reranker.score([("aaa", "b"), ("a", "bbbb")]) == [2.0, -3.0]
    assert model.calls[0][1]["batch_size"] == CONFIG.rerank.batch_size
    assert reranker.score([]) == [] and len(model.calls) == 1


def test_the_curve_is_followed_between_its_points_and_flat_outside():
    fitted = IsotonicCalibrator(curve())
    assert fitted.predict([-9, -1, 0, 2, 9]) == [0.0, 0.25, 0.5, 0.75, 1.0]
    assert fitted.predict([]) == []
    assert fitted.fit_hash != IsotonicCalibrator(curve(tau=0.6)).fit_hash


@pytest.mark.parametrize(
    "changes", [{"revision": "other"}, {"min_score": 0.1}, {"scorer": "similarity"}]
)
def test_a_curve_for_other_scores_is_refused(tmp_path, changes):
    path = tmp_path / "curve.json"
    path.write_text(curve(**changes).model_dump_json(), encoding="utf-8")
    with pytest.raises(ValueError, match=f"was fitted for {next(iter(changes))}"):
        calibrate.load(path, CONFIG)
    path.write_text(curve().model_dump_json(), encoding="utf-8")
    assert calibrate.load(path, CONFIG) == curve()
    with pytest.raises(ValueError, match="run `percolate calibrate`"):
        calibrate.load(tmp_path / "missing.json", CONFIG)


def test_every_result_is_computed_once_and_replays_its_time(tmp_path):
    path = tmp_path / "models.sqlite"
    first, second = StubEmbedder(), StubEmbedder()
    config = CONFIG.embed.model_copy(update={"dim": 2})

    def stored(inner):
        return StoredEmbedder(inner, config, ResultStore(path, FixedStopwatch(3.0)))

    lap = Lap("live")
    vectors = stored(first).embed(["a", "bb", "a"], "query", lap)
    assert vectors.tolist() == [[1, 1], [2, 1], [1, 1]]
    assert sorted(first.asked[0]) == ["a", "bb"] and lap.replayed_s == 0

    lap = Lap("live")  # another path, or another run
    again = stored(second).embed(["bb", "ccc"], "query", lap)
    assert again.tolist() == [[2, 1], [3, 1]]
    assert second.asked == [["ccc"]]
    assert lap.replayed_s == 1.5  # half of the first batch
    stored(second).embed(["bb"], "passage")
    assert second.asked[-1] == ["bb"]  # another prefix is another input


def test_stored_scores_keep_their_order_and_exact_value():
    store = ResultStore(None, FixedStopwatch(1.0))
    model = StubModel()
    reranker = StoredReranker(CrossEncoderReranker(CONFIG.rerank, model), CONFIG.rerank, store)
    assert reranker.score([("aaa", "b"), ("a", "b")]) == [2.0, 0.0]
    lap = Lap("live")
    assert reranker.score([("a", "b"), ("aa", "b"), ("aaa", "b")], lap) == [0.0, 1.0, 2.0]
    assert [len(inputs) for inputs, _ in model.calls] == [2, 1]
    assert lap.replayed_s == 1.0


def test_a_live_lap_includes_the_replayed_time():
    with LiveStopwatch().measure() as lap:
        lap.replayed_s += 5
    assert 5 <= lap.seconds < 6 and lap.source == "replayed"


def test_the_configured_tau_is_the_one_that_was_fitted():
    for path in sorted((ROOT / "configs/calibration").glob("*.json")):
        fitted = Calibration.model_validate_json(path.read_text(encoding="utf-8"))
        overlay = ROOT / f"configs/gate_{path.stem}.yaml"
        config = load_config(overlay=overlay if overlay.exists() else None)
        assert calibrate.load(ROOT / config.rerank.calibration, config) == fitted
        assert config.rerank.tau == pytest.approx(fitted.tau)


@pytest.mark.live
def test_the_real_model():
    reranker = CrossEncoderReranker(CONFIG.rerank)
    page = "Quake in Gansu leaves 39 dead"
    good, bad = reranker.score(
        [("Earthquakes in China that kill people", page), ("Software price changes", page)]
    )
    assert good > bad + 3
    assert min(good, bad) < 0  # logits, not probabilities
