"""judge-check: what it expects of each row, and that it stays away from held-out monitors."""

import pytest
from typer.testing import CliRunner
from worlds import ACME, FUNDING, QUAKE, ScriptedJudge, event_of, page

from percolate import runner
from percolate.cli import app
from percolate.eval import judge_check
from percolate.eval.labels import Label, ResolvedLabel

PAGES = [page(f"p{i}.example", i, f"Title {i}", FUNDING) for i in range(4)]
EVENTS = {event_of(p): p for p in PAGES}


def label(index, value="positive", story="s", update=0):
    fields = {"label": value, "story": story if value == "positive" else None, "update": update}
    row = Label(monitor_id=ACME.monitor_id, page=f"p{index}", **fields)
    return ResolvedLabel(event_id=event_of(PAGES[index]), label=row)


def check(labels, judge, monitors=(ACME,), side="dev"):
    _, items = runner.judge_and_events(PAGES, judge.config)
    events = {event_id: item.event for event_id, item in items.items()}
    split = {m.monitor_id: side for m in monitors}
    return judge_check.check(
        labels, events, {m.monitor_id: m for m in monitors}, split, judge, concurrency=1
    )


def test_a_second_article_with_the_same_news_should_not_alert():
    judge = ScriptedJudge({"facts": ("a",)}, {"new_info": False}, {"facts": ("b",)})
    rows = check([label(2, update=1), label(1), label(0)], judge)
    assert [row.expected for row in rows] == [True, False, True]
    assert [row.alerted for row in rows] == [True, False, True]
    assert [r.sent_facts for [r] in judge.batches] == [(), ("a",), ("a",)]


def test_a_page_delivered_twice_is_judged_once():
    judge = ScriptedJudge()
    assert len(check([label(0), label(0)], judge)) == 1


def test_an_alert_without_facts_counts_as_its_title_like_in_the_pipeline():
    judge = ScriptedJudge({"facts": ()})
    check([label(0), label(1)], judge)
    assert [r.sent_facts for [r] in judge.batches] == [(), ("Title 0",)]


def test_news_that_was_missed_is_still_wanted_from_the_next_article():
    judge = ScriptedJudge({"relevant": False})
    rows = check([label(0), label(1)], judge)
    assert [(row.expected, row.alerted) for row in rows] == [(True, False), (True, True)]


def test_negative_rows_are_judged_apart_and_should_not_alert():
    judge = ScriptedJudge()
    rows = check([label(0), label(1, "negative")], judge)
    assert [(row.expected, row.alerted) for row in rows] == [(True, True), (False, True)]
    assert [r.sent_facts for [r] in judge.batches] == [(), ()]
    text = judge_check.report(rows, judge.config.prices)
    assert "1 of 1 wanted alerts sent, 1 of 1 unwanted alerts sent" in text
    assert "WRONG" in text and "MISSED" not in text


def test_heldout_monitors_are_refused():
    judge = ScriptedJudge()
    with pytest.raises(ValueError, match="held-out.*: quakes"):
        check([label(0)], judge, monitors=(QUAKE,), side="heldout")
    assert judge.batches == []


def test_the_command_refuses_a_heldout_monitor_and_covers_all_dev_rows():
    cli = CliRunner()
    shown = cli.invoke(app, ["judge-check", "--fakes", "--all"])
    assert shown.exit_code == 0, shown.output
    assert "dev rows" in shown.stdout
    refused = cli.invoke(app, ["judge-check", "--fakes", "--monitor", "analyst-downgrades"])
    assert refused.exit_code == 2 and "held-out" in refused.output
