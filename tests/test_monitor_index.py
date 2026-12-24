"""The monitor index against brute force."""

import numpy as np
import pytest

from percolate import fakes
from percolate.push.monitor_index import FlatMonitorIndex

RIGHT = np.array([[1, 0]], dtype=np.float32)


def random_vectors(rng, count, dim=8):
    found = rng.standard_normal((count, dim)).astype(np.float32)
    return found / np.linalg.norm(found, axis=1, keepdims=True)


def test_same_answers_as_brute_force_while_monitors_come_and_go():
    rng = np.random.default_rng(3)
    index, brute = FlatMonitorIndex(), fakes.FakeMonitorIndex()
    live = []
    for step in range(200):
        if live and rng.random() < 0.45:
            gone = live.pop(int(rng.integers(len(live))))
            index.remove(gone)
            brute.remove(gone)
        else:
            name = f"m{step}"
            vectors = random_vectors(rng, int(rng.integers(1, 6)))
            index.add(name, vectors)
            brute.add(name, vectors)
            live.append(name)
        page = random_vectors(rng, 2)
        for k in (1, 3, 500):
            found, expected = index.search(page, k), brute.search(page, k)
            assert [h.monitor_id for h in found] == [h.monitor_id for h in expected]
            assert [h.score for h in found] == pytest.approx([h.score for h in expected], abs=1e-6)


def test_adding_a_monitor_again_replaces_its_vectors():
    index = FlatMonitorIndex()
    index.add("a", RIGHT)
    index.add("a", np.array([[0, 1]], dtype=np.float32))
    assert index.search(RIGHT, 5) == [("a", 0.0)]


def test_ties_are_in_the_order_of_the_ids_even_at_the_last_place():
    index = FlatMonitorIndex()
    for name in ("c", "a", "b"):
        index.add(name, RIGHT)
    assert [h.monitor_id for h in index.search(RIGHT, 2)] == ["a", "b"]


def test_empty_index_and_unknown_or_empty_monitors():
    index = FlatMonitorIndex()
    assert index.search(RIGHT, 5) == []
    with pytest.raises(KeyError):
        index.remove("nobody")
    with pytest.raises(ValueError, match="no vectors"):
        index.add("a", np.empty((0, 2), dtype=np.float32))
    index.add("a", RIGHT)
    index.remove("a")
    assert index.search(RIGHT, 5) == []
