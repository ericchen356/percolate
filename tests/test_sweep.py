"""The crossover sweep (E2) against hand-computed values and against the run it is read from."""

from datetime import datetime, timedelta

import pytest
from typer.testing import CliRunner
from worlds import ACME, END, FILLER, FUNDING, QUAKE, at, fixed_config, page

from percolate import rundir, runner
from percolate.cli import app
from percolate.config import load_config
from percolate.eval import compare, cost_model
from percolate.eval.sweep import Sweep, reach, search_compute, with_timed_lookup
from percolate.eval.sweep import report as sweep_report
from percolate.pull.cron import CronScheduler

CONFIG = load_config()
PRICES = CONFIG.prices.model_copy(
    update={"search": 0.01, "embed_passage": 1.0, "ann_per_million_vectors": 1e6, "ce_pair": 5.0}
)
# Two monitors, hourly. Per monitor: 3 vectors compared, 1 pair on both paths, 10 searches.
PUSH = {"embed_passage": 7, "embed_monitor": 2, "ann_comparison": 6, "ce_pair": 2}
PULL = {"index_passage": 7, "embed_monitor": 2, "ce_pair": 2, "search": 20}


def sweep(push=PUSH, pull=PULL):
    return Sweep(push=push, pull=pull, monitors=2, interval_minutes=60, prices=PRICES)


def test_costs_by_hand():
    s = sweep()
    # Pages are embedded once, however many monitors there are. The rest grows with them.
    assert s.cost("push", 4) == pytest.approx(7 + 4 * (3 + 5))
    assert s.cost("pull_gated", 4, 60, 0.5) == pytest.approx(4 * (5 + 10 * 0.5))
    assert s.cost("pull_gated", 4, 15, 0.5) == pytest.approx(4 * (5 + 40 * 0.5))
    assert s.cost("pull_gated", 4, 60, 0.5, index_charged=True) == pytest.approx(7 + 40)


def test_push_is_cheaper_from_the_crossover_on_and_not_before():
    s = sweep()
    for interval, price in ((60, 0.5), (60, 0.31), (15, 0.1), (60, 1.0)):
        first = s.crossover(interval, price)
        assert first is not None
        assert s.cost("push", first) < s.cost("pull_gated", first, interval, price)
        if first > 1:
            before = first - 1
            assert s.cost("push", before) >= s.cost("pull_gated", before, interval, price)
    assert s.crossover(60, 0.5) == 4  # 7 / (5 - 3) = 3.5
    assert s.crossover(60, 1.0) == 2  # 7 / (10 - 3) = 1, where both cost the same


def test_a_search_cheaper_than_the_lookup_never_pays_for_push():
    assert sweep().crossover(60, 0.3) is None  # equal per monitor, so push never catches up
    assert sweep().crossover(60, 0.2, index_charged=True) is None
    # If pull embeds the pages too, only searches and lookups differ.
    assert sweep().crossover(60, 0.5, index_charged=True) == 1


def test_rounding_does_not_make_a_crossover():
    """A lookup of 0.3 against three searches of 0.1, which add up to a little more than 0.3."""
    prices = PRICES.model_copy(update={"ann_per_million_vectors": 0.3 * 1e6})
    push, pull = {"embed_passage": 7, "ann_comparison": 1}, {"search": 3}
    s = Sweep(push=push, pull=pull, monitors=1, interval_minutes=60, prices=prices)
    assert 3 * 0.1 > 0.3
    assert s.crossover(60, 0.1) is None


@pytest.fixture
def run(tmp_path):
    news = page("acme.example/news", 10, "Acme AI closes round", FUNDING)
    monitors = [ACME, QUAKE, ACME.model_copy(update={"monitor_id": "acme-2"})]
    config = fixed_config()
    result = runner.replay([FILLER, news, END], monitors, config)
    (tmp_path / "sampling.json").write_text('{"fraction": 0.1}', encoding="utf-8")
    rundir.save(result, config, str(tmp_path), tmp_path / "run")
    return rundir.load(tmp_path / "run")


def test_the_run_itself_costs_what_compare_says(run):
    view = compare.View(run)
    minutes = run.config.pull.interval_minutes
    for factor in (1, 10):
        s = Sweep.of(compare.View(run), CONFIG.prices, factor)
        for path in ("push", "pull_gated"):
            ops = cost_model.at_change_rate(view.ops(path), factor)
            expected = cost_model.total_cost(ops, CONFIG.prices)
            assert expected > 0
            assert s.cost(path, 3, minutes, CONFIG.prices.search) == pytest.approx(expected)
    # Without a factor it stands for the whole feed (D-030).
    whole, tenfold = (Sweep.of(view, CONFIG.prices, factor) for factor in (None, 10))
    assert whole.push == tenfold.push and whole.pull == tenfold.pull


def test_a_path_that_ran_a_sample_has_no_cost(tmp_path):
    news = page("acme.example/news", 10, "Acme AI closes round", FUNDING)
    monitors = [ACME, QUAKE, ACME.model_copy(update={"monitor_id": "acme-2"})]
    config = fixed_config(pull={"ungated_sample": 1})
    rundir.save(runner.replay([news, END], monitors, config), config, str(tmp_path), tmp_path / "r")
    run = rundir.load(tmp_path / "r")
    with pytest.raises(ValueError, match="sample"):
        Sweep.of(compare.View(run), CONFIG.prices, rival="pull")
    assert Sweep.of(compare.View(run), CONFIG.prices).monitors == 3


@pytest.mark.parametrize("minutes", CONFIG.eval.sweep.intervals_minutes)
def test_searches_follow_the_interval_as_the_scheduler_does(minutes):
    """The sweep divides the window by the interval. The schedule has to agree on average."""
    monitors = [ACME.model_copy(update={"monitor_id": f"m{i}"}) for i in range(400)]
    end = at(0) + timedelta(hours=48)
    scheduler = CronScheduler(timedelta(minutes=minutes), seed=7)
    charged = sum(run.at <= end for run in scheduler.runs(monitors, at(0), end))
    assert charged / len(monitors) == pytest.approx(48 * 60 / minutes, rel=0.03)


def test_pull_reads_no_more_than_its_searches_return(run):
    view = compare.View(run)
    pull = run.config.pull
    start, end = (datetime.fromisoformat(at) for at in run.summary["window"])
    hours = (end - start) / timedelta(hours=1)
    # Two monitors have one page behind the gate each.
    most = pull.first_run_candidates + pull.later_run_candidates * hours
    assert reach(view, 60, 1) == reach(view, 60, most) == 1
    assert reach(view, 60, 4 * most) == pytest.approx(1 / 4)
    assert reach(view, 30, 4 * most) > 1 / 4


def test_no_monitors_is_an_error_and_not_a_crash(run):
    run.records[:] = [r for r in run.records if r.type != "monitor_routed"]
    with pytest.raises(ValueError, match="no push-type monitors"):
        Sweep.of(compare.View(run), CONFIG.prices)


def test_unequal_work_is_marked_and_gets_no_saving(run):
    assert "not equal work" not in sweep_report(run, CONFIG).split("cost of")[1]
    (run.folder.parent / "sampling.json").write_text('{"fraction": 0.0001}', encoding="utf-8")
    tables = sweep_report(run, CONFIG).split("cost of")
    assert " !" in tables[0]
    assert "not equal work" in tables[1]


def test_the_command_says_what_the_numbers_stand_for(run):
    result = CliRunner().invoke(app, ["sweep", str(run.folder)])
    assert result.exit_code == 0, result.output
    text = result.output
    assert "FAKE COMPONENTS" in text and "3 push-type monitors" in text
    assert "at 10 times the change rate" in text
    sampled = CliRunner().invoke(app, ["sweep", str(run.folder), "--sampled"]).output
    assert "at 1 times the change rate" in sampled
    assert "extrapolated" in text and "100,000 *" in text
    assert "push saves" in text and "3 hours" in text


def test_measured_compute_grows_with_the_index_and_with_the_monitors(run):
    """3 pages in 3 hours, and searches that look back 48 hours."""
    prices = CONFIG.prices.model_copy(
        update={"search_compute_per_page": 2.0, "lookup_compute_per_monitor": 5.0}
    )
    view = compare.View(run)
    for factor in (1, 10):
        assert search_compute(view, prices, 60, factor) == pytest.approx(2 * 48 * factor)
        # Two periods of two days are longer than the least look-back.
        assert search_compute(view, prices, 2880, factor) == pytest.approx(2 * 96 * factor)
        s = Sweep.of(view, prices, factor)
        timed = Sweep.of(view, with_timed_lookup(view, prices), factor)
        compared = s.push["ann_comparison"] * prices.ann_per_million_vectors / 1e6
        # 3 monitors, looked up by each of the 3 pages.
        more = 5 * 3 * 3 * factor - compared
        assert timed.cost("push", 3) - s.cost("push", 3) == pytest.approx(more)


def test_the_measured_columns_come_first(run):
    header = next(x for x in sweep_report(run, CONFIG).splitlines() if x.startswith("interval"))
    assert header.index("both embed") < header.index("push embeds") < header.index("$0.001")
    assert "$0.00006" not in header


def test_a_run_without_push_is_refused_with_a_message(tmp_path):
    config = fixed_config()
    result = runner.replay([FILLER, END], [ACME], config, ["pull_gated"])
    rundir.save(result, config, str(tmp_path), tmp_path / "run")
    refused = CliRunner().invoke(app, ["sweep", str(tmp_path / "run")])
    assert refused.exit_code == 2 and "has no path push" in refused.output
