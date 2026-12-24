"""Behaviour of the full replay on fakes, on every path."""

import pytest
from worlds import ACME, END, FILLER, FUNDING, QUAKE, T0, UPDATE, at, fixed_config, monitor, page

from percolate import ledger, runner

ACME_PAGE = page("acme.example/news", 10, "Acme AI closes round", FUNDING)


def replay(*pages, monitors=(ACME, QUAKE), paths=runner.ALL_PATHS, **overrides):
    return runner.replay([FILLER, *pages, END], monitors, fixed_config(**overrides), paths)


def alerts(result, path):
    return [a for a in result.alerts if a.path == path]


def records(result, kind, path="push"):
    return [r for r in result.records if r.type == kind and r.path == path]


@pytest.mark.parametrize("path", runner.ALL_PATHS)
class TestTraps:
    def sent(self, path, *pages):
        return alerts(replay(*pages, paths=[path]), path)

    def test_paraphrase_alerts_once(self, path):
        found = self.sent(path, ACME_PAGE)
        assert [(a.monitor_id, a.sources) for a in found] == [
            ("acme-funding", ("https://acme.example/news",))
        ]

    def test_redelivered_page_alerts_once(self, path):
        again = ACME_PAGE.model_copy(update={"time_seen": at(90)})
        assert len(self.sent(path, ACME_PAGE, again)) == 1

    def test_typo_fix_sends_nothing(self, path):
        typo = FUNDING.replace("planning", "planing")
        first = page("acme.example/news", 10, "Acme AI closes round", typo)
        fixed = page("acme.example/news", 90, "Acme AI closes round", FUNDING)
        result = replay(first, fixed, paths=[path])
        assert len(alerts(result, path)) == 1
        assert [r.reason for r in records(result, "event_dropped", path)] == ["no_new_text"]

    def test_changed_number_alerts_again(self, path):
        edited = page(
            "acme.example/news", 90, "Acme AI closes round", FUNDING.replace("$20M", "$30M")
        )
        found = self.sent(path, ACME_PAGE, edited)
        assert len(found) == 2
        assert found[0].story_id == found[1].story_id
        assert found[1].facts == ("$30",)

    def test_republished_copy_is_not_judged_again(self, path):
        copy = page("wire.example/acme", 90, "Acme AI closes round", FUNDING)
        result = replay(ACME_PAGE, copy, paths=[path])
        assert len(alerts(result, path)) == 1
        skipped = [r.monitor_id for r in records(result, "judge_skipped", path)]
        assert skipped.count("acme-funding") == 1

    def test_later_article_with_a_new_fact_alerts_again(self, path):
        later = page("paper.example/acme", 90, "Acme AI closes bigger round", UPDATE)
        found = self.sent(path, ACME_PAGE, later)
        assert len(found) == 2
        assert found[0].story_id == found[1].story_id


@pytest.mark.xfail(strict=True, reason="needs real story clustering (M3)")
def test_same_story_in_other_words_alerts_once():
    reworded = page(
        "blog.example/post",
        90,
        "Warehouse startup Acme AI lands fresh funding",
        "Sequoia is backing the maker of logistics tools, which raises twenty million dollars.",
    )
    assert len(alerts(replay(ACME_PAGE, reworded), "push")) == 1


@pytest.mark.xfail(strict=True, reason="needs a real cross-encoder and judge (M2)")
def test_same_words_on_another_topic_sends_nothing():
    other = page("acme.example/jobs", 10, "Acme AI hires a new head of design", "She starts soon.")
    assert alerts(replay(other), "push") == []


def test_two_replays_are_identical():
    first, second = replay(ACME_PAGE), replay(ACME_PAGE)
    assert first.alerts == second.alerts
    assert first.records == second.records


def test_measured_time_never_changes_a_decision():
    later = page("paper.example/acme", 11, "Acme AI closes bigger round", UPDATE)
    slow = replay(ACME_PAGE, later, latency={"stopwatch": "fixed", "fixed_s": 4000.0})
    fast = replay(ACME_PAGE, later)
    assert [a.alert_id for a in slow.alerts] == [a.alert_id for a in fast.alerts]


def test_push_latency_is_the_sum_of_its_stages():
    # Fixed 0.5 s each: diff, embed, cluster, match, cross-encoder, judge.
    [alert] = alerts(replay(ACME_PAGE), "push")
    assert alert.event_time == at(10)
    assert (alert.alert_time - alert.event_time).total_seconds() == 3.0


def test_pull_latency_is_the_wait_for_the_run_plus_search_and_judge():
    result = replay(ACME_PAGE)
    [alert] = alerts(result, "pull")
    [judged] = [
        r
        for r in records(result, "judged", "pull")
        if r.event_id in alert.source_event_ids and r.monitor_id == alert.monitor_id
    ]
    assert at(10) <= judged.at <= at(70)
    [run] = [r for r in records(result, "search_run", "pull") if r.at == judged.at]
    assert run.monitor_id == "acme-funding"
    # Search 0.5 s, then the judge 0.5 s. Other stories in the run are judged in parallel.
    assert (alert.alert_time - judged.at).total_seconds() == 1.0


def test_pull_finds_the_last_event_and_is_not_charged_for_runs_after_the_window():
    last = page("acme.example/news", 180, "Acme AI closes round", FUNDING)
    result = replay(last, paths=["pull"])
    assert len(alerts(result, "pull")) == 1
    runs = records(result, "search_run", "pull")
    assert {r.charged for r in runs if r.at <= at(180)} == {True}
    assert {r.charged for r in runs if r.at > at(180)} == {False}
    assert result.summary["paths"]["pull"]["ops"]["search"] == sum(r.at <= at(180) for r in runs)


def test_pull_run_shape_follows_the_config():
    many = [page(f"n.example/{i}", 1 + i / 100, f"Item {i}", f"Report {i}") for i in range(60)]
    result = replay(*many, monitors=[ACME], paths=["pull"])
    first, second, *_ = records(result, "search_run", "pull")
    assert (first.k, second.k) == (10, 40)
    assert second.already_seen == len(first.new_hits)
    assert (first.at - first.since).total_seconds() == 48 * 3600
    judged_per_run = [r for r in records(result, "judged", "pull") if r.at == second.at]
    assert len(judged_per_run) <= 10
    assert len(second.over_cap) == len(second.new_hits) - 10


def test_gated_pull_judges_fewer_pairs_and_keeps_the_alert():
    summary = (result := replay(ACME_PAGE)).summary["paths"]
    assert summary["pull_gated"]["ops"]["judge_call"] < summary["pull"]["ops"]["judge_call"]
    assert {a.alert_id for a in alerts(result, "pull_gated")} == {
        a.alert_id for a in alerts(result, "pull")
    }


def test_other_monitor_types_are_routed_to_pull():
    broad = monitor("any-acme", "Acme AI news", mtype="broad")
    result = replay(ACME_PAGE, monitors=[broad])
    assert alerts(result, "push") == []
    assert [r.route for r in records(result, "monitor_routed")] == ["pull"]
    assert len(alerts(result, "pull")) == 1


def test_no_monitors_is_a_valid_run():
    result = replay(ACME_PAGE, monitors=[])
    assert result.alerts == []


def test_bad_input_is_rejected():
    with pytest.raises(ValueError, match="nothing to replay"):
        runner.replay([], [ACME], fixed_config())
    late = ACME.model_copy(update={"created_at": at(5)})
    with pytest.raises(ValueError, match="acme-funding"):
        replay(monitors=[late])
    with pytest.raises(NotImplementedError, match="judge"):
        replay(components={"judge": "real"})


def test_operations_are_counted_once_per_unit_of_work():
    result = replay(ACME_PAGE, paths=["push"])
    ops = result.summary["paths"]["push"]["ops"]
    assert ops[ledger.EMBED_PASSAGE] == ops[ledger.ANN_LOOKUP] == 3  # three one-passage pages
    assert ops[ledger.CE_PAIR] == len(records(result, "candidate_scored"))
    assert ops[ledger.JUDGE_CALL] == len(records(result, "judged")) == 1
    assert T0 == result.records[0].at
