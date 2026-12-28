"""Behaviour of the full replay on fakes, on every path."""

from collections import Counter
from datetime import timedelta

import pytest
from worlds import (
    ACME,
    END,
    FILLER,
    FUNDING,
    QUAKE,
    T0,
    UPDATE,
    at,
    event_of,
    fixed_config,
    monitor,
    page,
)

from percolate import fakes, ledger, runner
from percolate.config import load_config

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


@pytest.mark.live
@pytest.mark.xfail(strict=True, reason="similarity 0.89, and a cut below 0.92 loses news (D-035)")
def test_same_story_in_other_words_alerts_once(socket_enabled):
    reworded = page(
        "blog.example/post",
        90,
        "Warehouse startup Acme AI lands fresh funding",
        "Sequoia is backing the maker of logistics tools, which raises twenty million dollars.",
    )
    result = runner.replay([FILLER, ACME_PAGE, reworded, END], [ACME], load_config(), ["push"])
    assert [a.sources for a in result.alerts] == [(ACME_PAGE.url,)]


@pytest.mark.live
def test_same_words_on_another_topic_sends_nothing(socket_enabled):
    """The word-comparing fakes get this wrong. The gate lets the page through as well (0.47
    against tau 0.36), so it is the judge that stops it."""
    hire = page("acme.example/jobs", 10, "Acme AI hires a new head of design", "She starts soon.")
    result = runner.replay([FILLER, hire, ACME_PAGE, END], [ACME], load_config(), ["push"])
    assert [a.sources for a in result.alerts] == [(ACME_PAGE.url,)]


def test_warm_up_makes_the_same_judge_requests_as_the_replay(monkeypatch):
    asked = []
    judge = fakes.FakeJudge.judge

    def recording(self, requests):
        asked.extend(request.model_dump_json() for request in requests)
        # An unusable answer leaves its copy group open, so the next copy is judged.
        return [
            v.model_copy(update={"status": "parse_error"})
            if request.event.url.endswith("/unusable")
            else v
            for v, request in zip(judge(self, requests), requests, strict=True)
        ]

    monkeypatch.setattr(fakes.FakeJudge, "judge", recording)
    pages = [
        FILLER,
        ACME_PAGE,
        # The same story again at one moment, so the second one depends on the facts just sent.
        page("paper.example/acme", 90, "Acme AI closes bigger round", UPDATE),
        page("blog.example/acme", 90, "Acme AI closes round, says blog", UPDATE + " It is big."),
        page("quake.example/n", 95, "Earthquake", "A strong earthquake hit the coast of Japan."),
        page("wire.example/acme", 94, "Acme AI closes round", FUNDING),
        page("wire.example/unusable", 96, "Acme AI raises debt funding", "A debt note."),
        page("wire.example/copy", 97, "Acme AI raises debt funding", "A debt note."),
        END,
    ]
    config = fixed_config(pull={"max_judged_per_run": 1})
    plain = runner.replay(pages, (ACME, QUAKE), config)
    alone, asked[:] = Counter(asked), []
    warmed = runner.replay(pages, (ACME, QUAKE), config, warm_up=True)
    assert Counter(asked) == alone + alone
    assert {r.reason for r in plain.records if r.type == "judge_skipped"} == {
        "near_copy",
        "over_cap",
    }
    assert "parse_error" in {r.verdict.status for r in plain.records if r.type == "judged"}
    assert any('"sent_facts":["' in request for request in alone)
    assert (warmed.alerts, warmed.records) == (plain.alerts, plain.records)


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
    assert second.excluded == len(first.new_hits)
    assert (first.at - first.since).total_seconds() == 48 * 3600
    judged_per_run = [r for r in records(result, "judged", "pull") if r.at == second.at]
    assert len(judged_per_run) <= 10
    left = [r for r in records(result, "judge_skipped", "pull") if r.at == second.at]
    assert {r.reason for r in left} == {"over_cap"}
    assert len(left) == len(second.new_hits) - 10


def test_gated_pull_applies_the_cap_after_the_gate_and_scores_each_pair_once():
    news = [
        page(f"n.example/{i}", 1 + i, f"Acme AI raises {word} funding", f"A {word} note.")
        for i, word in enumerate(["seed", "bridge", "growth", "debt"])
    ]
    result = replay(*news, monitors=[ACME], paths=["pull_gated"], pull={"max_judged_per_run": 1})
    scored = [r.event_id for r in records(result, "candidate_scored", "pull_gated")]
    assert len(scored) == len(set(scored))
    settled = records(result, "judged", "pull_gated")
    per_run = Counter(r.at for r in settled)
    last = max(r.at for r in records(result, "search_run", "pull_gated"))
    assert {n for at_time, n in per_run.items() if at_time != last} == {1}
    assert len(settled) == 4


@pytest.mark.parametrize("path", ["pull", "pull_gated"])
def test_the_last_run_has_no_cap_and_only_its_search_is_free(path):
    news = [
        page(f"n.example/{i}", 179, f"Acme AI raises {word} funding", f"A {word} note.")
        for i, word in enumerate(["seed", "bridge", "growth", "debt"])
    ]
    result = replay(*news, monitors=[ACME], paths=[path], pull={"max_judged_per_run": 1})
    judged = [r for r in records(result, "judged", path) if r.at > at(180)]
    assert len(judged) >= 3
    late = [r for r in result.records if r.at > at(180)]
    assert {r.type for r in late if not r.charged} == {"search_run"}
    assert all(r.charged for r in late if r.type != "search_run")


@pytest.mark.parametrize("path", ["pull", "pull_gated"])
def test_near_copies_do_not_use_up_the_cap(path):
    copies = [
        page(f"wire{i}.example/a", 1 + i / 10, "Acme AI closes round", FUNDING) for i in range(3)
    ]
    other = page("n.example/b", 2, "Acme AI raises debt funding", "A debt note.")
    result = replay(*copies, other, monitors=[ACME], paths=[path], pull={"max_judged_per_run": 2})
    skips = records(result, "judge_skipped", path)
    assert [r.reason for r in skips].count("near_copy") == 2
    if path == "pull_gated":
        assert {r.reason for r in skips} == {"near_copy"}


def test_ungated_pull_can_run_a_sample_of_push_type_monitors():
    broad = monitor("any-acme", "Acme AI news", mtype="broad")
    result = replay(ACME_PAGE, monitors=[ACME, QUAKE, broad], pull={"ungated_sample": 1})
    routes = Counter(r.route for r in records(result, "monitor_routed", "pull"))
    assert routes == {"pull": 1, "not_sampled": 2}
    [ran] = {r.monitor_id for r in records(result, "search_run", "pull")}
    assert ran != "any-acme"
    assert len({r.monitor_id for r in records(result, "search_run", "pull_gated")}) == 3


def test_the_gate_reads_the_query_and_the_nearest_example():
    quake = monitor("quakes", "Seismic events", "Bridge opens", "Tremor shakes Gansu villages")
    target = page("n.example/quake", 1, "Tremor shakes Gansu villages", "Houses fell.")
    found = records(replay(target, monitors=[quake]), "candidate_scored")
    [scored] = [r for r in found if r.event_id == event_of(target)]
    assert (scored.example, scored.query_score, scored.example_score) == (1, 0.0, 1.0)
    assert scored.score == 1.0 and scored.passed


def test_the_similarity_scorer_uses_no_cross_encoder_on_either_gated_path():
    result = replay(ACME_PAGE, rerank={"scorer": "similarity"})
    for path in ("push", "pull_gated"):
        assert ledger.CE_PAIR not in result.summary["paths"][path]["ops"]
        scored = records(result, "candidate_scored", path)
        assert scored and all(r.score == r.similarity for r in scored)


def test_gated_pull_makes_the_same_cuts_as_push():
    result = replay(ACME_PAGE)
    pairs = {
        path: {(r.event_id, r.monitor_id) for r in records(result, "candidate_scored", path)}
        for path in ("push", "pull_gated")
    }
    assert pairs["pull_gated"] == pairs["push"]


def test_pull_searches_with_the_example_headlines_too():
    # Only the example mentions these words, so the query alone would rank the page last.
    quake = monitor("quakes", "Seismic events", "Tremor shakes Gansu villages")
    pages = [page(f"n.example/{i}", 1, f"Item {i}", f"Report {i}") for i in range(3)]
    target = page("n.example/quake", 1, "Tremor shakes Gansu villages", "Houses fell.")
    config = {"pull": {"first_run_candidates": 1, "later_run_candidates": 1}}
    result = replay(*pages, target, monitors=[quake], paths=["pull"], **config)
    first = records(result, "search_run", "pull")[0]
    url = next(
        r.url
        for r in records(result, "event_ingested", "pull")
        if r.event_id == first.new_hits[0][0]
    )
    assert url == "https://n.example/quake"


def test_a_new_edit_of_an_old_page_is_not_stale():
    old = {"published": at(-60 * 24 * 90)}
    before = page("acme.example/news", 5, "Acme AI news", "Nothing to report yet.", **old)
    after = page(
        "acme.example/news", 30, "Acme AI news", f"Nothing to report yet.\n{FUNDING}", **old
    )
    result = replay(before, after, monitors=[ACME])
    for path in runner.ALL_PATHS:
        [alert] = alerts(result, path)
        assert alert.event_time == at(30)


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
    with pytest.raises(ValueError, match="more than once: acme-funding"):
        replay(monitors=[ACME, ACME])
    with pytest.raises(ValueError, match="positive: acme-funding"):
        replay(monitors=[ACME.model_copy(update={"schedule": timedelta(0)})])


def test_operations_are_counted_once_per_unit_of_work():
    result = replay(ACME_PAGE, paths=["push"])
    ops = result.summary["paths"]["push"]["ops"]
    assert ops[ledger.EMBED_PASSAGE] == 3  # three one-passage pages
    assert ops[ledger.ANN_COMPARISON] == 3 * 4  # against two monitors of two texts each
    assert ops[ledger.CE_PAIR] == 2 * len(records(result, "candidate_scored"))
    assert ops[ledger.JUDGE_CALL] == len(records(result, "judged")) == 1
    assert T0 == result.records[0].at
