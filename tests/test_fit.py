"""Fitting the calibrator and choosing tau, on hand-made scores and on a small run."""

from pathlib import Path

import numpy as np
import pytest
from typer.testing import CliRunner
from worlds import ACME, END, FILLER, FUNDING, QUAKE, fixed_config, page

from percolate import rundir, runner
from percolate.cli import app
from percolate.config import ROOT, load_config
from percolate.eval import blind, fit
from percolate.eval.fit import Data, Row
from percolate.eval.labels import Label
from percolate.push.calibrate import Calibration, IsotonicCalibrator


def rows(*entries):
    """(monitor, score, news or None if the pair is not relevant)"""
    return [Row(m, s, n is not None, (m, n, 0) if n else None) for m, s, n in entries]


ROWS = rows(
    ("a", 9.0, "s1"),
    ("a", 8.0, "s1"),  # a second page of the same news
    ("a", 7.0, None),
    ("b", 6.0, "s2"),
    ("b", 5.0, None),
    ("b", 4.0, "s3"),
    ("c", 3.0, None),
    ("c", 2.0, "s4"),
    ("c", 1.0, None),
)
DATA = Data(ROWS, {"a", "b", "c"}, news=5, pull_found=4)


@pytest.fixture
def run():
    config = fixed_config(rerank={"tau": 0})
    return rundir.Run(Path("r"), [], [], {"fixture": "f"}, config)


def test_cuts_count_news_and_pairs():
    assert fit.cuts(ROWS) == [(9.0, 1, 1), (6.0, 2, 4), (4.0, 3, 6), (2.0, 4, 8)]


def test_the_strictest_cut_that_keeps_enough_news_is_chosen(run):
    for target, cut, kept in ((0.95, 2.0, 4), (0.75, 4.0, 3), (0.5, 6.0, 2)):
        fitted = fit.fit(DATA, run, target)
        assert fitted.cut == cut
        assert fitted.fitted_on["news_kept"] >= kept
    with pytest.raises(ValueError, match="cannot reach 9"):
        fit.choose(ROWS, 9)


def test_tau_passes_the_chosen_cut_in_the_pipelines_calibrator(run):
    for target in (0.5, 0.75, 0.95):
        fitted = fit.fit(DATA, run, target)
        passes = np.array(IsotonicCalibrator(fitted).predict([r.score for r in ROWS])) >= fitted.tau
        assert all(ok for ok, row in zip(passes, ROWS, strict=True) if row.score >= fitted.cut)
        assert fitted.fitted_on["pairs_judged"] == passes.sum()
        assert list(fitted.probabilities) == sorted(fitted.probabilities)


def test_heldout_rows_are_refused(run):
    with pytest.raises(ValueError, match="held-out.*: z"):
        fit.fit(DATA._replace(rows=[*ROWS, *rows(("z", 1.0, None))]), run, 0.95)


def test_leaving_monitors_out_counts_each_once():
    kept, judged = fit.left_out(DATA, 0.95)
    assert 0 < kept <= 4 and 0 < judged <= len(ROWS)


def test_the_command_reads_only_dev_monitors(tmp_path):
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    news = page("acme.example/news", 10, "Acme AI closes round", FUNDING, key="acme-1")
    monitors = [ACME.model_copy(update={"monitor_id": f"acme-{i}"}) for i in range(5)] + [QUAKE]
    pages = [FILLER, news, END]
    (fixture / "pages.jsonl").write_text(
        "".join(p.model_dump_json() + "\n" for p in pages), encoding="utf-8"
    )
    labels = [Label(monitor_id=f"acme-{i}", page="acme-1", label="positive") for i in range(5)]
    (fixture / "labels.jsonl").write_text(
        "".join(r.model_dump_json() + "\n" for r in labels), encoding="utf-8"
    )
    # min_score below zero, so that the filler pages reach the gate too.
    config = fixed_config(rerank={"tau": 0}, match={"min_score": -1.0})
    result = runner.replay(pages, monitors, config)
    rundir.save(result, config, str(fixture), tmp_path / "run")
    loaded = rundir.load(tmp_path / "run")
    data = fit.collect(loaded)
    assert {row.monitor_id for row in data.rows} == data.dev and len(data.dev) == 2
    assert data.pull_found == data.news
    shown = CliRunner().invoke(app, ["calibrate", str(tmp_path / "run")])
    assert shown.exit_code == 0, shown.output
    assert "<- chosen" in shown.stdout and "left out in turn" in shown.stdout

    strict = fixed_config()
    rundir.save(runner.replay(pages, monitors, strict), strict, str(fixture), tmp_path / "strict")
    refused = CliRunner().invoke(app, ["calibrate", str(tmp_path / "strict")])
    assert refused.exit_code == 2 and "tau 0" in refused.output

    cheap = config.model_copy(
        update={"rerank": config.rerank.model_copy(update={"scorer": "similarity"})}
    )
    rundir.save(result, cheap, str(fixture), tmp_path / "cheap")
    refused = CliRunner().invoke(app, ["calibrate", str(tmp_path / "cheap")])
    assert refused.exit_code == 2 and "no cross-encoder scores" in refused.output


def test_a_news_run_is_fitted_on_its_blind_labels(tmp_path):
    news = page("acme.example/news", 10, "Acme AI closes round", FUNDING, key="acme-1")
    monitors = [ACME, QUAKE, ACME.model_copy(update={"monitor_id": "acme-2"})]
    config = fixed_config(rerank={"tau": 0}, match={"min_score": -1.0})

    def saved(paths, name):
        rundir.save(
            runner.replay([FILLER, news, END], monitors, config, paths),
            *(config, str(tmp_path), tmp_path / name),
        )
        run = rundir.load(tmp_path / name)
        chosen = blind.pairs([run], {m.monitor_id for m in monitors}, 0, seed=1)
        labels = [
            blind.BlindLabel(
                **p._asdict(), wanted=p.monitor_id == "acme-2", reason="", news=p.event_id
            )
            for p in chosen
        ]
        blind.save(labels, run.folder)
        return run

    data = fit.collect(saved(["push"], "run"))
    assert data.dev == {m.monitor_id for m in monitors} and data.news == data.pull_found == 1
    assert {row.monitor_id for row in data.rows if row.positive} == {"acme-2"}
    assert [cut.kept for cut in fit.cuts(data.rows)] == [1]
    with pytest.raises(ValueError, match="push alone"):
        fit.collect(saved(["push", "pull"], "both"))

    run = saved(["push"], "again")
    blind.save(blind.load(run.folder)[1:], run.folder)
    with pytest.raises(ValueError, match="have no label"):
        fit.collect(run)

    reference = (ROOT / config.eval.reference).read_text(encoding="utf-8").splitlines()
    reference = [line for line in reference if not line.startswith("#")]
    assert len(set(reference)) == len(reference) == 300
    monitors[1] = QUAKE.model_copy(update={"monitor_id": reference[0]})
    with pytest.raises(ValueError, match="1 monitors of the recall reference"):
        fit.collect(saved(["push"], "leaked"))

    # A fixture with its own labels keeps its own split (D-009).
    run = rundir.load(tmp_path / "run")
    for name in ("labels.jsonl", "pages.jsonl"):
        (tmp_path / name).write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="held-out monitors of its own"):
        blind.news_for_choosing(run)
    with pytest.raises(ValueError, match="ungated pull"):
        fit.collect(run)


def test_the_committed_curves_were_not_fitted_on_the_reference():
    listed = (ROOT / load_config().eval.reference).read_text(encoding="utf-8").splitlines()
    for path in (ROOT / "configs/calibration").glob("*.json"):
        fitted = Calibration.model_validate_json(path.read_text(encoding="utf-8"))
        assert fitted.monitors and not set(fitted.monitors) & set(listed), path


def test_news_lost_at_the_judge_or_before_the_gate_stays_in_the_denominator(tmp_path):
    news = page("acme.example/news", 10, "Acme AI closes round", FUNDING, key="acme-1")
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    write = lambda name, items: (fixture / name).write_text(  # noqa: E731
        "".join(i.model_dump_json() + "\n" for i in items), encoding="utf-8"
    )
    pages = [FILLER.model_copy(update={"key": "other"}), news, END]
    write("pages.jsonl", pages)
    positives = [("acme-funding", "acme-1"), ("acme-funding", "other")]  # never matches
    write("labels.jsonl", [Label(monitor_id=m, page=p, label="positive") for m, p in positives])
    config = fixed_config(rerank={"tau": 0}, eval={"dev_fraction": 0.99})
    monitors = [ACME, QUAKE, ACME.model_copy(update={"monitor_id": "acme-2"})]
    result = runner.replay(pages, monitors, config)
    rundir.save(result, config, str(fixture), tmp_path / "run")
    run = rundir.load(tmp_path / "run")
    data = fit.collect(run)
    assert data.news == 2 and fit.cuts(data.rows)[-1][1] == 1

    run.alerts[:] = [a for a in run.alerts if a.path != "push"]  # the judge turned all down
    data = fit.collect(run)
    assert data.news == 2 and data.pull_found == 1 and fit.cuts(data.rows) == []


def test_a_prefiltered_run_is_fitted_for_a_choice_of_similarity_cuts(tmp_path):
    news = page("acme.example/news", 10, "Acme AI closes round", FUNDING, key="acme-1")
    monitors = [ACME, QUAKE]

    def saved(calibrator, tau):
        config = fixed_config(
            rerank={"tau": tau}, match={"min_score": -1.0}, components={"calibrator": calibrator}
        )
        result = runner.replay([FILLER, news, END], monitors, config, ["push"])
        rundir.save(result, config, str(tmp_path), tmp_path / "run")
        run = rundir.load(tmp_path / "run")
        chosen = blind.pairs([run], {m.monitor_id for m in monitors}, 0, seed=1)
        blind.save(
            [
                blind.BlindLabel(**p._asdict(), wanted=True, reason="", news=p.event_id)
                for p in chosen
            ],
            run.folder,
        )
        return run

    run = saved("fake", 0.01)
    data = fit.collect(run)
    assert data.news > 0 and sum(row.judge_usd for row in data.rows) > 0
    with pytest.raises(ValueError, match="tau 0"):
        blind.news_for_choosing(run)  # comparing rankers needs every page judged

    scored = {r.similarity for r in run.records if r.type == "candidate_scored"}
    middle = str(sorted(scored)[len(scored) // 2])
    command = ["calibrate", str(run.folder), "--min-score", "-1", "--min-score", middle]
    shown = CliRunner().invoke(app, command)
    assert shown.exit_code == 0, shown.output
    assert "min_score -1" in shown.stdout and "to read the pairs" in shown.stdout
    fewer = run.config.model_copy(
        update={"match": run.config.match.model_copy(update={"min_score": float(middle)})}
    )
    part = fit.collect(rundir.Run(run.folder, run.alerts, run.records, run.summary, fewer))
    assert len(part.rows) < len(data.rows) and part.news == data.news

    none = CliRunner().invoke(
        app, ["calibrate", str(run.folder), "--min-score", "2", "--min-score", "3"]
    )
    assert none.exit_code == 2 and "no pair is above" in none.output

    for wrong in (["--min-score", "-2"], ["--min-score", "-1", "--min-score", "0", "--write"]):
        refused = CliRunner().invoke(app, ["calibrate", str(run.folder), *wrong])
        assert refused.exit_code == 2 and "one cut to write" in refused.output
