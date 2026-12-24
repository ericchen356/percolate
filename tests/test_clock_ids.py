from datetime import UTC, datetime, timedelta

import pytest

from percolate import ids
from percolate.clock import FixedStopwatch, LiveStopwatch, SimClock

T0 = datetime(2026, 12, 14, tzinfo=UTC)


def test_sim_clock_only_moves_forward():
    clock = SimClock(T0)
    clock.advance_to(T0 + timedelta(hours=1))
    clock.advance_to(T0 + timedelta(hours=1))
    assert clock.now() == T0 + timedelta(hours=1)
    with pytest.raises(ValueError, match="cannot go back"):
        clock.advance_to(T0)


def test_sim_clock_rejects_naive_time():
    with pytest.raises(ValueError, match="timezone-aware"):
        SimClock(datetime(2026, 12, 14))


def test_stopwatches():
    with LiveStopwatch().measure() as live:
        sum(range(1000))
    assert live.seconds > 0 and live.source == "live"
    with FixedStopwatch(0.25).measure() as fixed:
        pass
    assert fixed.seconds == 0.25 and fixed.source == "fixed"


def test_ids_are_pinned():
    # A change here invalidates every stored run, label and cache entry.
    assert ids.event_id("https://a.example/x", ids.content_hash("Title", "hello")).startswith(
        "0e28b19712118ad6"
    )


def test_id_parts_cannot_run_together():
    assert ids.alert_id("m1", "2x", "d") != ids.alert_id("m12", "x", "d")


def test_content_hash_ignores_whitespace_only():
    assert ids.content_hash("T  t", "a  b\n") == ids.content_hash("T t", "a b")
    assert ids.content_hash("T", "a b") != ids.content_hash("T", "A b")


def test_content_hash_covers_the_title():
    assert ids.content_hash("Outage", "a") != ids.content_hash("Resolved", "a")
    assert ids.content_hash("a b", "c") != ids.content_hash("a", "b c")


def test_facts_digest_ignores_order_case_and_repeats():
    assert ids.facts_digest(["B x", "a"]) == ids.facts_digest(["A", "b  X", "a"])
    assert ids.facts_digest(["a"]) != ids.facts_digest(["a", "b"])


def test_cache_key_depends_on_every_field_of_the_request():
    request = {
        "model": "m",
        "system": "s",
        "max_tokens": 9,
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": "low", "format": {"schema": {"type": "object"}}},
        "messages": [{"role": "user", "content": "x"}],
    }
    base = ids.cache_key(request)
    assert base == ids.cache_key(dict(reversed(request.items())))
    changed = [
        {"model": "m2"},
        {"system": "s2"},
        {"max_tokens": 10},
        {"thinking": {"type": "disabled"}},
        {"output_config": {"effort": "medium", "format": {"schema": {"type": "object"}}}},
        {"output_config": {"effort": "low", "format": {"schema": {"type": "array"}}}},
        {"messages": [{"role": "user", "content": "y"}]},
        {"a_setting_added_later": 1},
    ]
    keys = {ids.cache_key({**request, **change}) for change in changed}
    assert len(keys) == len(changed) and base not in keys
