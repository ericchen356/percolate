"""Types, config, ledger and fakes against their contracts."""

import subprocess
import sys
from datetime import datetime, timedelta

import numpy as np
import pytest
from pydantic import ValidationError
from worlds import ACME, FUNDING, QUAKE, T0, at, fixed_config, page

from percolate import fakes, ledger, runner, types
from percolate.clock import FixedStopwatch, LiveStopwatch, SimClock, WallClock
from percolate.config import FAKES, load_config
from percolate.pull.cron import CronScheduler
from percolate.stream.ingest import passages, source_delay


def test_types_round_trip_and_reject_naive_times():
    assert types.Monitor.model_validate_json(ACME.model_dump_json()) == ACME
    news = page("a.example", 1, "T", "x")
    assert types.PageVersion.model_validate_json(news.model_dump_json()) == news
    with pytest.raises(ValidationError):
        types.PageVersion.model_validate({**news.model_dump(), "time_seen": datetime(2026, 12, 14)})


def test_config_rejects_unknown_keys_and_unpriced_judges():
    assert set(fixed_config().components.model_dump().values()) == {"fake"}
    with pytest.raises(ValidationError, match="surprise"):
        load_config(overrides={"match": {"surprise": 1}})
    with pytest.raises(ValidationError, match="no entry for claude-x"):
        load_config(overrides={"judge": {"model": "claude-x"}})
    with pytest.raises(ValidationError, match="no entry for claude-y"):
        load_config(overrides={"generate": {"model": "claude-y"}})
    with pytest.raises(ValidationError, match="fusion_depth"):
        load_config(overrides={"pull": {"fusion_depth": 39}})


def test_overrides_win_over_the_overlay_and_the_overlay_over_the_defaults():
    assert load_config(overlay=FAKES).match.min_score == 0.2
    both = load_config(overlay=FAKES, overrides={"match": {"min_score": 0.3}})
    assert both.match.min_score == 0.3
    assert both.match.top_k == load_config().match.top_k


def test_every_ledger_record_type_round_trips(tmp_path):
    news = page("acme.example/a", 10, "Acme AI closes round", FUNDING)
    copy = page("wire.example/a", 20, "Acme AI closes round", FUNDING)
    again = news.model_copy(update={"time_seen": at(30)})
    off_topic = page("b.example", 40, "Acme AI hires", "Nothing else.")
    result = runner.replay([news, copy, again, off_topic], [ACME, QUAKE], fixed_config())
    written = {r.type for r in result.records}
    union = ledger.LedgerRecord.__origin__.__args__  # type: ignore[attr-defined]
    expected = {t.model_fields["type"].default for t in union}
    assert written == expected
    ledger.dump(result.records, tmp_path / "ledger.jsonl")
    assert ledger.load(tmp_path / "ledger.jsonl") == result.records


def test_count_ops_separates_charged_work():
    def record(charged, n):
        return ledger.CandidateScored(
            path="pull",
            at=T0,
            similarity=1,
            score=1,
            p_relevant=1,
            tau=0.5,
            passed=True,
            ops={"ce_pair": n},
            charged=charged,
        )

    records = [record(True, 2), record(True, 3), record(False, 4)]
    assert ledger.count_ops(records) == {"ce_pair": 9}
    assert ledger.count_ops(records, charged=True) == {"ce_pair": 5}
    assert ledger.count_ops(records, charged=False) == {"ce_pair": 4}


def test_fakes_satisfy_their_protocols():
    # Checked by pyright in runner.build_components; here only that all of them are built.
    parts = runner.build_components(fixed_config(), FixedStopwatch(1))
    assert all(vars(parts).values())
    clocks: list[types.Clock] = [SimClock(T0), WallClock()]
    watches: list[types.Stopwatch] = [FixedStopwatch(1), LiveStopwatch()]
    assert clocks and watches


def test_fakes_give_the_same_output_in_another_process():
    code = (
        "from percolate.fakes import FakeEmbedder\n"
        "print(FakeEmbedder(64).embed(['Acme AI closes a $20M round'], 'passage').tolist())"
    )
    runs = [
        subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
        for _ in range(2)
    ]
    assert runs[0].stdout == runs[1].stdout != ""


def test_monitor_index_takes_the_best_vector_and_can_remove():
    index = fakes.FakeMonitorIndex()
    index.add("a", np.array([[1, 0], [0, 1]], dtype=np.float32))
    index.add("b", np.array([[0.6, 0.8]], dtype=np.float32))
    hits = index.search(np.array([[0, 1]], dtype=np.float32), 5)
    assert [h.monitor_id for h in hits] == ["a", "b"]
    assert hits[0].score == 1.0
    index.remove("a")
    assert [h.monitor_id for h in index.search(np.array([[0, 1]], dtype=np.float32), 5)] == ["b"]


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        (None, "One.\nTwo.", "One.\nTwo."),
        ("One.\nTwo.", "One.\nTwo.\nThree.", "Three."),
        ("The comittee met.", "The committee met.", None),
        ("They raised $20M.", "They raised $30M.", "They raised $30M."),
        ("Led by Sequoia.", "Led by Benchmark.", "Led by Benchmark."),
        ("One.\nTwo.", "Two.", None),
    ],
)
def test_differ(old, new, expected):
    assert fakes.FakeDiffer().diff(old, new) == expected


def test_passages_put_title_and_lead_first_and_are_capped():
    config = fixed_config()
    parts = runner.build_components(config, FixedStopwatch(1))
    result = runner.replay([page("a.example", 0, "T", " ".join(["w"] * 1000))], [], config)
    assert result.summary["paths"]["push"]["ops"]["embed_passage"] == 3
    assert parts is not None
    event = types.ChangeEvent(
        event_id="e",
        url="u",
        source="s",
        time_seen=T0,
        published=None,
        title="Title",
        new_text="a b c d e",
        old_hash=None,
        new_hash="h",
        is_update=False,
    )
    assert passages(event, 2, 2) == ["Title\na b", "c d"]
    assert source_delay(event) is None
    earlier = event.model_copy(update={"published": T0 - timedelta(minutes=5)})
    assert source_delay(earlier) == 300
    date_only = event.model_copy(update={"published": T0, "time_seen": T0 + timedelta(hours=9)})
    assert source_delay(date_only) is None
    later = event.model_copy(update={"published": T0 + timedelta(minutes=5)})
    assert source_delay(later) is None


def test_schedule_is_staggered_stable_and_covers_the_window():
    monitors = [ACME.model_copy(update={"monitor_id": f"m{i}"}) for i in range(50)]
    hour = timedelta(hours=1)
    end = T0 + timedelta(hours=3)
    runs = list(CronScheduler(hour, 7).runs(monitors, T0, end))
    assert runs == list(CronScheduler(hour, 7).runs(monitors, T0, end))
    assert [r.at for r in runs] == sorted(r.at for r in runs)
    firsts = [r.at for r in runs if r.is_first]
    assert len(set(firsts)) > 40 and all(T0 <= t < T0 + hour for t in firsts)
    for m in monitors:
        mine = [r.at for r in runs if r.monitor_id == m.monitor_id]
        assert all(b - a == hour for a, b in zip(mine, mine[1:], strict=False))
        assert mine[-1] >= end > mine[-2]


def test_a_monitor_can_set_its_own_schedule():
    daily = ACME.model_copy(update={"schedule": timedelta(days=1)})
    runs = list(CronScheduler(timedelta(hours=1), 7).runs([daily], T0, T0 + timedelta(hours=3)))
    assert runs[0].interval == timedelta(days=1)
    assert len(runs) <= 2
