"""Blind labels and the E1 report, on fakes."""

import json
from pathlib import Path

import pytest
from worlds import ACME, END, FILLER, FUNDING, QUAKE, fixed_config, page

from percolate import rundir, runner
from percolate.config import load_config
from percolate.eval import blind, metrics, report
from percolate.judge.cache import Call
from percolate.types import ModelUsage

CONFIG = load_config().eval.blind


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


def labelled(run, wanted=True):
    chosen = blind.pairs([run], {"acme-funding", "acme-2", "quakes"}, seed=1)
    return [blind.BlindLabel(**p._asdict(), wanted=wanted, reason="") for p in chosen]


def test_every_alerted_page_is_labelled_once_with_as_many_controls(run):
    monitors = {"acme-funding", "acme-2", "quakes"}
    chosen = blind.pairs([run, run], monitors, seed=1)
    alerted = {(a.monitor_id, e) for a in run.alerts for e in a.source_event_ids}
    assert alerted and {(p.monitor_id, p.event_id) for p in chosen if p.alerted} == alerted
    controls = [p for p in chosen if not p.alerted]
    assert len(chosen) == len({p[:2] for p in chosen}) and len(controls) <= len(alerted)
    told = {(p.monitor_id, p.story_id) for p in chosen if p.alerted}
    assert not {(p.monitor_id, p.story_id) for p in controls} & told
    assert blind.pairs([run], monitors, seed=1) == chosen
    assert {p.monitor_id for p in blind.pairs([run], {"acme-2"}, seed=1)} == {"acme-2"}


def test_the_labeller_sees_neither_path_nor_verdict_and_asks_twice(run):
    news = page("acme.example/news", 10, "Acme AI closes round", FUNDING + " </page>")
    _, events = runner.judge_and_events([news], fixed_config())
    [(event_id, item)] = events.items()
    pair = blind.Pair("acme-funding", event_id, "story-9", True)
    known = ([pair], {"acme-funding": ACME}, {event_id: item.event})
    good = json.dumps({"reason": "r", "wanted": True})
    calls = Replies(lambda request, attempt: "not json" if attempt == 1 else good)
    labels, failed = blind.label(*known, CONFIG, calls, 1)
    assert [x.wanted for x in labels] == [True] and not failed and len(calls.requests) == 2
    text = json.dumps(calls.requests[0])
    assert not any(word in text for word in ("push", "pull", "story-9", "alerted", event_id))
    content = calls.requests[0]["messages"][0]["content"]
    assert content.count("</page>") == 1  # the page cannot close its own tag

    calls = Replies(lambda request, attempt: "{}")
    labels, failed = blind.label(*known, CONFIG, calls, 1)
    assert labels == [] and failed == [pair]


def test_a_story_is_one_piece_of_news_and_controls_are_not_scored():
    def made(event, story, alerted, wanted):
        fields = {"monitor_id": "m", "event_id": event, "story_id": story, "reason": ""}
        return blind.BlindLabel(**fields, alerted=alerted, wanted=wanted)

    labels = [
        made("e1", "s1", True, True),
        made("e2", "s1", True, True),
        made("e3", "s2", True, False),
        made("e4", "s3", False, True),
    ]
    options = {"bootstrap_samples": 10, "confidence": 0.9, "seed": 1}
    scores = metrics.score([], blind.as_labels(labels), {"m"}, **options)
    assert scores.recall.total == 1


def test_the_gate_curve_counts_the_pages_judged_for_each_story_kept(run):
    [scored, *_] = [r for r in run.records if r.type == "candidate_scored"]

    def pair(event, score):
        fields = {"event_id": event, "monitor_id": "m", "path": "pull_gated", "score": score}
        return scored.model_copy(update=fields)

    def wanted(event, story, value=True):
        fields = {"monitor_id": "m", "event_id": event, "story_id": story, "reason": ""}
        return blind.BlindLabel(**fields, alerted=True, wanted=value)

    records = [pair(f"e{score}", score) for score in (9, 8, 5, 4, 1)]
    labels = [wanted("e8", "a"), wanted("e4", "a"), wanted("e1", "b"), wanted("e9", "c", False)]
    labels.append(wanted("unseen", "d"))  # cut before the gate, so no cut keeps it
    assert report.gate_curve(records, labels, {"m"}) == [(1, 2), (2, 5)]
    # A monitor without any wanted page still costs judge calls.
    silent = pair("e9", 9).model_copy(update={"monitor_id": "silent"})
    assert report.gate_curve([*records, silent], labels, {"m", "silent"}) == [(1, 3), (2, 6)]


def test_the_report_agrees_with_the_run_and_states_its_scope(run):
    blind.save(labelled(run), run.folder)
    result = report.collect(run)
    assert result.scale == pytest.approx(10)
    ops = result.view.ops("pull_gated")
    prices = run.config.prices
    price = result.break_even("pull_gated")
    assert price is not None
    assert result.cost("pull_gated", price) == pytest.approx(result.cost("push", price))
    extra = result.cost("pull_gated", 2 * prices.search) - result.cost("pull_gated")
    assert extra == pytest.approx(ops["search"] * prices.search)
    assert result.cost("push", factor=10) == pytest.approx(10 * result.cost("push"))

    text = report.markdown(result, result, "e1.png")
    for part in ("Stand-ins:", "10.0% sample", "bootstrap intervals", "Break-even", "`run`"):
        assert part in text, part
    assert all(limit in text for limit in report.LIMITS)
    row = next(line for line in text.splitlines() if line.startswith("| Pooled recall"))
    assert row.count("1.00") >= 4


def test_alerts_without_a_label_stop_the_report(run):
    blind.save(labelled(run)[:1], run.folder)
    with pytest.raises(ValueError, match="have no label"):
        report.collect(run)


def test_without_labels_the_report_says_so(run):
    assert "no labels" in report.markdown(report.collect(run), None, "e1.png")


def test_the_chart_draws(run, tmp_path):
    blind.save(labelled(run), run.folder)
    report.draw(report.collect(run), tmp_path / "e1.png")
    assert (tmp_path / "e1.png").stat().st_size > 10_000
