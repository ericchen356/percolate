"""What `percolate intervals` measures on replays of gated pull, on fakes."""

import pytest
from typer.testing import CliRunner
from worlds import ACME, END, FILLER, FUNDING, QUAKE, fixed_config, page

from percolate import rundir, runner
from percolate.cli import app
from percolate.config import load_config
from percolate.eval import blind, intervals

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


def measure(base, run):
    return intervals.measure(base, run, base, CONFIG)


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


def test_smaller_limits_stand_for_the_whole_feed(base, save):
    """The work follows the news, and the number of searches does not (D-030)."""
    run = save("full", ["pull_gated"], first_run_candidates=2, later_run_candidates=5)
    row, same = measure(base, run), measure(base, base)
    assert row.factor == pytest.approx(10)
    assert row.push_usd == pytest.approx(10 * same.push_usd)
    free = CONFIG.model_copy(update={"prices": CONFIG.prices.model_copy(update={"search": 0})})
    work = intervals.measure(base, run, base, free).pull_usd
    searches = run.summary["paths"]["pull_gated"]["ops"]["search"]
    assert row.pull_usd == pytest.approx(work + searches * CONFIG.prices.search)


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


def test_an_alert_without_a_label_is_shown(base, save):
    labels = blind.load(base.folder)
    blind.save(labels[1:], base.folder)
    row = measure(base, save("again", ["pull_gated"]))
    assert (row.found, row.unlabelled) == (3, 1)


def test_the_command_shows_costs_next_to_what_is_found(base, save):
    few = save("few", ["pull_gated"], later_run_candidates=1, first_run_candidates=1)
    args = ["intervals", str(base.folder), str(few.folder), "--labels", str(base.folder)]
    shown = CliRunner().invoke(app, args)
    assert shown.exit_code == 0, shown.output
    assert "FAKE COMPONENTS" in shown.output
    lines = {line.split()[0]: line for line in shown.output.splitlines() if line}
    assert "whole feed" in lines["few"] and "sampled" in lines["base"]
    bad = CliRunner().invoke(app, ["intervals", str(few.folder), "--labels", str(base.folder)])
    assert bad.exit_code == 2 and "push" in bad.output
