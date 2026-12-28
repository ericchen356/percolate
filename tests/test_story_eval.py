"""What `percolate stories` counts, on fakes."""

import json

import pytest
from test_report import Replies
from typer.testing import CliRunner
from worlds import ACME, END, FILLER, FUNDING, QUAKE, UPDATE, fixed_config, page

from percolate import rundir, runner
from percolate.cli import app
from percolate.config import load_config
from percolate.eval import blind, stories

CONFIG = load_config()
PAGES = (
    page("a.example/news", 10, "Acme AI closes round", FUNDING),
    page("copy.example/news", 20, "Acme AI closes round", FUNDING),
    page("b.example/news", 30, "Acme AI closes bigger round", UPDATE),
    page("c.example/news", 40, "Acme AI raises funding again", "Another $90M, from others."),
)


@pytest.fixture
def run(tmp_path):
    """All four pages are wanted, and all tell the same news. The copy is never judged."""
    result = runner.replay([FILLER, *PAGES, END], [ACME, QUAKE], fixed_config(), ["push"])
    rundir.save(result, fixed_config(), str(tmp_path), tmp_path / "run")
    loaded = rundir.load(tmp_path / "run")
    ids = [r.event_id for r in loaded.records if r.type == "event_ingested"][1:5]
    fields = {"monitor_id": ACME.monitor_id, "story_id": "s", "alerted": True, "reason": ""}
    blind.save(
        [blind.BlindLabel(**fields, event_id=e, wanted=True, news=ids[0]) for e in ids],
        loaded.folder,
    )
    return loaded


def measured(run, news=None):
    covered, found = stories.read_labels(run)
    assert covered == {"acme-funding", "quakes"}
    return stories.outcome(run, "push", covered, news or found, CONFIG.prices)


def test_later_pages_about_news_already_told_are_split_into_sent_and_held_back(run):
    result = measured(run)
    assert (len(result.found), result.alerts, result.correct, result.again) == (1, 3, 3, 2)
    assert (result.skipped, result.unlabelled) == (1, 0)
    assert [(x.sent, len(x.told)) for x in result.later] == [(False, 1), (True, 1), (True, 2)]
    assert stories.equal_share(result) == pytest.approx(2 / 3)


def test_news_is_lost_against_the_first_run_and_unlabelled_alerts_are_shown(run):
    result = measured(run)
    nothing = measured(run, {("acme-funding", "elsewhere"): "elsewhere"})
    assert (nothing.found, nothing.correct, nothing.unlabelled) == (set(), 0, 3)
    line = stories.report([("a", result, None), ("b", nothing, None)]).splitlines()[2]
    assert line.split()[:4] == ["b", "push", "0", "1"]


def test_the_labeller_sees_what_was_told_and_not_whether_the_page_was_sent(run):
    replies = Replies(lambda request, attempt: '{"reason": "r", "adds": true}')
    later = measured(run).later
    _, items = runner.judge_and_events([FILLER, *PAGES, END], fixed_config())
    events = {event_id: item.event for event_id, item in items.items()}
    labels = stories.label(later, {ACME.monitor_id: ACME}, events, CONFIG.eval.blind, replies, 1)
    assert [(x.sent, x.adds) for x in labels] == [(False, True), (True, True), (True, True)]
    text = replies.requests[2]["messages"][0]["content"]
    asked = json.loads(text.split("\n\n<page>")[0])
    assert [x["title"] for x in asked["told_so_far"]] == [PAGES[0].title, PAGES[2].title]
    assert "sent" not in asked and later[2].event_id not in text
    row = stories.report([("a", measured(run), labels)]).splitlines()[1].split()
    assert row[-4:] == ["0", "1", "1", "0"]  # repeats, held back, had news, lost


def test_an_unusable_answer_is_neither_a_repeat_nor_new(run):
    replies = Replies(lambda request, attempt: "no")
    _, items = runner.judge_and_events([FILLER, *PAGES, END], fixed_config())
    events = {event_id: item.event for event_id, item in items.items()}
    later = measured(run).later
    labels = stories.label(later, {ACME.monitor_id: ACME}, events, CONFIG.eval.blind, replies, 1)
    assert [x.adds for x in labels] == [None] * 3
    assert len(replies.requests) == 3 * blind.ATTEMPTS
    row = stories.report([("a", measured(run), labels)]).splitlines()[1].split()
    assert row[-4:] == ["0", "1", "0", "0"]


def test_news_is_lost_only_if_a_page_held_back_would_have_added_it(run):
    """The copy now counts as other news. The clusterer put it in the first page's story."""
    _, found = stories.read_labels(run)
    copy = next(k for k, r in enumerate(measured(run).later) if not r.sent)
    key = (ACME.monitor_id, measured(run).later[copy].event_id)
    result = measured(run, {**found, key: key[1]})
    held = next(x for x in result.later if not x.sent)
    assert (held.known, len(held.told)) == (False, 1)
    for adds in (True, False):
        label = stories.LaterLabel(
            path="push", monitor_id=key[0], event_id=key[1], sent=False, adds=adds, reason=""
        )
        assert result.lost({key, *result.found}, [label]) == adds


def test_the_command_needs_labels(run):
    (run.folder / blind.FILE).unlink()
    found = CliRunner().invoke(app, ["stories", str(run.folder), "--labels", str(run.folder)])
    assert found.exit_code == 2
    assert "no blind labels" in found.output
