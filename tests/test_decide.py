"""The shared back half, driven by a scripted judge."""

import pytest
from worlds import ACME, FUNDING, QUAKE, at, fixed_config, page

from percolate import fakes, ledger
from percolate.clock import FixedStopwatch
from percolate.decide import DecisionStage
from percolate.stream.ingest import Ingestor
from percolate.types import Candidate, ModelUsage


class ScriptedJudge(fakes.FakeJudge):
    """Applies queued changes to the fake verdicts, in call order, and keeps the requests."""

    def __init__(self, *changes):
        super().__init__(fixed_config(), FixedStopwatch(2.0))
        self.changes = list(changes)
        self.batches = []

    def judge(self, requests):
        self.batches.append(list(requests))
        ok = {"relevant": True, "legitimate": True, "new_info": True, "timely": True}
        return [
            v.model_copy(update={**ok, **(self.changes.pop(0) if self.changes else {})})
            for v in super().judge(requests)
        ]


class World:
    def __init__(self, *changes, pages):
        self.judge, self.log = ScriptedJudge(*changes), ledger.MemoryLedger()
        config, stopwatch = fixed_config(), FixedStopwatch(0.5)
        state = fakes.FakeSentState(30)
        ingestor = Ingestor(
            "push",
            config,
            fakes.FakeDiffer(),
            fakes.FakeEmbedder(384),
            fakes.FakeStoryClusterer(48, 0.8, 0.5),
            state,
            stopwatch,
            self.log,
        )
        items = [item for p in pages if (item := ingestor.ingest(p))]
        self.ids = [item.event.event_id for item in items]
        events = {item.event.event_id: item for item in items}
        monitors = {m.monitor_id: m for m in (ACME, QUAKE)}
        self.stage = DecisionStage("push", monitors, events, state, self.judge, self.log)

    def decide(self, *pairs, minutes=20):
        candidates = [
            Candidate(event_id=self.ids[e], monitor_id=m.monitor_id, path="push") for e, m in pairs
        ]
        return self.stage.decide(candidates, at=at(minutes), lead_s=1.0)

    def suppressed(self):
        return [r.reasons for r in self.log.records if r.type == "alert_suppressed"]


NEWS = page("acme.example/news", 10, "Acme AI closes round", FUNDING)
COPY = page("wire.example/acme", 11, "Acme AI closes round", FUNDING)
BIGGER = page("acme.example/news", 12, "Acme AI closes round", FUNDING.replace("$20M", "$30M"))


@pytest.mark.parametrize("check", ["relevant", "legitimate", "new_info", "timely"])
def test_each_failed_check_stops_the_alert(check):
    world = World({check: False}, pages=[NEWS])
    assert world.decide((0, ACME)) == []
    assert world.suppressed() == [(check,)]


@pytest.mark.parametrize("status", ["parse_error", "refused"])
def test_a_judge_failure_sends_nothing_and_lets_a_copy_be_judged(status):
    world = World({"status": status}, pages=[NEWS, COPY])
    assert world.decide((0, ACME)) == []
    assert world.suppressed() == [(status,)]
    assert len(world.decide((1, ACME))) == 1


def test_a_copy_of_a_rejected_change_is_skipped():
    world = World({"relevant": False}, pages=[NEWS, COPY])
    world.decide((0, ACME))
    assert world.decide((1, ACME)) == []
    assert len(world.judge.batches) == 1


def test_one_story_in_one_batch_is_judged_in_order_with_the_facts_already_sent():
    world = World({"facts": ("raised $20M",)}, {"facts": ("raised $30M",)}, pages=[NEWS, BIGGER])
    alerts = world.decide((1, ACME), (0, ACME))
    assert [[r.event.event_id for r in batch] for batch in world.judge.batches] == [
        [world.ids[0]],
        [world.ids[1]],
    ]
    assert world.judge.batches[1][0].sent_facts == ("raised $20M",)
    # 1 s of matching, then 2 s per verdict, one after the other.
    assert [(a.alert_time - at(20)).total_seconds() for a in alerts] == [3.0, 5.0]


def test_different_monitors_are_judged_in_one_batch_with_separate_facts():
    world = World(pages=[NEWS])
    alerts = world.decide((0, ACME), (0, QUAKE))
    assert len(world.judge.batches) == 1
    assert [(a.alert_time - at(20)).total_seconds() for a in alerts] == [3.0, 3.0]
    assert alerts[0].alert_id != alerts[1].alert_id


def test_the_same_facts_are_never_sent_twice():
    facts = {"facts": ("raised money",)}
    world = World(facts, facts, pages=[NEWS, BIGGER])
    assert len(world.decide((0, ACME), (1, ACME))) == 1
    assert world.suppressed() == [("already_sent",)]


def test_a_verdict_without_facts_falls_back_to_the_title():
    world = World({"facts": ()}, pages=[NEWS])
    [alert] = world.decide((0, ACME))
    assert alert.facts == ("Acme AI closes round",)


def test_facts_expire_after_the_ttl():
    world = World(pages=[NEWS, BIGGER])
    world.decide((0, ACME))
    world.decide((1, ACME), minutes=20 + 31 * 24 * 60)
    assert world.judge.batches[1][0].sent_facts == ()


def test_judge_input_does_not_depend_on_the_path_or_the_run_time():
    world = World(pages=[NEWS])
    world.decide((0, ACME))
    [[request]] = world.judge.batches
    assert set(request.payload()) == {
        *("query", "url", "title", "text", "time_seen", "published", "is_update", "sent_facts")
    }
    assert request.payload()["time_seen"] == at(10).isoformat()


def test_two_calls_to_one_model_are_both_charged():
    usage = tuple(ModelUsage(model="m", input_tokens=n, output_tokens=1) for n in (100, 20))
    world = World({"usage": usage}, pages=[NEWS])
    world.decide((0, ACME))
    [judged] = [r for r in world.log.records if r.type == "judged"]
    assert (judged.ops["judge_in:m"], judged.ops["judge_out:m"]) == (120, 2)
