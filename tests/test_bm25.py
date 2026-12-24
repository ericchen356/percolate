"""The growing BM25 index against a full rebuild with bm25s."""

import bm25s
import numpy as np
import pytest

from percolate.config import ROOT
from percolate.pull.bm25 import GrowingBm25, tokenize
from percolate.stream.replay import load_pages

PAGES = load_pages(ROOT / "tests/fixtures/tiny/pages.jsonl")
QUERIES = (
    "Earthquakes in China that kill people",
    "police police shooting",  # a repeated word counts twice
    "funding",
    "zebra crossing on Mars",
)


def test_scores_equal_a_full_rebuild_while_the_index_grows():
    ours = GrowingBm25()
    tokens = []
    for number, page in enumerate(PAGES, start=1):
        text = f"{page.title}\n{page.text}"
        ours.add(text)
        tokens.append(tokenize(text))
        if number in (1, 2, 7, 50, len(PAGES)):
            theirs = bm25s.BM25()
            theirs.index(tokens, show_progress=False)
            for query in QUERIES:
                expected = theirs.get_scores(tokenize(query))
                assert ours.scores(query) == pytest.approx(expected, abs=1e-5), (number, query)


def test_empty_documents_and_queries():
    index = GrowingBm25()
    assert index.scores("quake").shape == (0,)
    index.add("of the")  # stop words only
    assert index.scores("quake").tolist() == [0]
    index.add("quake")
    assert index.scores("the").tolist() == [0, 0]
    assert np.argmax(index.scores("quakes")) == 1
