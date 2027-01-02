"""The E2 chart: what it draws has to be what `intervals` and `sweep` say."""

import pytest
from typer.testing import CliRunner
from worlds import ACME, END, FILLER, FUNDING, QUAKE, fixed_config, page

from percolate import rundir, runner
from percolate.cli import app
from percolate.config import load_config
from percolate.eval import blind, compare, crossover, intervals
from percolate.eval.sweep import Sweep, search_compute, with_timed_lookup

CONFIG = load_config()
HOUR = 60


@pytest.fixture
def save(tmp_path):
    (tmp_path / "sampling.json").write_text('{"fraction": 0.1}', encoding="utf-8")
    news = page("acme.example/news", 10, "Acme AI closes round", FUNDING)

    def make(name, paths, **pull):
        config = fixed_config(pull=pull)
        result = runner.replay([FILLER, news, END], [ACME, QUAKE], config, paths)
        rundir.save(result, config, str(tmp_path), tmp_path / name)
        return rundir.load(tmp_path / name)

    return make


@pytest.fixture
def base(save):
    run = save("base", ["push", "pull_gated"])
    event = next(r.event_id for r in run.records if r.type == "alert_sent" and r.path == "push")
    fields = {"monitor_id": ACME.monitor_id, "story_id": "s", "alerted": True, "reason": ""}
    blind.save([blind.BlindLabel(**fields, event_id=event, wanted=True, news="n")], run.folder)
    return run


@pytest.fixture
def replays(save):
    return [
        save("rare", ["pull_gated"], interval_minutes=1440, later_run_candidates=4),
        save("short", ["pull_gated"], later_run_candidates=4),
        save("long", ["pull_gated"], later_run_candidates=20),
    ]


def test_the_rows_are_those_of_intervals_at_the_whole_feed(base, replays):
    result = crossover.collect(base, replays, base, CONFIG)
    # By interval, and the longest list first.
    assert [row.name for row in result.rows] == ["long", "short", "rare"]
    assert result.rows[2] == intervals.measure(base, replays[0], base, CONFIG, whole_feed=True)


def test_a_bought_search_costs_the_list_price(base, replays):
    row = intervals.measure(base, replays[1], base, CONFIG, whole_feed=True)
    searches = replays[1].summary["paths"]["pull_gated"]["ops"]["search"]
    more = searches * (CONFIG.prices.search_listed - CONFIG.prices.search)
    assert more > 0
    assert row.pull_listed_usd - row.pull_usd == pytest.approx(more)


def test_the_curves_are_those_of_the_sweep(base, replays):
    result = crossover.collect(base, replays, base, CONFIG)
    view = compare.View(base)
    sweep = Sweep.of(view, with_timed_lookup(view, CONFIG.prices), 10)
    own, assumed, listed = result.prices(HOUR)
    assert own == pytest.approx(search_compute(view, CONFIG.prices, HOUR, 10))
    assert (assumed, listed) == (CONFIG.prices.search, CONFIG.prices.search_listed)
    for price in (own, assumed, listed):
        push, pull = sweep.cost("push", 50), sweep.cost("pull_gated", 50, HOUR, price)
        assert result.saving(50, HOUR, price) == pytest.approx(1 - push / pull)
        first = sweep.crossover(HOUR, price)
        if first is not None:
            assert result.saving(first, HOUR, price) > 0
            assert first == 1 or result.saving(first - 1, HOUR, price) <= 0


def test_the_table_has_the_news_next_to_every_cost(base, replays):
    text = crossover.markdown(crossover.collect(base, replays, base, CONFIG))
    rows = [line for line in text.splitlines() if line.startswith("| ")]
    header = next(line for line in rows if "News found" in line)
    assert all(price in header for price in ("own index", "$0.50", "$5"))
    assert sum(line.startswith("| Every ") for line in rows) >= 3
    # The scope has to travel with the numbers.
    for scope in ("2 push-type monitors", "10 times", "Stand-ins", "labelled by a model"):
        assert scope in text


def test_what_was_not_run_or_is_not_sold_is_marked(base, replays):
    """2 monitors ran. The dearest price is for a service with a longest list."""
    text = crossover.markdown(crossover.collect(base, replays, base, CONFIG))
    rows = {line.split(" | ")[0]: line for line in text.splitlines()}
    # 20 and 4 results stand for 200 and 40, and the service returns 100.
    assert rows["| Every hour, 200 results, cap 100"].rstrip(" |").endswith("not sold")
    assert "not sold" not in rows["| Every hour, 40 results, cap 100"]
    assert "| 100 *" in rows and "* extrapolated beyond the 2 monitors" in text


def test_pull_without_the_gate_comes_last_and_is_named(base, replays, save):
    often = save("open", ["pull"], interval_minutes=30, later_run_candidates=4)
    result = crossover.collect(base, [often, *replays], base, CONFIG)
    assert [row.name for row in result.rows] == ["long", "short", "rare", "open"]
    text = crossover.markdown(result)
    assert "| Every 30 min, 40 results, cap 100, no gate |" in text
    assert "rival is missing" not in text
    assert "rival is missing" in crossover.markdown(crossover.collect(base, replays, base, CONFIG))
    with pytest.raises(ValueError, match="gated pull"):
        crossover.collect(base, [often], base, CONFIG)


def test_limits_that_were_not_divided_are_refused(base, replays, save):
    with pytest.raises(ValueError, match="not divided"):
        crossover.collect(base, [base], base, CONFIG)
    with pytest.raises(ValueError, match="twice"):
        crossover.collect(base, [replays[0], replays[0]], base, CONFIG)


def test_only_a_run_with_push_can_be_the_base(base, replays):
    with pytest.raises(ValueError, match="push"):
        crossover.collect(replays[0], replays, base, CONFIG)
    with pytest.raises(ValueError, match="at least one"):
        crossover.collect(base, [], base, CONFIG)


def test_the_command_draws_and_prints(base, replays, tmp_path):
    out = tmp_path / "chart" / "crossover.png"
    args = ["crossover", str(base.folder), *(str(run.folder) for run in replays)]
    shown = CliRunner().invoke(app, [*args, "--labels", str(base.folder), "--out", str(out)])
    assert shown.exit_code == 0, shown.output
    assert "News found" in shown.output
    assert out.stat().st_size > 10_000
    for wrong in ("chart", "chart.txt"):
        odd = CliRunner().invoke(app, [*args, "--labels", str(base.folder), "--out", wrong])
        assert odd.exit_code == 2 and ".png" in odd.output
    bad = [args[0], str(replays[0].folder), args[2], "--labels", str(base.folder)]
    refused = CliRunner().invoke(app, [*bad, "--out", str(out)])
    assert refused.exit_code == 2 and "push" in refused.output
