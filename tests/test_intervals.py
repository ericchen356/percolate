"""What `percolate intervals` measures on replays of gated pull, on fakes."""

import pytest
from typer.testing import CliRunner
from worlds import ACME, END, FILLER, FUNDING, QUAKE, fixed_config, page

from percolate import ledger, rundir, runner
from percolate.cli import app
from percolate.config import load_config
from percolate.eval import blind, compare, cost_model, intervals
from percolate.eval.sweep import search_compute

CONFIG = load_config()
# Four pages about four events that Acme's monitor wants. The first run comes before most of them.
PAGES = tuple(
    page(f"{name}.example/news", 10 + i, f"Acme AI raises funding {name}", f"{FUNDING}\n{text}")
    for i, (name, text) in enumerate(
        {
            "alpha": "Pension funds from Norway joined the deal after months of quiet talks.",
            "beta": "Its rival in Berlin shut down last week, leaving many customers stranded.",
            "gamma": "Regulators in Brussels must still approve how voting rights are shared out.",
            "delta": "Robots made by the firm already sort parcels at forty European airports.",
        }.items()
    )
)


@pytest.fixture
def save(tmp_path):
    (tmp_path / "sampling.json").write_text('{"fraction": 0.1}', encoding="utf-8")

    def make(name, paths, **pull):
        # A story per page, so that no fact already sent holds an alert back.
        config = fixed_config(pull=pull, stories={"cluster_similarity": 0.999})
        result = runner.replay([FILLER, *PAGES, END], [ACME, QUAKE], config, paths)
        rundir.save(result, config, str(tmp_path), tmp_path / name)
        return rundir.load(tmp_path / name)

    return make


@pytest.fixture
def base(save):
    run = save("base", ["push", "pull_gated"])
    ids = [r.event_id for r in run.records if r.type == "event_ingested" and r.path == "push"][1:5]
    fields = {"monitor_id": ACME.monitor_id, "story_id": "s", "alerted": True, "reason": ""}
    blind.save(
        [blind.BlindLabel(**fields, event_id=e, wanted=True, news=e) for e in ids], run.folder
    )
    return run


def measure(base, run, whole_feed=False):
    return intervals.measure(base, run, base, CONFIG, whole_feed=whole_feed)


def test_the_same_searches_find_what_push_finds(base):
    row = measure(base, base)
    assert (row.found, row.push_found, row.wanted) == (4, 4, 4)
    assert (row.scored, row.passed, row.alerted) == (1, 1, 1)
    assert row.factor == 1 and row.difference.value == 0
    assert row.push_usd > 0


def test_a_search_with_fewer_results_reads_and_finds_less(base, save):
    # Two results in all: one on the first run and one on the last.
    limits = {"first_run_candidates": 1, "later_run_candidates": 1, "interval_minutes": 1440}
    row = measure(base, save("few", ["pull_gated"], **limits))
    assert row.found < row.push_found and row.scored < 1 and row.passed < 1 and row.alerted < 1
    assert row.difference.value == pytest.approx((row.found - 4) / 4)


def test_at_the_whole_feed_the_work_follows_the_news_and_the_searches_do_not(base, save):
    """D-030. The run does not say by what its limits were divided, so the caller has to."""
    run = save("full", ["pull_gated"], first_run_candidates=2, later_run_candidates=5)
    row, same = measure(base, run, whole_feed=True), measure(base, base)
    assert measure(base, run).factor == 1
    assert row.factor == pytest.approx(10)
    assert row.push_usd == pytest.approx(10 * same.push_usd)
    free = CONFIG.model_copy(update={"prices": CONFIG.prices.model_copy(update={"search": 0})})
    work = intervals.measure(base, run, base, free, whole_feed=True).pull_usd
    searches = run.summary["paths"]["pull_gated"]["ops"]["search"]
    assert row.pull_usd == pytest.approx(work + searches * CONFIG.prices.search)
    # The index holds ten times the pages, so its searches take ten times as long.
    compute = search_compute(compare.View(base), CONFIG.prices, 60, 10)
    assert row.pull_compute_usd == pytest.approx(work + searches * compute)
    assert row.even_at == pytest.approx((row.push_usd - work) / searches)


def test_runs_with_another_gate_or_other_news_are_refused(base, save):
    other = save("other", ["pull_gated"])
    rerank = other.config.rerank.model_copy(update={"tau": 0.9})
    looser = rundir.Run(
        **{**vars(other), "config": other.config.model_copy(update={"rerank": rerank})}
    )
    with pytest.raises(ValueError, match="rerank"):
        measure(base, looser)
    elsewhere = rundir.Run(**{**vars(other), "summary": {**other.summary, "fixture": "x"}})
    with pytest.raises(ValueError, match="fixture"):
        measure(base, elsewhere)
    with pytest.raises(ValueError, match="push"):
        measure(other, base)
    # The same settings, but another stage did the work.
    parts = {**other.summary["components"], "judge": "real"}
    swapped = rundir.Run(**{**vars(other), "summary": {**other.summary, "components": parts}})
    with pytest.raises(ValueError, match="components"):
        measure(base, swapped)
    records = [
        r.model_copy(update={"calibration": "refitted"}) if r.type == "run_started" else r
        for r in other.records
    ]
    with pytest.raises(ValueError, match="calibration"):
        measure(base, rundir.Run(**{**vars(other), "records": records}))


def test_pull_without_the_gate_is_a_row_of_its_own(base, save):
    run = save("open", ["pull"])
    row = measure(base, run)
    assert not row.gated and measure(base, base).gated
    # It sends every page of the window to the judge, and no gate is paid for.
    assert row.found == 4 and (row.passed, row.alerted) == (1, 1)
    ops = run.summary["paths"]["pull"]["ops"]
    assert "ce_pair" not in ops and ops["judge_call"] > 0
    assert row.pull_usd == pytest.approx(cost_model.total_cost(ops, CONFIG.prices))
    both = save("both", ["pull", "pull_gated"])
    assert measure(base, both).gated, "the headline is gated pull (D-013)"


def test_pull_without_the_gate_reads_what_the_judge_got(base, save):
    limits = {"first_run_candidates": 1, "later_run_candidates": 1, "interval_minutes": 1440}
    run = save("few", ["pull"], **limits)
    judged = {
        (r.monitor_id, r.event_id)
        for r in run.records
        if r.type == "judged" or (r.type == "judge_skipped" and r.reason == "near_copy")
    }
    passed = {
        (r.monitor_id, r.event_id)
        for r in base.records
        if r.type == "candidate_scored" and r.path == "push" and r.passed
    }
    row = measure(base, run)
    assert row.passed == pytest.approx(len(judged & passed) / len(passed)) and row.passed < 1
    assert row.found < 4


def test_without_the_gate_news_before_the_last_run_is_told_apart(base, save):
    assert measure(base, save("open", ["pull"])).found_last == 0
    slow = {"first_run_candidates": 10, "max_judged_per_run": 1, "interval_minutes": 120}
    assert 0 < measure(base, save("slow", ["pull"], **slow)).found_last < 4


def test_a_near_copy_was_read_too(base, save):
    """Without the gate there is no score to show it, and the judge was not asked."""
    run = save("open", ["pull"])
    judged = next(
        r
        for r in run.records
        if r.type == "judged"
        and r.monitor_id == ACME.monitor_id
        and r.event_id in {x.event_id for x in blind.load(base.folder) or []}
    )
    story = {"story_id": "s", "copy_group": "c"}
    keys = {"path": "pull", "at": judged.at, **story}
    keys |= {"monitor_id": judged.monitor_id, "event_id": judged.event_id}

    def passed(reason):
        skipped = ledger.JudgeSkipped(**keys, reason=reason)
        records = [skipped if r is judged else r for r in run.records]
        return measure(base, rundir.Run(**{**vars(run), "records": records})).passed

    assert passed("near_copy") == 1 > passed("over_cap")


def test_a_sample_of_the_monitors_has_no_cost(base, save):
    """D-029: the sample is a recall reference."""
    with pytest.raises(ValueError, match="on a sample"):
        measure(base, save("sample", ["pull"], ungated_sample=1))


def test_labels_have_to_cover_the_monitors_that_are_priced(base, save, tmp_path):
    config = fixed_config()
    result = runner.replay([FILLER, *PAGES, END], [ACME], config, ["push"])
    rundir.save(result, config, str(tmp_path), tmp_path / "one")
    blind.save(blind.load(base.folder), tmp_path / "one")
    with pytest.raises(ValueError, match="1 of the 2 monitors"):
        intervals.measure(base, base, rundir.load(tmp_path / "one"), CONFIG)


def test_news_that_waited_for_the_last_run_is_counted(base, save):
    """One page per run goes to the judge, and only the last run has no cap (D-025)."""
    slow = {"first_run_candidates": 10, "max_judged_per_run": 1, "interval_minutes": 120}
    row = measure(base, save("slow", ["pull_gated"], **slow))
    assert row.found == 4 and 0 < row.found_last < 4
    assert measure(base, base).found_last == 0


def test_the_delay_is_that_of_the_alerts(base):
    waited = [
        r.latency_s for r in base.records if r.type == "alert_sent" and r.path == "pull_gated"
    ]
    row = measure(base, base)
    assert row.delay_s is not None and min(waited) <= row.delay_s[0] <= row.delay_s[1]
    assert row.delay_s[1] <= max(waited)


def test_an_alert_without_a_label_is_shown(base, save):
    labels = blind.load(base.folder)
    blind.save(labels[1:], base.folder)
    row = measure(base, save("again", ["pull_gated"]))
    assert (row.found, row.unlabelled) == (3, 1)


def test_the_command_shows_costs_next_to_what_is_found(base, save):
    few = save("few", ["pull_gated"], later_run_candidates=1, first_run_candidates=1)
    args = ["intervals", str(base.folder), "--labels", str(base.folder)]
    args += ["--whole-feed", str(few.folder)]
    shown = CliRunner().invoke(app, args)
    assert shown.exit_code == 0, shown.output
    assert "FAKE COMPONENTS" in shown.output
    lines = {line.split()[0]: line for line in shown.output.splitlines() if line}
    assert "whole feed" in lines["few"] and "sampled" in lines["base"]
    bad = CliRunner().invoke(app, ["intervals", str(few.folder), "--labels", str(base.folder)])
    assert bad.exit_code == 2 and "push" in bad.output
