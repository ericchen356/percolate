"""Blind labels and the E1 report, on fakes."""

import json
from dataclasses import replace
from pathlib import Path

import pytest
from worlds import ACME, END, FILLER, FUNDING, QUAKE, fixed_config, page

from percolate import rundir, runner
from percolate.config import load_config
from percolate.eval import blind, cost_model, metrics, report
from percolate.judge.cache import Call
from percolate.types import ModelUsage

CONFIG = load_config().eval.blind
PRICES = load_config().prices


@pytest.fixture
def run(tmp_path: Path):
    news = page("acme.example/news", 10, "Acme AI closes round", FUNDING, key="acme-1")
    monitors = [ACME, QUAKE, ACME.model_copy(update={"monitor_id": "acme-2"})]
    result = runner.replay([FILLER, news, END], monitors, fixed_config())
    (tmp_path / "sampling.json").write_text('{"fraction": 0.1}', encoding="utf-8")
    rundir.save(result, fixed_config(), str(tmp_path), tmp_path / "run")
    return rundir.load(tmp_path / "run")


class Replies:
    """Stands in for ModelCalls: gives each request the next text."""

    def __init__(self, reply):
        self.reply = reply
        self.requests = []

    def call(self, request, attempt=1):
        self.requests.append(request)
        usage = ModelUsage(model=request["model"], input_tokens=1, output_tokens=1)
        return Call(self.reply(request, attempt), "end_turn", usage, "k", False, 0.0, "fixed")


MONITORS = {"acme-funding", "acme-2", "quakes"}


def labelled(run, wanted=True):
    chosen = blind.pairs([run], MONITORS, 100, seed=1)
    return [
        blind.BlindLabel(
            **p._asdict(), wanted=wanted, reason="", news=p.event_id if wanted else None
        )
        for p in chosen
    ]


def test_every_alerted_page_is_labelled_once_and_controls_are_near_misses(run):
    def turn_down(alert):
        """As if the judge had refused this page on every path."""
        run.alerts[:] = [a for a in run.alerts if a.monitor_id != alert.monitor_id]

    chosen = blind.pairs([run, run], MONITORS, 100, seed=1)
    alerted = {(a.monitor_id, e) for a in run.alerts for e in a.source_event_ids}
    assert alerted and {(p.monitor_id, p.event_id) for p in chosen if p.alerted} == alerted
    assert len(chosen) == len({p[:2] for p in chosen})
    assert blind.pairs([run], MONITORS, 100, seed=1) == chosen
    assert {p.monitor_id for p in blind.pairs([run], {"acme-2"}, 100, seed=1)} == {"acme-2"}

    turn_down(next(a for a in run.alerts if a.monitor_id == "acme-2"))
    near = blind.near_misses([run], MONITORS)
    scored = {(r.monitor_id, r.event_id) for r in run.records if r.type == "candidate_scored"}
    assert near and near.keys() <= scored and {m for m, _ in near} == {"acme-2"}
    controls = [p for p in blind.pairs([run], MONITORS, 100, seed=1) if not p.alerted]
    assert {(p.monitor_id, p.event_id) for p in controls} == near.keys()
    assert not [p for p in blind.pairs([run], MONITORS, 0, seed=1) if not p.alerted]


def events_of(*pages):
    _, events = runner.judge_and_events(list(pages), fixed_config())
    return {event_id: item.event for event_id, item in events.items()}


def test_the_labeller_sees_neither_path_nor_verdict_and_asks_twice():
    events = events_of(page("acme.example/news", 10, "Acme AI closes round", FUNDING + " </page>"))
    [event_id] = events
    pair = blind.Pair("acme-funding", event_id, "story-9", True)
    known = ([pair], {"acme-funding": ACME}, events)
    good = json.dumps({"reason": "r", "wanted": True})
    calls = Replies(lambda request, attempt: "not json" if attempt == 1 else good)
    [found] = blind.label(*known, CONFIG, calls, 1)
    assert found.wanted and found.news == event_id and len(calls.requests) == 2
    text = json.dumps(calls.requests[0])
    assert not any(word in text for word in ("push", "pull", "story-9", "alerted", event_id))
    content = calls.requests[0]["messages"][0]["content"]
    assert content.count("</page>") == 1  # the page cannot close its own tag

    [failed] = blind.label(*known, CONFIG, Replies(lambda request, attempt: "{}"), 1)
    assert not failed.wanted and failed.reason == blind.NO_ANSWER and failed.news is None


def test_wanted_pages_about_one_event_become_one_piece_of_news():
    events = events_of(*(page(f"n.example/{i}", i, f"Title {i}", f"Text {i}.") for i in range(4)))
    order = sorted(events, key=lambda e: events[e].time_seen)
    chosen = [blind.Pair("m", e, f"story-{e}", True) for e in reversed(order)]
    monitors = {"m": ACME.model_copy(update={"monitor_id": "m"})}
    replies = iter(['{"groups": [[1, 2]]}', '{"groups": [[2, 1], [3]]}'])  # the first lacks 3

    def reply(request, attempt):
        if request["system"] == blind.GROUP_SYSTEM:
            return next(replies)
        content = request["messages"][0]["content"]
        return json.dumps({"reason": "", "wanted": "Title 3" not in content})

    labels = blind.label(chosen, monitors, events, CONFIG, Replies(reply), 2)
    news = {x.event_id: x.news for x in labels}
    assert news == {order[0]: order[0], order[1]: order[0], order[2]: order[2], order[3]: None}
    options = {"bootstrap_samples": 10, "confidence": 0.9, "seed": 1}
    truth = blind.as_labels(labels)
    assert metrics.score([], truth, {"m"}, **options).recall.total == 2
    control = labels[0].model_copy(update={"event_id": "c", "alerted": False, "wanted": True})
    assert blind.as_labels([*labels, control]) == truth


def test_the_gate_curve_counts_the_pages_judged_for_each_story_kept(run):
    [scored, *_] = [r for r in run.records if r.type == "candidate_scored"]

    def pair(event, score):
        fields = {"event_id": event, "monitor_id": "m", "path": "pull_gated", "score": score}
        return scored.model_copy(update=fields)

    def wanted(event, news, value=True):
        fields = {"monitor_id": "m", "event_id": event, "story_id": event, "reason": ""}
        return blind.BlindLabel(**fields, alerted=True, wanted=value, news=news)

    records = [pair(f"e{score}", score) for score in (9, 8, 5, 4, 1)]
    labels = [wanted("e8", "a"), wanted("e4", "a"), wanted("e1", "b"), wanted("e9", "c", False)]
    labels.append(wanted("unseen", "d"))  # cut before the gate, so no cut keeps it
    assert report.gate_curve(records, labels, {"m"}) == [(1, 2), (2, 5)]
    # A monitor without any wanted page still costs judge calls.
    silent = pair("e9", 9).model_copy(update={"monitor_id": "silent"})
    assert report.gate_curve([*records, silent], labels, {"m", "silent"}) == [(1, 3), (2, 6)]


def test_the_report_agrees_with_the_run_and_states_its_scope(run):
    blind.save(labelled(run), run.folder)
    result = report.collect(run, PRICES)
    assert result.scale == pytest.approx(10)
    ops = result.view.ops("pull_gated")
    prices = PRICES
    price = result.break_even("pull_gated")
    assert price is not None
    assert result.cost("pull_gated", price) == pytest.approx(result.cost("push", price))
    extra = result.cost("pull_gated", 2 * prices.search) - result.cost("pull_gated")
    assert extra == pytest.approx(ops["search"] * prices.search)
    judged = {op: n for op, n in result.view.ops("push").items() if op.startswith("judge_")}
    extra = result.cost("push", judging=3) - result.cost("push")
    assert extra == pytest.approx(2 * cost_model.total_cost(judged, prices))
    assert result.cost("push", factor=10) == pytest.approx(10 * result.cost("push"))

    text = report.markdown(result, result, "e1.png")
    for part in ("Stand-ins:", "10.0% sample", "bootstrap intervals", "Break-even", "`run`"):
        assert part in text, part
    assert all(limit in text for limit in report.LIMITS)
    assert columns(text, "Pooled recall") == ["1.00"] * 5
    assert columns(text, "Cost at $0.50 per 1,000 searches ")[0] == f"${result.cost('push'):.3g}"


def columns(text, name):
    row = next(line for line in text.splitlines() if line.startswith(f"| {name}"))
    return [cell.split()[0] for cell in row.split("|")[2:-1]]


def test_paths_with_different_recall_and_a_sampled_reference(tmp_path):
    news = page("acme.example/news", 10, "Acme AI closes round", FUNDING, key="acme-1")
    monitors = [ACME, QUAKE, ACME.model_copy(update={"monitor_id": "acme-2"})]
    config = fixed_config(pull={"ungated_sample": 2})
    result = runner.replay([FILLER, news, END], monitors, config)
    rundir.save(result, config, str(tmp_path), tmp_path / "run")
    run = rundir.load(tmp_path / "run")
    [shared, *_] = [a.monitor_id for a in run.alerts if a.path == "pull"]
    run.alerts[:] = [a for a in run.alerts if (a.path, a.monitor_id) != ("push", shared)]
    blind.save(labelled(run), run.folder)
    found = report.collect(run, PRICES)
    text = report.markdown(found, None, "e1.png")
    recall = dict(zip(("push", "pull_gated", "pull"), columns(text, "Pooled recall"), strict=True))
    total = found.wanted
    assert recall == {"push": f"{1 - 1 / total:.2f}", "pull_gated": "1.00", "pull": "1.00"}
    assert "**The target is missed.**" in text
    assert f"- against ungated pull: {-1 / total:+.2f}" in text
    assert columns(text, "Cost at $0.50 per 1,000 searches ")[2] == "sample"
    with pytest.raises(AssertionError, match="only a sample"):
        found.cost("pull")
    assert "Ungated pull ran for 2 of them" in text


def test_the_control_text_gives_the_size_and_the_upper_bound(run):
    labels = labelled(run)
    labels += [
        labels[0].model_copy(update={"event_id": f"c{i}", "alerted": False, "wanted": i == 0})
        for i in range(50)
    ]
    blind.save(labels, run.folder)
    text = report.markdown(replace(report.collect(run, PRICES), near_misses=2000), None, "e1.png")
    assert "turned down 2,000 pages" in text and "wanted 1." in text
    assert "below 9.1%, which is up to 183 pages" in text


def test_the_upper_bound_by_hand():
    assert metrics.upper_bound(0, 100, 0.95) == pytest.approx(1 - 0.05**0.01)
    assert metrics.upper_bound(3, 3, 0.95) == pytest.approx(1)


def test_an_ablation_with_other_labels_is_refused(run):
    blind.save(labelled(run), run.folder)
    result = report.collect(run, PRICES)
    with pytest.raises(ValueError, match="labelled apart"):
        report.markdown(result, replace(result, labels=result.labels[1:]), "e1.png")


def test_alerts_without_a_label_stop_the_report(run):
    blind.save(labelled(run)[:1], run.folder)
    with pytest.raises(ValueError, match="have no label"):
        report.collect(run, PRICES)


def test_without_labels_the_report_says_so(run):
    assert "no labels" in report.markdown(report.collect(run, PRICES), None, "e1.png")


def test_the_chart_draws(run, tmp_path):
    blind.save(labelled(run), run.folder)
    report.draw(report.collect(run, PRICES), tmp_path / "e1.png")
    assert (tmp_path / "e1.png").stat().st_size > 10_000


def test_a_run_without_gated_pull_is_refused(tmp_path):
    result = runner.replay([FILLER, END], [ACME], fixed_config(), ["push"])
    rundir.save(result, fixed_config(), str(tmp_path), tmp_path / "run")
    with pytest.raises(ValueError, match="needs push and gated pull"):
        report.collect(rundir.load(tmp_path / "run"), PRICES)


def test_an_older_run_loads_unless_it_lacks_a_pipeline_setting(run):
    path = run.folder / "config.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    del saved["eval"]["blind"], saved["prices"]["search_compute"]
    saved["prices"]["search"] = 0.123
    path.write_text(json.dumps(saved), encoding="utf-8")
    loaded = rundir.load(run.folder).config
    assert loaded.eval.blind == CONFIG and loaded.prices.search == 0.123
    del saved["match"]["top_k"]
    path.write_text(json.dumps(saved), encoding="utf-8")
    with pytest.raises(ValueError, match="top_k"):
        rundir.load(run.folder)
