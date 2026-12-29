"""Metrics, split and cost model against hand-computed values."""

from collections import Counter
from pathlib import Path

import pytest
from worlds import ACME, END, FILLER, FUNDING, QUAKE, at, fixed_config, page

from percolate import ids, rundir, runner
from percolate.config import load_config
from percolate.eval import compare, cost_model, metrics
from percolate.eval.labels import Label, ResolvedLabel, load_labels
from percolate.eval.split import load_split, split_monitors
from percolate.types import Alert

PRICES = load_config().prices


def alert(monitor_id, event_id, minutes=0):
    return Alert(
        alert_id=f"{monitor_id}-{event_id}",
        monitor_id=monitor_id,
        story_id="s",
        path="push",
        event_time=at(0),
        alert_time=at(minutes),
        source_event_ids=(event_id,),
        sources=("u",),
        facts=("f",),
        summary="",
    )


def label(monitor_id, event_id, story, update=0, value="positive"):
    fields = {"label": value, "story": story, "update": update}
    return ResolvedLabel(
        event_id=event_id, label=Label(monitor_id=monitor_id, page=event_id, **fields)
    )


LABELS = [
    label("m1", "e1", "quake"),
    label("m1", "e2", "quake"),  # second article, same news
    label("m1", "e3", "quake", update=1),
    label("m2", "e4", "deal"),
    label("m2", "e5", "deal", value="negative"),
    label("m3", "e6", "other"),  # not a scored monitor
]


def score(alerts):
    options = {"bootstrap_samples": 200, "confidence": 0.95, "seed": 1}
    return metrics.score(alerts, LABELS, {"m1", "m2"}, **options)


def test_recall_counts_news_not_articles():
    # Units: (m1, quake, 0), (m1, quake, 1), (m2, deal, 0). One article is enough for each.
    result = score([alert("m1", "e2"), alert("m2", "e4"), alert("m3", "e6")])
    assert (result.recall.hits, result.recall.total) == (2, 3)
    assert (result.precision.hits, result.precision.total) == (2, 2)
    assert result.missed == [("m1", "quake", 1)]
    assert result.duplicates == 0


def test_duplicates_and_wrong_alerts():
    result = score([alert("m1", "e1"), alert("m1", "e2", 5), alert("m2", "e5"), alert("m2", "zz")])
    assert result.duplicates == 1
    assert (result.precision.hits, result.precision.total) == (2, 4)
    assert (result.recall.hits, result.recall.total) == (1, 3)


def test_intervals_contain_the_estimate_and_empty_input_has_none():
    recall = score([alert("m1", "e1"), alert("m2", "e4")]).recall
    assert recall.low is not None and recall.high is not None and recall.value is not None
    assert recall.low <= recall.value <= recall.high
    empty = metrics.score([], [], set(), bootstrap_samples=10, confidence=0.9, seed=1)
    assert empty.recall.value is None and empty.precision.value is None
    assert score([]).precision.value is None


def test_percentiles():
    assert metrics.percentiles([]) is None
    assert metrics.percentiles([1, 2, 3]) == pytest.approx((2, 2.9))


def test_split_is_stable_and_stratified():
    types = {f"p{i}": "push" for i in range(40)} | {f"b{i}": "broad" for i in range(5)}
    split = split_monitors(types, 0.4, 7)
    assert split == split_monitors(dict(reversed(types.items())), 0.4, 7)
    assert split != split_monitors(types, 0.4, 8)
    counts = Counter((types[m], side) for m, side in split.items())
    assert counts == {
        ("push", "dev"): 16,
        ("push", "heldout"): 24,
        ("broad", "dev"): 2,
        ("broad", "heldout"): 3,
    }


def test_a_new_monitor_moves_nobody():
    types = {f"p{i}": "push" for i in range(10)}
    frozen = split_monitors(types, 0.4, 7)
    for extra in range(1, 12):
        grown = types | {f"new{i}": "push" for i in range(extra)}
        split = split_monitors(grown, 0.4, 7, frozen)
        assert {m: split[m] for m in frozen} == frozen
        assert set(split) == set(grown)
        dev = sum(side == "dev" for side in split.values())
        assert dev == round(len(grown) * 0.4)


def test_a_frozen_split_must_cover_every_monitor(tmp_path):
    assert load_split(tmp_path, {"a": "push"}, 0.4, 7) == split_monitors({"a": "push"}, 0.4, 7)
    (tmp_path / "split.json").write_text('{"dev": ["a"], "heldout": ["b"]}')
    assert load_split(tmp_path, {"a": "push"}, 0.4, 7) == {"a": "dev"}
    with pytest.raises(ValueError, match="freeze-split.*: c"):
        load_split(tmp_path, {"a": "push", "c": "push"}, 0.4, 7)


def test_costs_by_hand():
    ops = {
        "search": 1000,
        "ce_pair": 10,
        "embed_passage": 4,
        "ann_comparison": 4,
        "judge_call": 2,
        "judge_in:claude-haiku-5-5": 1_000_000,
        "judge_out:claude-haiku-5-5": 100_000,
        "embed_monitor": 5,
        "index_passage": 7,
    }
    costs = cost_model.cost_by_operation(ops, PRICES)
    assert costs["search"] == pytest.approx(1000 * PRICES.search)
    assert costs["judge_in:claude-haiku-5-5"] == pytest.approx(0.10)
    assert costs["judge_out:claude-haiku-5-5"] == pytest.approx(0.05)
    assert not {"judge_call", "embed_monitor", "index_passage"} & set(costs)
    with pytest.raises(KeyError):
        cost_model.total_cost({"mystery": 1}, PRICES)


def test_break_even_price_makes_both_paths_cost_the_same():
    push = {"ce_pair": 1_000_000, "judge_in:claude-haiku-5-5": 50_000}
    pull = {"search": 200, "judge_in:claude-haiku-5-5": 60_000}
    price = cost_model.break_even_search_price(push, pull, PRICES)
    assert price is not None
    repriced = PRICES.model_copy(update={"search": price})
    assert cost_model.total_cost(pull, repriced) == pytest.approx(
        cost_model.total_cost(push, repriced)
    )
    assert cost_model.break_even_search_price(push, {}, PRICES) is None


@pytest.fixture
def run(tmp_path: Path):
    """A saved run whose fixture folder has labels."""
    news = page("acme.example/news", 10, "Acme AI closes round", FUNDING, key="acme-1")
    pages = [FILLER, news, END]
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    (fixture / "pages.jsonl").write_text(
        "".join(p.model_dump_json() + "\n" for p in pages), encoding="utf-8"
    )
    monitors = [ACME, QUAKE, ACME.model_copy(update={"monitor_id": "acme-2"})]
    rows = [
        Label(monitor_id=m, page="acme-1", label="positive") for m in ("acme-funding", "acme-2")
    ]
    (fixture / "labels.jsonl").write_text(
        "".join(r.model_dump_json() + "\n" for r in rows), encoding="utf-8"
    )
    config = fixed_config(eval={"dev_fraction": 0.1})
    result = runner.replay(pages, monitors, config)
    rundir.save(result, config, str(fixture), tmp_path / "run")
    loaded = load_labels(fixture)
    assert loaded and loaded[0].event_id == ids.event_id(
        news.url, ids.content_hash(news.title, news.text)
    )
    return rundir.load(tmp_path / "run")


def cells(report: str, name: str) -> list[str]:
    row = next(line for line in report.splitlines() if line.startswith(name))
    return row[len(name) :].split()


def test_report_reprices_without_a_rerun(run):
    base = compare.report(run, side="heldout")
    dearer = compare.report(run, search_price=0.05, side="heldout")
    assert "FAKE COMPONENTS" in base
    assert cells(base, "recall (heldout)")[0] == "1.00"
    assert cells(base, "cost: total")[0] == cells(dearer, "cost: total")[0]  # push
    searches = int(cells(base, "ops: search")[1])
    assert cells(dearer, "cost: search")[1] == f"${searches * 0.05:.6f}"
    assert cells(base, "pipeline latency p50 / p95")[0] == "3s"


def test_report_states_its_scope_and_never_lists_heldout_misses(run):
    run.alerts.clear()
    text = compare.report(run, show_misses=True)
    assert "3 changes (1.0 per hour)" in text
    assert "for this change rate and these monitors only" in text
    split = split_monitors({m: "push" for m in ("acme-funding", "acme-2", "quakes")}, 0.1, 7)
    assert set(split.values()) == {"heldout"}
    assert "acme-funding" not in text and "acme-2" not in text


def test_dev_monitors_are_scored_unless_heldout_ones_are_asked_for(run):
    assert "recall (dev)" in compare.report(run) and "heldout" not in compare.report(run)
    text = compare.report(run, side="heldout")
    assert "against pull: +0.00 [+0.00, +0.00]" in text  # both found all


def test_a_paired_difference_is_narrower_than_two_intervals():
    options = {"bootstrap_samples": 500, "confidence": 0.95, "seed": 1}
    monitors = [f"m{i}" for i in range(20)]
    labels = [label(m, f"{m}-e{i}", f"s{i}") for m in monitors for i in range(3)]
    hard = monitors[:8]  # both paths miss most news of these monitors
    second = [alert(m, f"{m}-e{i}") for m in monitors for i in range(1 if m in hard else 3)]
    first = second[:-1]  # and the first path misses one more
    a, b = (metrics.score(x, labels, monitors, **options) for x in (first, second))
    found = metrics.recall_difference(a, b, **options)
    assert found is not None and found.value == pytest.approx(-1 / 60)
    assert found.low <= found.value <= found.high <= 0
    assert a.recall.low is not None and a.recall.high is not None
    assert found.high - found.low < (a.recall.high - a.recall.low) / 3
    with pytest.raises(ValueError, match="different monitors"):
        other = metrics.score(second, labels, monitors[1:], **options)
        metrics.recall_difference(a, other, **options)
    assert (
        metrics.recall_difference(*[metrics.score([], [], set(), **options)] * 2, **options) is None
    )


def test_agreement_counts_stories_in_both_directions():
    def told(monitor_id, story):
        return alert(monitor_id, "e").model_copy(update={"story_id": story})

    first = [told("m1", "a"), told("m1", "a"), told("m1", "b"), told("m2", "a")]
    second = [told("m1", "a"), told("m3", "a")]
    assert metrics.agreement(first, second) == (metrics.Agreement(1, 2, 1))


def test_costs_at_another_change_rate_leave_searches_alone():
    ops = {"search": 10, "embed_passage": 3, "judge_in:claude-haiku-5-5": 100}
    assert cost_model.at_change_rate(ops, 20) == {
        "search": 10,
        "embed_passage": 60,
        "judge_in:claude-haiku-5-5": 2000,
    }
    assert cost_model.index_upkeep({"index_passage": 4}, PRICES) == 4 * PRICES.embed_passage


def test_a_thinned_slice_also_shows_the_full_change_rate(run, tmp_path):
    assert "full change rate" not in compare.report(run)
    (tmp_path / "fixture/sampling.json").write_text('{"fraction": 0.05}', encoding="utf-8")
    text = compare.report(run)
    assert "at the full change rate (x20)" in text
    assert "against pull_gated, at the full change rate" in text
    assert "a search returns as many times more pages" in text


def test_a_sampled_path_gets_no_cost_and_no_break_even_price(tmp_path):
    news = page("acme.example/news", 10, "Acme AI closes round", FUNDING)
    monitors = [ACME, QUAKE, ACME.model_copy(update={"monitor_id": "acme-2"})]
    config = fixed_config(pull={"ungated_sample": 1})
    result = runner.replay([FILLER, news, END], monitors, config)
    rundir.save(result, config, str(tmp_path), tmp_path / "run")
    text = compare.report(rundir.load(tmp_path / "run"))
    assert cells(text, "cost: total")[1] == cells(text, "ops: judge_call")[1] == "sample"
    assert "against pull: not compared" in text
    assert "on the 1 monitors that every path ran" in text


def test_durations_are_readable():
    shown = [compare.duration(s) for s in (0.0061, 3, 1420, 22800)]
    assert shown == ["6.1ms", "3s", "23.7min", "6.33h"]


def test_report_without_labels(run, tmp_path):
    (tmp_path / "fixture/labels.jsonl").unlink()
    assert "no labels" in compare.report(run)
