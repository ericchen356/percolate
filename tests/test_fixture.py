"""The tiny fixture: its files are well formed, and the traps in it do what the plan says."""

from collections import Counter, defaultdict

import pytest
from worlds import fixed_config

from percolate import ids, invariants, rundir, runner
from percolate.config import ROOT
from percolate.eval.labels import load_labels
from percolate.eval.split import load_split, split_monitors
from percolate.overlap import jaccard, words
from percolate.stream.replay import load_monitors, load_pages

TINY = ROOT / "tests/fixtures/tiny"
PAGES = load_pages(TINY / "pages.jsonl")
MONITORS = load_monitors(TINY / "monitors.jsonl")
LABELS = load_labels(TINY)
BY_KEY = {page.key: page for page in PAGES}
needs_labels = pytest.mark.skipif(LABELS is None, reason="labels.jsonl is not approved yet")


def event_id(key):
    return ids.event_id(BY_KEY[key].url, ids.content_hash(BY_KEY[key].title, BY_KEY[key].text))


def test_pages_have_unique_keys_and_enough_variety():
    assert len(BY_KEY) == len(PAGES)
    sources = Counter(page.source == "ccnews" for page in PAGES)
    assert sources[True] >= 200
    assert sources[False] >= 40


def test_only_short_leads_of_published_articles_are_stored():
    assert all(len(page.text.split()) <= 60 for page in PAGES if page.source == "ccnews")


def test_invented_pages_are_on_example_domains():
    hosts = [page.url.split("/")[2] for page in PAGES if page.source != "ccnews"]
    assert all(host.endswith(".example") for host in hosts)


def test_monitors_cover_every_type_and_start_before_the_first_page():
    assert Counter(m.mtype for m in MONITORS) == {
        "push": 48,
        "aggregate": 4,
        "negative": 4,
        "broad": 4,
    }
    assert len({m.monitor_id for m in MONITORS}) == len(MONITORS)
    assert all(3 <= len(m.examples) <= 5 for m in MONITORS)
    assert max(m.created_at for m in MONITORS) < PAGES[0].time_seen


def test_the_split_is_frozen_as_it_was_when_the_labels_were_approved():
    config = fixed_config()
    types = {m.monitor_id: m.mtype for m in MONITORS}
    frozen = load_split(TINY, types, config.eval.dev_fraction, config.seed)
    assert frozen == split_monitors(types, config.eval.dev_fraction, 7)
    # Another seed must not move anyone.
    assert frozen == load_split(TINY, types, config.eval.dev_fraction, 8)


def test_example_headlines_are_not_copied_from_the_pages():
    # An example that repeats a page title would hand the matcher the answer.
    titles = [set(words(page.title)) for page in PAGES]
    leaks = [
        example
        for monitor in MONITORS
        for example in monitor.examples
        if max(jaccard(set(words(example)), title) for title in titles) >= 0.6
    ]
    assert leaks == []


@needs_labels
def test_labels_are_consistent():
    assert LABELS is not None
    push = {m.monitor_id for m in MONITORS if m.mtype == "push"}
    seen: dict[tuple[str, str], tuple] = {}
    updates = defaultdict(dict)
    for item in LABELS:
        label = item.label
        assert label.monitor_id in push
        verdict = (label.label, label.story, label.update)
        assert seen.setdefault((label.monitor_id, item.event_id), verdict) == verdict
        assert (label.story is not None) == (label.label == "positive")
        if label.story:
            first = updates[label.monitor_id, label.story]
            when = BY_KEY[label.page].time_seen
            first[label.update] = min(when, first.get(label.update, when))
    assert {monitor for monitor, _ in updates} == push
    for story, first in updates.items():
        assert sorted(first) == list(range(len(first))), story
        assert [first[n] for n in sorted(first)] == sorted(first.values()), story


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    config = fixed_config()
    result = runner.replay(PAGES, MONITORS, config)
    folder = tmp_path_factory.mktemp("tiny") / "run"
    rundir.save(result, config, "tests/fixtures/tiny", folder)
    return rundir.load(folder)


@pytest.mark.slow
def test_replay_of_the_fixture_passes_every_invariant(run):
    assert [c.name for c in invariants.check_run(run) if c.problems] == []


@pytest.mark.slow
def test_alert_counts_on_fakes_are_unchanged_since_m0(run):
    counts = {path: summary["alerts"] for path, summary in run.summary["paths"].items()}
    assert counts == {"push": 85, "pull": 138, "pull_gated": 103}


@pytest.mark.slow
def test_two_replays_give_the_same_alerts(run):
    again = runner.replay(PAGES, MONITORS, fixed_config())
    assert [a.alert_id for a in again.alerts] == [a.alert_id for a in run.alerts]


@pytest.mark.slow
@pytest.mark.parametrize("path", runner.ALL_PATHS)
def test_traps(run, path):
    dropped = [r.reason for r in run.records if r.path == path and r.type == "event_dropped"]
    assert len(dropped) == 2  # the redelivered page and the typo fix

    def alerted(monitor_id, key):
        return any(
            a.path == path and a.monitor_id == monitor_id and event_id(key) in a.source_event_ids
            for a in run.alerts
        )

    def judged(monitor_id, key):
        return any(
            r.path == path
            and r.type == "judged"
            and (r.monitor_id, r.event_id) == (monitor_id, event_id(key))
            for r in run.records
        )

    assert alerted("battery-funding", "hw-corvane-first")
    assert alerted("battery-funding", "hw-corvane-number-edit")
    assert alerted("battery-funding", "hw-corvane-loan")
    assert not judged("battery-funding", "hw-corvane-copy")
    assert not alerted("battery-funding", "hw-battery-advert")
    assert not alerted("battery-funding", "hw-amperly-old")
    assert alerted("school-religion-rulings", "cc-208") != alerted(
        "school-religion-rulings", "cc-213"
    )
