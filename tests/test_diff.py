"""The real differ: what counts as new text, and what is noise."""

import pytest
from worlds import ACME, END, FILLER, fixed_config, page

from percolate import fakes, runner
from percolate.config import load_config
from percolate.stream.diff import BlockDiffer

LONG = (
    "The company makes sodium cells for home storage and plans to open its first plant next year."
)


def diff(old, new):
    return BlockDiffer(load_config().diff).diff(old, new)


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        (None, "One.\nTwo.", "One.\nTwo."),
        (None, "  \n ", None),
        ("One.\nTwo.", "One.\n\nTwo.\nThree.", "Three."),
        ("One.\nTwo.", "Two.\nOne.", None),
        ("One.\nTwo.", "Two.", None),
        ("One  two.", "One two.", None),
        ("They raised $20M.", "They raised $30M.", "They raised $30M."),
        ("Led by Sequoia.", "Led by Benchmark.", "Led by Benchmark."),
    ],
)
def test_only_new_blocks_are_kept(old, new, expected):
    assert diff(old, new) == expected
    assert fakes.FakeDiffer().diff(old, new) == expected


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("will emply 140 people", "will employ 140 people"),  # missing letter
        ("the comittee met", "the committee met"),
        ("they recieved it", "they received it"),  # swapped letters
        ("the budgget, again", "the budget, again"),  # extra letter
        ("the offise and the comittee", "the office and the committee"),
    ],
)
def test_typo_fixes_are_dropped(old, new):
    assert diff(old, new) is None


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("prices will increase", "prices will decrease"),
        ("the merger was approved", "the merger was disapproved"),
        ("the merger was legal", "the merger was illegal"),
        ("a loss of 5 million", "a loss of 5 billion"),
        ("he was hired", "he was fired"),
        ("it killed eight people", "it killed eighty people"),
        ("he can now leave", "he can not leave"),  # short words
        ("led by Hanson", "led by Hansen"),  # a name
        ("version 1.24a", "version 1.25a"),
        ("the talks failed", "the talks have failed"),  # a word more
        ("they agreed.", "they agreed?"),  # punctuation
        ("the offise closed on 5 May", "the office closed on 6 May"),  # typo plus a number
    ],
)
def test_anything_that_may_change_the_meaning_is_kept(old, new):
    assert diff(old, new) == new


def test_a_similar_block_added_next_to_the_old_one_is_not_a_typo_fix():
    old = "Service degraded in region north"
    added = "Service degradd in region north"
    assert diff(old, f"{old}\n{added}") == added


@pytest.mark.parametrize(
    "noise",
    [
        "December 14, 2026",
        "Monday, 14 December 2026 at 10:45 UTC",
        "Last updated: 2026-12-14 10:45",
        "Updated 3 minutes ago",
        "10:45 am",
        "1,204 views",
        "12 comments | 3.4K shares",
        "Comments (12)",
        "5 min read",
        "By Dana Whitlock",
        "By Dana Whitlock and J. R. van Dyke, Staff Writer",
        "By Dana Whitlock | December 14, 2026",
        "By Dana Whitlock, Dec. 14, 2026",
    ],
)
def test_dates_counters_and_bylines_are_ignored(noise):
    assert diff(LONG, f"{noise}\n{LONG}") is None


@pytest.mark.parametrize(
    "news",
    [
        "Deaths: 14",
        "14 dead",
        "By Friday, 30 people had died.",
        "By Friday the strike was over",
        "The deadline is December 14, 2026",
        "Updated: the bridge is closed",
        "Resolved at 10:45 UTC",
        "All systems are operational.",
        "31 days",
        "62",
    ],
)
def test_short_blocks_that_say_something_are_kept(news):
    assert diff(LONG, f"{LONG}\n{news}") == news


def test_a_new_page_keeps_its_full_text():
    assert diff(None, f"By Dana Whitlock\n{LONG}") == f"By Dana Whitlock\n{LONG}"


def replay(*pages):
    config = fixed_config(components={"differ": "real"})
    result = runner.replay([FILLER, *pages, END], [ACME], config, ["push"])
    ingested = [r for r in result.records if r.type == "event_ingested" and "acme" in r.url]
    dropped = [r.reason for r in result.records if r.type == "event_dropped"]
    return ingested, dropped, result.alerts


def test_a_change_of_the_headline_only_is_an_event():
    first = page("acme.example/status", 10, "Service status", LONG)
    renamed = page("acme.example/status", 20, "Acme AI raises funding", LONG)
    ingested, dropped, alerts = replay(first, renamed)
    assert [r.is_update for r in ingested] == [False, True]
    assert dropped == []
    assert [a.source_event_ids for a in alerts] == [(ingested[1].event_id,)]


def test_a_typo_fix_in_the_headline_is_not():
    first = page("acme.example/status", 10, "Acme AI anounces plan", LONG)
    fixed = page("acme.example/status", 20, "Acme AI announces plan", LONG)
    ingested, dropped, _ = replay(first, fixed)
    assert len(ingested) == 1 and dropped == ["no_new_text"]
