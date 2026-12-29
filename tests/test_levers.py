"""invariants, explain, doctor and the CLI."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner
from worlds import ACME, END, FILLER, FUNDING, QUAKE, at, fixed_config, monitor, page

from percolate import doctor, explain, invariants, ledger, rundir, runner
from percolate.cli import app
from percolate.config import load_config
from percolate.judge.cache import ModelCallError
from percolate.stream.replay import load_pages

BROAD = monitor("any-acme", "Acme AI news", mtype="broad")
NEWS = page("acme.example/news", 10, "Acme AI closes round", FUNDING)
JOBS = page("acme.example/jobs", 30, "Acme opens an office", "Desks and chairs arrived.")


@pytest.fixture
def run(tmp_path):
    copy = page("wire.example/acme", 90, "Acme AI closes round", FUNDING)
    config = fixed_config()
    result = runner.replay([FILLER, NEWS, JOBS, copy, END], [ACME, QUAKE, BROAD], config)
    rundir.save(result, config, "tests/fixtures/none", tmp_path / "run")
    return rundir.load(tmp_path / "run")


def failing(run):
    return {check.name for check in invariants.check_run(run) if check.problems}


def test_a_good_run_passes(run):
    assert len(run.alerts) > 0
    assert failing(run) == set()


def edit(run, kind, **changes):
    """Change the first ledger record of this type."""
    index = next(i for i, r in enumerate(run.records) if r.type == kind)
    run.records[index] = run.records[index].model_copy(update=changes)


def edit_alert(run, **changes):
    run.alerts[0] = run.alerts[0].model_copy(update=changes)


BREAKS = {
    "every path ran": lambda r: r.summary["paths"].update(other={}),
    "no duplicate alerts": lambda r: r.alerts.append(r.alerts[0]),
    "every alert has a full trace": lambda r: edit_alert(r, monitor_id="quakes"),
    "one judge config": lambda r: edit(r, "judged", judge_config_hash="other"),
    "same stories on every path": lambda r: edit(r, "story_assigned", story_id="other"),
    "no alert before its event": lambda r: edit_alert(r, alert_time=at(1)),
    "latency and source delay reported": lambda r: edit(r, "event_ingested", source_delay_s=-1.0),
    "summary matches the ledger": lambda r: edit(r, "candidate_scored", ops={"ce_pair": 9}),
}


@pytest.mark.parametrize("name", BREAKS)
def test_each_invariant_catches_a_broken_run(run, name):
    BREAKS[name](run)
    assert name in failing(run)


def test_every_invariant_has_a_breaking_test(run):
    assert {check.name for check in invariants.check_run(run)} == set(BREAKS)


def event(run, title, path="push"):
    return next(
        r.event_id
        for r in run.records
        if r.type == "event_ingested" and r.title == title and r.path == path
    )


def outcomes(run, event_id, monitor_id):
    text = explain.explain(run, event_id, monitor_id)
    assert text is not None
    return [line.strip() for line in text.splitlines() if "=>" in line]


def test_explain_names_the_stage_that_decided(run):
    news = event(run, "Acme AI closes round")
    assert outcomes(run, news, "acme-funding") == ["=> ALERT SENT"] * 3
    push, pull, gated = outcomes(run, news, "quakes")
    assert "below min_score 0.2" in push
    assert "relevant" in pull
    assert "below min_score" in gated
    jobs = event(run, "Acme opens an office")
    push, _, gated = outcomes(run, jobs, "acme-funding")
    assert "below tau" in push and "below tau" in gated
    assert "routed to pull" in outcomes(run, news, "any-acme")[0]
    copies = [r.event_id for r in run.records if r.type == "judge_skipped" and r.path == "push"]
    assert "near-copy" in outcomes(run, copies[0], "acme-funding")[0]
    assert outcomes(run, news, "nobody") == ["=> no such monitor in this run"] * 3


def test_explain_tells_a_full_top_k_from_a_low_score():
    config = fixed_config(match={"top_k": 1})
    result = runner.replay([FILLER, NEWS, END], [ACME, QUAKE], config)
    run = rundir.Run(Path("r"), result.alerts, result.records, result.summary, config)
    push, *_ = outcomes(run, event(run, "Acme AI closes round"), "quakes")
    assert "not among the top 1 monitors" in push


def test_a_lookup_logs_the_best_hits_below_the_cut_and_explain_uses_them(monkeypatch):
    monkeypatch.setattr(ledger, "BELOW_CUT", 1)
    others = [QUAKE.model_copy(update={"monitor_id": f"q{i}"}) for i in range(3)]
    config = fixed_config()
    result = runner.replay([FILLER, NEWS, END], [ACME, *others], config, ["push"])
    run = rundir.Run(Path("r"), result.alerts, result.records, result.summary, config)
    news = event(run, "Acme AI closes round")
    [matched] = [r for r in run.records if r.type == "monitors_matched" and r.event_id == news]
    assert [m for m, _ in matched.hits][0] == "acme-funding" and len(matched.hits) == 2
    [unlisted, *_] = {m.monitor_id for m in others} - dict(matched.hits).keys()
    assert "similarity is at most" in outcomes(run, news, unlisted)[0]


def test_explain_says_when_searches_ranked_a_change_too_low():
    late = page("acme.example/late", 175, "Acme AI closes round", FUNDING)
    crowd = [
        page(f"n.example/{i}", 175, f"Earthquake {i} kills people in China", f"{i}{i}")
        for i in "abcdefgh"  # more than the last runs can return
    ]
    config = fixed_config(pull={"first_run_candidates": 2, "later_run_candidates": 2})
    result = runner.replay([FILLER, late, *crowd, END], [QUAKE], config)
    run = rundir.Run(Path("r"), result.alerts, result.records, result.summary, config)
    _, pull, _ = outcomes(run, event(run, "Acme AI closes round"), "quakes")
    assert "searches covered this change, and it never ranked in their top 2" in pull


def test_explain_names_the_judge_cap():
    news = [
        page(f"n.example/{w}", 170, f"Acme AI raises {w} funding", f"A {w} note.") for w in "abc"
    ]
    news = [p.model_copy(update={"title": p.title + f" {i} million"}) for i, p in enumerate(news)]
    config = fixed_config(pull={"max_judged_per_run": 1})
    result = runner.replay([FILLER, *news, END], [ACME], config)
    run = rundir.Run(Path("r"), result.alerts, result.records, result.summary, config)
    skipped = [r for r in run.records if r.type == "judge_skipped" and r.reason == "over_cap"]
    assert skipped and all(r.story_id for r in skipped)
    # The last run has no cap, so every page is judged in the end (D-025).
    final = [outcomes(run, event(run, p.title), "acme-funding")[2] for p in news]
    assert not any("over the judge cap" in line for line in final)
    waiting = skipped[0].event_id
    later = {"judged", "alert_sent", "alert_suppressed"}
    run.records[:] = [r for r in run.records if not (r.event_id == waiting and r.type in later)]
    column = list(run.summary["paths"]).index(skipped[0].path)
    assert "over the judge cap in every run" in outcomes(run, waiting, "acme-funding")[column]


def test_explain_says_that_a_monitor_is_not_in_the_sample():
    config = fixed_config(pull={"ungated_sample": 1})
    result = runner.replay([FILLER, NEWS, END], [ACME, QUAKE], config)
    run = rundir.Run(Path("r"), result.alerts, result.records, result.summary, config)
    news = event(run, "Acme AI closes round")
    pull = [outcomes(run, news, m)[1] for m in ("acme-funding", "quakes")]
    assert sum("only a sample of the monitors" in line for line in pull) == 1


def test_odd_line_separators_survive_a_round_trip(tmp_path):
    title = "Acme AI\u2028closes\u0085round"
    result = runner.replay(
        [FILLER, page("a.example/n", 10, title, FUNDING)], [ACME], fixed_config()
    )
    rundir.save(result, fixed_config(), "none", tmp_path / "run")
    loaded = rundir.load(tmp_path / "run")
    assert loaded.alerts == result.alerts and loaded.alerts
    assert loaded.records == result.records
    pages = tmp_path / "pages.jsonl"
    pages.write_text(
        page("a.example/n", 10, title, FUNDING).model_dump_json() + "\n", encoding="utf-8"
    )
    assert load_pages(pages)[0].title == title


def test_explain_accepts_every_kind_of_id_and_prefixes(run):
    alert = run.alerts[0]
    for key in (alert.alert_id, alert.alert_id[:12], alert.story_id, alert.monitor_id):
        assert explain.explain(run, key)
    assert "ALERT SENT" in (explain.explain(run, alert.alert_id) or "")
    assert explain.explain(run, "unknown-id") is None


def test_cli_round_trip(tmp_path):
    cli, config = CliRunner(), fixed_config()
    result = runner.replay([FILLER, NEWS, END], [ACME], config)
    rundir.save(result, config, "tests/fixtures/none", tmp_path / "run")
    out = str(tmp_path / "run")
    assert "PASS" in cli.invoke(app, ["invariants", out]).stdout
    shown = cli.invoke(app, ["explain", result.alerts[0].alert_id, "--run", out])
    assert shown.exit_code == 0 and "ALERT SENT" in shown.stdout
    assert cli.invoke(app, ["explain", "nothing", "--run", out]).exit_code == 1
    table = cli.invoke(app, ["compare", out])
    assert table.exit_code == 0 and "FAKE COMPONENTS" in table.stdout
    assert cli.invoke(app, ["invariants", str(tmp_path)]).exit_code == 2
    summary = json.loads((tmp_path / "run/summary.json").read_text(encoding="utf-8"))
    summary["paths"]["push"]["alerts"] = 99
    (tmp_path / "run/summary.json").write_text(json.dumps(summary), encoding="utf-8")
    assert cli.invoke(app, ["invariants", out]).exit_code == 1


def test_doctor_never_shows_the_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-very-secret")
    findings = doctor.diagnose()
    assert any("ANTHROPIC_API_KEY is set" in f.text for f in findings)
    assert not any("sk-very-secret" in f.text for f in findings)


def test_judge_command():
    cli = CliRunner()
    shown = cli.invoke(app, ["judge", "battery-funding", "hw-corvane-first", "--fakes"])
    assert shown.exit_code == 0 and shown.stdout.startswith(("ALERT", "no alert"))
    typo = cli.invoke(app, ["judge", "battery-funding", "hw-corvane-typo-fix", "--fakes"])
    assert "nothing new" in typo.stdout
    assert cli.invoke(app, ["judge", "nobody", "hw-corvane-first", "--fakes"]).exit_code == 2


def test_a_failed_model_call_stops_the_replay_with_one_line(monkeypatch, tmp_path):
    def fail(*args, **options):
        raise ModelCallError("no credit")

    monkeypatch.setattr(runner, "replay", fail)
    shown = CliRunner().invoke(app, ["replay", "--fakes", "--out", str(tmp_path / "run")])
    assert shown.exit_code == 1 and "stopped: no credit" in shown.output
    assert not (tmp_path / "run").exists()


def test_replay_takes_the_interval_of_pull(tmp_path, monkeypatch):
    seen = []

    def stop(pages, monitors, config, paths, **options):
        seen.append(config.pull.interval_minutes)
        raise ModelCallError("enough")

    monkeypatch.setattr(runner, "replay", stop)
    for extra in ([], ["--interval", "15"]):
        CliRunner().invoke(app, ["replay", "--fakes", "--out", str(tmp_path / "run"), *extra])
    assert seen == [load_config().pull.interval_minutes, 15]
