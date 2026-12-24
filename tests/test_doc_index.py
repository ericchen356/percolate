"""Hybrid document search: fusion, time window and ties, on hand-made vectors."""

from datetime import timedelta

import numpy as np
import pytest
from typer.testing import CliRunner
from worlds import T0, at

from percolate.cli import app
from percolate.config import load_config
from percolate.pull.doc_index import HybridDocIndex
from percolate.types import ChangeEvent

WEEK = timedelta(days=7)


def index(**overrides):
    shape = {"first_run_candidates": 1, "later_run_candidates": 1, "rrf_k": 60, **overrides}
    return HybridDocIndex(load_config(overrides={"pull": shape}).pull)


def event(name, text="", minutes=0.0, title=""):
    return ChangeEvent(
        event_id=name,
        url=f"https://{name}.example",
        source="s",
        time_seen=at(minutes),
        published=None,
        title=title,
        new_text=text,
        old_hash=None,
        new_hash=name,
        is_update=False,
    )


def vec(*rows):
    return np.array(rows, dtype=np.float32)


def search(docs, query, vectors, k=10, since=T0 - WEEK, until=T0 + WEEK, exclude=()):
    texts = [query] if isinstance(query, str) else query
    return docs.search(texts, vectors, since, until, k, exclude)


def test_reciprocal_rank_fusion_by_hand():
    docs = index()
    docs.add(event("a", "nothing in common"), vec([1.0, 0.0]))  # dense 1st, no BM25 rank
    docs.add(event("b", "quake quake"), vec([0.8, 0.6]))  # dense 2nd, BM25 1st
    docs.add(event("c", "a quake story of many other words"), vec([0.0, 1.0]))  # 3rd, 2nd
    hits = search(docs, "quakes", vec([1.0, 0.0]))
    assert [h.event_id for h in hits] == ["b", "c", "a"]
    expected = [1 / 62 + 1 / 61, 1 / 63 + 1 / 62, 1 / 61]
    assert [h.score for h in hits] == pytest.approx(expected)


def test_only_the_top_of_each_ranking_is_fused():
    docs = index(fusion_depth=1)
    docs.add(event("a", "nothing"), vec([1.0, 0.0]))
    docs.add(event("b", "quake quake"), vec([0.8, 0.6]))
    docs.add(event("c", "a quake in passing"), vec([0.7, 0.7]))
    assert [h.event_id for h in search(docs, "quake", vec([1.0, 0.0]))] == ["a", "b"]


def test_a_page_is_found_from_its_time_seen_and_until_the_window_ends():
    docs = index()
    docs.add(event("a", "quake", minutes=10), vec([1.0, 0.0]))

    def found(since, until):
        return [h.event_id for h in search(docs, "quake", vec([1.0, 0.0]), 10, since, until)]

    assert found(at(0), at(10)) == found(at(10), at(20)) == ["a"]
    assert found(at(0), at(9.99)) == found(at(10.01), at(20)) == []


def test_pages_outside_the_window_do_not_use_up_places():
    docs = index(fusion_depth=1)
    docs.add(event("old", "quake quake quake", minutes=0), vec([1.0, 0.0]))
    docs.add(event("new", "quake", minutes=60), vec([0.6, 0.8]))
    hits = search(docs, "quake", vec([1.0, 0.0]), since=at(30))
    assert [(h.event_id, h.score) for h in hits] == [("new", pytest.approx(2 / 61))]


def test_dense_search_takes_the_best_pair_of_page_and_monitor_vectors():
    docs = index()
    docs.add(event("a"), vec([0.6, 0.8]))
    docs.add(event("b"), vec([0.8, 0.6], [0.0, 1.0]))  # its second chunk matches the example
    hits = search(docs, "", vec([1.0, 0.0], [0.0, 1.0]))
    assert [h.event_id for h in hits] == ["b", "a"]


def test_ties_do_not_depend_on_the_order_of_arrival():
    for names in (("a", "b", "c"), ("c", "a", "b")):
        docs = index()
        for name in names:
            docs.add(event(name, "same quake"), vec([1.0, 0.0]))
        assert [h.event_id for h in search(docs, "quake", vec([1.0, 0.0]), k=2)] == ["a", "b"]


def test_seen_pages_do_not_use_up_places():
    docs = index(fusion_depth=1)
    docs.add(event("seen", "quake quake"), vec([1.0, 0.0]))
    docs.add(event("next", "quake"), vec([0.6, 0.8]))
    hits = search(docs, "quake", vec([1.0, 0.0]), k=1, exclude={"seen"})
    assert [(h.event_id, h.score) for h in hits] == [("next", pytest.approx(2 / 61))]


def test_bm25_searches_the_examples_too():
    docs = index()
    for name, text in (("a", "council"), ("b", "tremor in Gansu"), ("c", "library")):
        docs.add(event(name, text), vec([1.0, 0.0]))
    monitor = ["Seismic events", "Tremor shakes villages"]
    assert search(docs, monitor, vec([1.0, 0.0]))[0].event_id == "b"


def test_the_index_grows_without_losing_pages():
    docs = index()
    for number in range(40):
        rows = [[1.0, 0.0]] * (number % 3 + 1)  # pages of one to three passages
        docs.add(event(f"p{number:02}", f"word{number}", minutes=number), vec(*rows))
    for number in (0, 17, 39):
        assert search(docs, f"word{number}", vec([1.0, 0.0]))[0].event_id == f"p{number:02}"


def test_empty_index_and_odd_queries():
    docs = index()
    assert search(docs, "quake", vec([1.0, 0.0])) == []
    docs.add(event("a", "", title="of the"), vec([1.0, 0.0]))  # stop words only
    for query in ("the", "", "zebra"):
        assert [h.event_id for h in search(docs, query, vec([1.0, 0.0]))] == ["a"]


def test_the_title_is_searched_too_and_words_are_stemmed():
    docs = index()
    docs.add(event("a", "text"), vec([0.0, 1.0]))
    docs.add(event("b", "text", title="Mining accident"), vec([0.0, 1.0]))
    assert search(docs, "mines accidents", vec([1.0, 0.0]))[0].event_id == "b"


def test_search_command():
    options = ["--fakes", "--at", "2026-12-14T09:10:00+00:00", "-k", "3"]
    shown = CliRunner().invoke(app, ["search", "Corvane battery plant funding", *options])
    assert shown.exit_code == 0, shown.output
    lines = shown.stdout.splitlines()
    assert "Corvane Energy raises $20M" in lines[0] and len(lines) == 3
    early = ["search", "Corvane battery plant", "--fakes", "--at", "2026-12-14T08:59:00+00:00"]
    assert "Corvane" not in CliRunner().invoke(app, early).stdout
