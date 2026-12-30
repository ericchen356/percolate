"""The timing of both indexes, with a fixed stopwatch: what is timed, and how it is reported."""

import pytest
from typer.testing import CliRunner
from worlds import ACME, END, FILLER, FUNDING, QUAKE, fixed_config, page

from percolate import cli, rundir, runner
from percolate.cli import app
from percolate.eval import timing

NEWS = page("acme.example/news", 10, "Acme AI closes round", FUNDING)
SIZES = {"pages": [5, 20], "monitors": [2, 7], "calls": 4, "rounds": 3, "best": 1}


@pytest.fixture
def config():
    kinds = {"doc_index": "real", "monitor_index": "real"}
    return fixed_config(eval={"timing": SIZES}, components=kinds)


@pytest.fixture
def world(config):
    parts = runner.build_components(config, runner.build_stopwatch(config))
    events = runner.ingest_all([FILLER, NEWS, END], config, parts)
    monitors = [(m, parts.embedder.embed([m.query, *m.examples], "query")) for m in (ACME, QUAKE)]
    return events, monitors


def test_an_index_of_copies_has_the_size_asked_for_and_finds_every_copy(world, config):
    events, monitors = world
    index, held = timing.page_index(events, 8, config)
    assert len(set(held)) == 8
    monitor, vectors = monitors[0]
    since, until = timing.window(events, config)
    hits = index.search([monitor.query, *monitor.examples], vectors, since, until, 8)
    assert {hit.event_id for hit in hits} == set(held)

    copies = timing.monitor_index(monitors, 7)
    assert len({hit.monitor_id for hit in copies.search(events[0].vectors, 100)}) == 7


def test_every_size_is_timed_in_every_round(world, config):
    events, monitors = world
    watch = runner.build_stopwatch(config)
    found = timing.measure(events, monitors, 1, config, watch)
    fixed = config.latency.fixed_s
    assert [t.size for t in found.searches] == [5, 20]
    assert [t.size for t in found.lookups] == [t.size for t in found.best] == [2, 7]
    # All pages once, against half of them twice.
    assert [t.size for t in found.copies] == [2, 2]
    for timed in (*found.searches, *found.lookups, *found.best, *found.copies):
        assert timed.rounds == pytest.approx([fixed] * 3)
        assert timed.seconds == pytest.approx(fixed)
        assert timed.each == pytest.approx(fixed / timed.size)


def test_one_slow_round_does_not_move_the_result():
    assert timing.Timed(10, (1.0, 9.0, 1.2)).seconds == 1.2


def test_the_command_prints_both_tables(config, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "load_config", lambda: config)  # the small sizes
    folder = tmp_path / "slice"
    folder.mkdir()
    for name, items in (("pages", [FILLER, NEWS, END]), ("monitors", [ACME, QUAKE])):
        text = "\n".join(item.model_dump_json() for item in items)
        (folder / f"{name}.jsonl").write_text(text, encoding="utf-8")
    result = runner.replay([FILLER, NEWS, END], [ACME, QUAKE], config)
    rundir.save(result, config, str(folder), tmp_path / "run")
    printed = CliRunner().invoke(app, ["timing", str(tmp_path / "run")])
    assert printed.exit_code == 0, printed.output
    assert "one thread" in printed.output
    # Only an index of its own code has a time, and only a running stopwatch measures it.
    assert (
        "FAKE COMPONENTS (embedder)" in printed.output and "nothing was measured" in printed.output
    )
    assert "pages in the index" in printed.output and "monitors in the index" in printed.output

    (folder / "pages.jsonl").unlink()
    gone = CliRunner().invoke(app, ["timing", str(tmp_path / "run")])
    assert gone.exit_code == 2 and "no slice at" in gone.output


def test_a_run_without_push_type_monitors_is_an_error_and_not_a_crash(config, tmp_path):
    result = runner.replay([FILLER, END], [ACME.model_copy(update={"mtype": "broad"})], config)
    rundir.save(result, config, str(tmp_path), tmp_path / "run")
    with pytest.raises(ValueError, match="no push-type monitors"):
        timing.report(rundir.load(tmp_path / "run"), config)
