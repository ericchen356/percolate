"""Blind labels and the E1 report, on fakes."""

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner
from worlds import ACME, END, FILLER, FUNDING, QUAKE, fixed_config, page

from percolate import ledger, rundir, runner
from percolate.cli import app
from percolate.config import ROOT, load_config
from percolate.eval import blind, chart, metrics, report
from percolate.judge.cache import Call
from percolate.push import calibrate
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


def test_the_gate_curve_counts_and_prices_the_pages_for_each_piece_of_news_kept(run):
    [scored, *_] = [r for r in run.records if r.type == "candidate_scored"]
    [judged, *_] = [r for r in run.records if r.type == "judged"]
    model = CONFIG.model
    dollar = {f"judge_in:{model}": round(1e6 / PRICES.judge_per_mtok[model].input)}

    def pair(event, score, monitor="m"):
        fields = {"event_id": event, "monitor_id": monitor, "path": "pull_gated", "score": score}
        return scored.model_copy(update={**fields, "passed": score >= 8})

    def paid(event, dollars, path, monitor="m"):
        ops = {op: n * dollars for op, n in dollar.items()}
        fields = {"event_id": event, "monitor_id": monitor, "path": path, "ops": ops}
        return judged.model_copy(update=fields)

    def wanted(event, news, value=True):
        fields = {"monitor_id": "m", "event_id": event, "story_id": event, "reason": ""}
        return blind.BlindLabel(**fields, alerted=True, wanted=value, news=news)

    def curve(records, compared):
        found = report.gate_curve(records, labels, {"m"}, compared, PRICES)
        return [(c.kept, c.pages, c.judging and tuple(map(round, c.judging))) for c in found]

    labels = [wanted("e8", "a"), wanted("e4", "a"), wanted("e1", "b"), wanted("e9", "c", False)]
    labels.append(wanted("unseen", "d"))  # cut before the gate, so no threshold keeps it
    records = [pair(f"e{score}", score) for score in (9, 8, 5, 4, 1)]
    records += [paid("e9", 2, "pull_gated"), paid("e8", 4, "pull_gated")]
    assert curve(records, {"m"}) == [(1, 2, (0, 0)), (2, 5, None)]  # nothing known of the rest
    # Three added pages. Ungated pull judged two of them, one twice, for $3 on average.
    records += [paid("e5", 1, "pull"), paid("e4", 2, "pull"), paid("e4", 3, "pull")]
    # The third was put off by the cap, so its cost is not known.
    shared = scored.model_dump(include=set(ledger.Base.model_fields) - {"type"})
    late = {"event_id": "e1", "monitor_id": "m", "path": "pull", "ops": {}}
    records.append(
        ledger.JudgeSkipped.model_validate(
            {**shared, **late, "reason": "over_cap", "copy_group": "e1"}
        )
    )
    assert curve(records, {"m"}) == [(1, 2, (0, 0)), (2, 5, (9, 9))]
    # Another monitor adds a page. Its page of today costs $15, so the mean is $7 against $3.
    records += [pair("e9", 9, "n"), pair("e2", 2, "n"), paid("e9", 15, "pull_gated", "n")]
    assert curve(records, {"m", "n"}) == [(1, 2, (0, 0)), (2, 5, (12, 28))]
    # A stricter threshold saves what the lost pages cost.
    labels[:] = [wanted("e9", "a")]
    assert curve(records, {"m", "n"}) == [(1, 1, (-4, -4))]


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
    extra = result.cost("push", factor=10, judging=3) - result.cost("push", factor=10)
    assert extra == pytest.approx(30)
    assert result.cost("push", factor=10) == pytest.approx(10 * result.cost("push"))

    text = report.markdown(result, result, "e1.png")
    for part in ("Stand-ins:", "10.0% sample", "bootstrap intervals", "Break-even", "`run`"):
        assert part in text, part
    assert all(limit in text for limit in report.LIMITS)
    assert "cannot say which monitors" in text  # this run used a fake calibrator
    assert columns(text, "Pooled recall") == ["1.00"] * 5
    for name, price in (("$0.50", prices.search), ("$0.00006", prices.search_compute)):
        costs = [f"${result.cost(path, price):.3g}" for path in ("push", "pull_gated", "pull")]
        assert columns(text, f"Cost at {name} per 1,000 searches ")[:3] == costs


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
    sent = len([a for a in run.alerts if a.path == "push"])
    assert f"The average over all 3 is {sent / 3 * 2:.0f} per 2 monitors" in text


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


@pytest.mark.parametrize(
    ("pages", "paths"), [([FILLER, END], ["push"]), ([FILLER], ["push", "pull_gated"])]
)
def test_a_run_without_gated_pull_or_without_a_time_span_is_refused(tmp_path, pages, paths):
    result = runner.replay(pages, [ACME], fixed_config(), paths)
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
    refused = CliRunner().invoke(app, ["invariants", str(run.folder)])
    assert refused.exit_code == 2 and "top_k" in refused.output


def test_the_report_command_uses_the_prices_of_today(run, tmp_path):
    path = run.folder / "config.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    saved["prices"]["search"] = 0.123
    path.write_text(json.dumps(saved), encoding="utf-8")
    made = CliRunner().invoke(app, ["report", str(run.folder), "--out", str(tmp_path / "out")])
    assert made.exit_code == 0, made.output
    text = (tmp_path / "out" / "e1.md").read_text(encoding="utf-8")
    assert "Cost at $0.50 per 1,000 searches" in text and "$123" not in text


def test_prices_are_not_rounded_to_whole_dollars():
    assert [chart.dollars(x) for x in (1.5, 2, 1000, 0.5, 0.00006)] == [
        *("$1.50", "$2", "$1,000", "$0.50", "$0.00006")
    ]


def test_the_report_names_the_fitting_monitors_and_refuses_the_reference(
    run, tmp_path, monkeypatch
):
    folder = tmp_path / "configs/calibration"
    folder.mkdir(parents=True)
    config = load_config()
    fitted = calibrate.load(ROOT / config.rerank.calibration, config)
    [start, *_] = [r for r in run.records if r.type == "run_started"]
    run.records[:] = [start.model_copy(update={"calibration": fitted.hash})]
    monkeypatch.setattr(report, "ROOT", tmp_path)
    view = SimpleNamespace(shared={"shared"}, compared={"shared", "costed"})

    def text(*monitors):
        file = fitted.model_copy(update={"monitors": monitors})
        (folder / "x.json").write_text(file.model_dump_json(), encoding="utf-8")
        return report._threshold(run, view)  # type: ignore[arg-type]

    assert "fitted on 1 monitors" in text("apart") and "as well" not in text("apart")
    assert "cover 1 of the fitting monitors as well" in text("apart", "costed")
    with pytest.raises(ValueError, match="1 monitors of the reference"):
        text("apart", "shared")
    assert "cannot say which monitors" in text()  # a file from before the IDs were kept
    (folder / "x.json").unlink()
    assert "cannot say which monitors" in report._threshold(run, view)  # type: ignore[arg-type]


def test_a_pair_costs_what_it_cost_with_the_cross_encoder_of_the_run(run):
    other = PRICES.model_copy(update={"ce_pair": 1.0})
    assert report.collect(run, other).prices.ce_pair == run.config.prices.ce_pair


def test_recall_can_be_scored_against_a_push_run_with_a_looser_gate(run, tmp_path):
    news = page("acme.example/news", 10, "Acme AI closes round", FUNDING, key="acme-1")
    monitors = [QUAKE, ACME.model_copy(update={"monitor_id": "acme-2"})]
    loose = fixed_config(rerank={"tau": 0}, components={"calibrator": "fake"})

    def saved(config, name, paths=("push",)):
        result = runner.replay([FILLER, news, END], monitors, config, paths)
        rundir.save(result, config, str(tmp_path), tmp_path / name)
        return rundir.load(tmp_path / name)

    pool = saved(loose, "pool")
    run.alerts[:] = [a for a in run.alerts if a.monitor_id != "acme-2" or a.path == "pull_gated"]
    chosen = blind.pairs([run, pool], {"acme-2", "quakes"}, 100, seed=1)
    labels = [
        blind.BlindLabel(**p._asdict(), wanted=p.alerted, reason="", news=p.event_id)
        for p in chosen
    ]
    blind.save(labels, run.folder)
    found = report.collect(run, PRICES, pool)
    assert found.view.shared == {"acme-2", "quakes"}  # acme-funding is not in the pool
    recall = found.paths["push"].recall
    assert recall is not None and recall.total == found.wanted and recall.hits < recall.total
    text = report.markdown(found, None, "e1.png")
    assert "monitors that the pool covers" in text and "- against the loose gate: -" in text
    assert "run `pool`" in text and "**The target is missed.**" in text

    blind.save(labels[1:], run.folder)
    with pytest.raises(ValueError, match="have no label"):
        report.collect(run, PRICES, pool)
    blind.save(labels, run.folder)
    other = replace(pool, records=[r for r in pool.records if r.type != "event_ingested"])
    with pytest.raises(ValueError, match="other pages"):
        report.collect(run, PRICES, other)
    apart = [r for r in pool.records if r.type != "monitor_routed"]
    with pytest.raises(ValueError, match="no monitor in common"):
        report.collect(run, PRICES, replace(pool, records=apart))
    (run.folder / blind.FILE).unlink()
    with pytest.raises(ValueError, match="needs labels"):
        report.collect(run, PRICES, pool)
    blind.save(labels, run.folder)
    with pytest.raises(ValueError, match="push alone"):
        report.collect(run, PRICES, saved(loose, "both", ("push", "pull_gated")))
    with pytest.raises(ValueError, match="stricter similarity cut"):
        strict = fixed_config(components={"calibrator": "fake"}, match={"min_score": 0.99})
        report.collect(run, PRICES, saved(strict, "strict"))


def test_repeated_alerts_about_one_piece_of_news_are_counted():
    def alert(event, monitor="m"):
        return SimpleNamespace(monitor_id=monitor, source_event_ids=(event,))

    def told(event, news, monitor="m"):
        fields = {"monitor_id": monitor, "event_id": event, "story_id": event, "reason": ""}
        return blind.BlindLabel(**fields, alerted=True, wanted=news is not None, news=news)

    labels = [told("a", "a"), told("b", "a"), told("c", "c"), told("x", None), told("a", "a", "n")]
    alerts = [alert("a"), alert("b"), alert("c"), alert("x"), alert("a", "n")]
    assert report._repeats(alerts, labels) == (4, 1)
