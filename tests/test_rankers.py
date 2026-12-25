"""The comparison of rankers, on hand-made scores."""

import pytest
from worlds import ACME, END, FILLER, FUNDING, QUAKE, fixed_config, page

from percolate import gate, rundir, runner
from percolate.config import ROOT, load_config
from percolate.eval import blind, rankers

OPTIONS = {"bootstrap_samples": 50, "confidence": 0.9, "seed": 1}


def row(monitor, event, news=None):
    return rankers.Page((monitor, event), None, news, 0.9, 0.0)


FOUND = [row("a", "1", "x"), row("a", "2", "x"), row("a", "3"), row("b", "1", "x"), row("b", "2")]


def test_pages_needed_count_the_best_page_of_each_piece_of_news():
    scores = [1.0, 5.0, 4.0, 3.0, 2.0]
    assert rankers.needed(FOUND, scores, 0.5) == 1  # page 2 of monitor a
    assert rankers.needed(FOUND, scores, 1.0) == 3  # the same name on monitor b is other news
    busy = [row("a", str(i), f"n{i}") for i in range(4)] + [row("b", "0", "x"), row("b", "1")]
    scores = [9.0, 8.0, 7.0, 1.0, 5.0, 6.0]
    assert rankers.needed(busy, scores, 0.6) == 3  # 3 of 5 pieces, all of monitor a
    assert rankers.needed(busy, scores, 0.6, equal=True) == 5  # monitor b holds half the weight
    with pytest.raises(ValueError, match="no wanted news"):
        rankers.needed([row("a", "3")], [1.0], 1.0)


def test_the_interval_holds_the_ratio_and_is_one_for_the_same_ranker():
    good, bad = [5.0, 1.0, 0.0, 4.0, 0.0], [1.0, 1.0, 9.0, 1.0, 9.0]
    assert rankers.interval(FOUND, good, good, 1.0, False, **OPTIONS) == (1.0, 1.0)
    low, high = rankers.interval(FOUND, good, bad, 1.0, False, **OPTIONS)
    assert low <= rankers.needed(FOUND, good, 1.0) / rankers.needed(FOUND, bad, 1.0) <= high < 1


def test_a_ranker_reads_what_the_gate_reads(tmp_path):
    news = page("acme.example/news", 10, "Acme AI closes round", FUNDING, key="acme-1")
    config = fixed_config(rerank={"tau": 0})
    result = runner.replay([FILLER, news, END], [ACME, QUAKE], config, ["push"])
    rundir.save(result, config, "x", tmp_path / "run")
    run = rundir.load(tmp_path / "run")
    with pytest.raises(ValueError, match="no blind labels"):
        rankers.pages(run)
    chosen = blind.pairs([run], {ACME.monitor_id, QUAKE.monitor_id}, 0, seed=1)
    blind.save(
        [blind.BlindLabel(**p._asdict(), wanted=True, reason="", news="n") for p in chosen],
        run.folder,
    )
    found = rankers.pages(run)
    assert found and any(p.news for p in found)

    _, items = runner.judge_and_events([FILLER, news, END], config)
    events = {event_id: item.event for event_id, item in items.items()}
    monitors = {m.monitor_id: m for m in (ACME, QUAKE)}
    watch = runner.build_stopwatch(config)
    parts = runner.build_components(config, watch)
    again = rankers.rank(
        "same", found, monitors, events, parts.reranker, "query_and_example", watch
    )
    assert again.scores == [p.score for p in found]  # the same as the gate wrote to the ledger
    assert "same" in rankers.report(run, found, [again])


def test_a_request_is_read_as_one_text():
    config = fixed_config()
    _, items = runner.judge_and_events([page("a.example", 1, "Title", "Some text.")], config)
    [event] = [item.event for item in items.values()]
    [(asked, read)] = gate.pair_texts(ACME, event, 0, "request")
    assert ACME.query in asked and all(example in asked for example in ACME.examples)
    assert read == "Title\nSome text."
    assert len(gate.pair_texts(ACME, event, 0, "query_and_example")) == 2


def test_the_listed_rankers_are_valid():
    listed = rankers.read(ROOT / "configs/rankers.yaml", load_config(), None)
    assert load_config().rerank.model in {c.rerank.model for c in listed.values()}
    assert all(len(c.rerank.revision) == 40 for c in listed.values())
    with pytest.raises(ValueError, match="nothing"):
        rankers.read(ROOT / "configs/rankers.yaml", load_config(), ["nothing"])
