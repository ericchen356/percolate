"""Per-path state. The fake and the SQLite store must behave the same."""

from datetime import timedelta

import pytest
from worlds import T0, at

from percolate import fakes, ids
from percolate.monitors.state import SqliteSentState
from percolate.types import SentRecord

TTL_DAYS = 30


@pytest.fixture(params=["fake", "sqlite", "sqlite file"])
def state(request, tmp_path):
    if request.param == "fake":
        return fakes.FakeSentState(TTL_DAYS)
    return SqliteSentState(TTL_DAYS, tmp_path / "s.db" if "file" in request.param else None)


def record(*facts, monitor="m", story="s", sent_at=T0):
    digest = ids.facts_digest(facts)
    return SentRecord(
        alert_id=ids.alert_id(monitor, story, digest),
        monitor_id=monitor,
        story_id=story,
        facts=facts,
        facts_digest=digest,
        sent_at=sent_at,
    )


def test_an_event_is_new_once(state):
    assert [state.mark_event(e) for e in ("a", "b", "a")] == [True, True, False]


def test_judged_groups_are_kept_per_monitor_and_story(state):
    state.mark_judged("m", "s", "g")
    state.mark_judged("m", "s", "g")
    assert state.was_judged("m", "s", "g")
    others = [("m2", "s", "g"), ("m", "s2", "g"), ("m", "s", "g2")]
    assert not any(state.was_judged(*key) for key in others)


def test_an_alert_is_recorded_once(state):
    assert state.record_sent(record("a"))
    assert not state.record_sent(record("a", sent_at=at(5)))
    assert state.sent_facts("m", "s", at(10)) == ("a",)


def test_facts_come_back_in_the_order_sent_and_only_for_their_monitor_and_story(state):
    for sent in (record("b", "a £5 “fee”"), record("c", story="s2"), record("d", monitor="m2")):
        assert state.record_sent(sent)
    assert state.record_sent(record("A", sent_at=at(1)))
    assert state.sent_facts("m", "s", at(10)) == ("b", "a £5 “fee”", "A")
    assert state.sent_facts("m", "none", at(10)) == ()


def test_sent_facts_expire_after_the_ttl(state):
    state.record_sent(record("a"))
    end = T0 + timedelta(days=TTL_DAYS)
    assert state.sent_facts("m", "s", end) == ("a",)
    assert state.sent_facts("m", "s", end + timedelta(microseconds=1)) == ()


def test_state_survives_reopening_the_file(tmp_path):
    first = SqliteSentState(TTL_DAYS, tmp_path / "s.db")
    first.mark_event("e")
    first.mark_judged("m", "s", "g")
    first.record_sent(record("a", sent_at=at(0.0001)))
    # Not closed first: a crash must not lose what was already sent.
    second = SqliteSentState(TTL_DAYS, tmp_path / "s.db")
    assert not second.mark_event("e")
    assert second.was_judged("m", "s", "g")
    assert not second.record_sent(record("a"))
    assert second.sent_facts("m", "s", at(1)) == ("a",)


def test_two_stores_in_memory_do_not_share_state():
    assert SqliteSentState(TTL_DAYS).mark_event("e")
    assert SqliteSentState(TTL_DAYS).mark_event("e")
