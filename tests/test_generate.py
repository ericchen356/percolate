"""The monitor generator, through the real SDK with a scripted transport. No network."""

import json
import threading
from collections import Counter

import httpx2
import pytest
from test_judge import answer, calls
from typer.testing import CliRunner
from worlds import T0, at

from percolate.cli import app
from percolate.config import load_config
from percolate.fakes import FakeEmbedder
from percolate.monitors import generate as gen

CONFIG = load_config().generate
EXAMPLES = ["One event", "Another event", "A third event"]


class Writer:
    """Answers with the reply listed for the headline, or with a monitor about it."""

    def __init__(self, replies=()):
        self.replies = {title: list(texts) for title, texts in dict(replies).items()}
        self.requests = []
        self.lock = threading.Lock()

    def __call__(self, request):
        sent = json.loads(request.content)
        title = sent["messages"][0]["content"].partition("Headline: ")[2]
        with self.lock:
            self.requests.append(sent)
            script = self.replies.get(title)
            reply = script.pop(0) if script else draft(f"News about {title}")
        status, body = answer(text=reply)
        return httpx2.Response(status, json=body)


def draft(query, examples=EXAMPLES, usable=True):
    return json.dumps({"usable": usable, "query": query, "examples": examples})


def seeds(*titles, minutes=0):
    return [gen.Seed(title=title, time_seen=at(minutes)) for title in titles]


def run(tmp_path, writer, titles, count, created_at=None):
    return gen.generate(
        seeds(*titles),
        count,
        created_at or at(1),
        CONFIG,
        calls(tmp_path, writer),
        FakeEmbedder(64),
        concurrency=4,
    )


@pytest.mark.parametrize("count, others", [(20, 3), (100, 5), (2000, 100), (3, 0)])
def test_about_one_in_twenty_is_not_push_and_every_type_occurs(count, others):
    plan = Counter(gen.type_plan(count, 0.05))
    assert plan.total() == count
    assert plan["push"] == count - others
    assert len(plan) == (4 if others else 1)


def test_one_monitor_per_seed_in_seed_order(tmp_path):
    writer = Writer()
    found = run(tmp_path, writer, ["alpha", "bravo", "charlie", "delta", "echo"], 4)
    assert [m.query for m in found.monitors] == [
        f"News about {t}" for t in ("alpha", "bravo", "charlie", "delta")
    ]
    assert Counter(m.mtype for m in found.monitors) == dict.fromkeys(
        ("push", "aggregate", "negative", "broad"), 1
    )
    assert found.monitors[0].monitor_id == "news-about-alpha"
    assert all(m.created_at == at(1) and m.examples == tuple(EXAMPLES) for m in found.monitors)
    assert len(writer.requests) == 4  # the spare seed costs nothing


def test_push_monitors_take_turns_in_style(tmp_path):
    writer = Writer()
    run(tmp_path, writer, ["alpha", "bravo", "charlie"], 3)
    asked = [r["messages"][0]["content"] for r in writer.requests]
    assert len({line for text in asked for line in text.splitlines() if "Style:" in line}) == 3


def test_a_rejected_seed_gives_its_type_to_the_next_seed(tmp_path):
    near_copy = draft("News about bravo")
    writer = Writer({"alpha": [draft("", [], usable=False)], "charlie": [near_copy]})
    titles = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"]
    found = run(tmp_path, writer, titles, 4)
    assert Counter(m.mtype for m in found.monitors).keys() == {
        "push",
        "aggregate",
        "negative",
        "broad",
    }
    reasons = dict(found.rejected)
    assert reasons["alpha"] == "not news"
    assert "too close" in reasons["charlie"]


def test_a_bad_answer_is_asked_for_once_more(tmp_path):
    two = draft("News about alpha", EXAMPLES[:2])
    writer = Writer({"alpha": [two], "bravo": [two, "not json"]})
    found = run(tmp_path, writer, ["alpha", "bravo"], 2)
    assert [m.monitor_id for m in found.monitors] == ["news-about-alpha"]
    assert [title for title, _ in found.rejected] == ["bravo"]
    assert len(writer.requests) == 4


@pytest.mark.parametrize("bad", [("  ", EXAMPLES), ("News", ["a", "a ", " b", ""])])
def test_blanks_and_repeats_do_not_count(tmp_path, bad):
    writer = Writer({"alpha": [draft(*bad), draft(*bad)]})
    assert run(tmp_path, writer, ["alpha"], 1).monitors == []


def test_a_second_run_is_free_and_identical(tmp_path):
    first = run(tmp_path, Writer(), ["alpha", "bravo"], 2)
    writer = Writer()
    assert run(tmp_path, writer, ["alpha", "bravo"], 2) == first
    assert writer.requests == []


def test_seeds_from_the_replay_window_are_refused(tmp_path):
    with pytest.raises(ValueError, match="not older"):
        run(tmp_path, Writer(), ["alpha"], 1, created_at=T0)


def test_equal_ids_get_a_number():
    assert gen._name("Any AI news!", {"any-ai-news", "any-ai-news-2"}) == "any-ai-news-3"
    assert gen._name("地震", set()) == "monitor"


def test_the_command_reports_seeds_that_are_too_new(tmp_path):
    source = tmp_path / "seeds.jsonl"
    source.write_text(seeds("alpha")[0].model_dump_json() + "\n", encoding="utf-8")
    args = ["generate-monitors", str(source), str(tmp_path / "out.jsonl"), "--count", "1"]
    shown = CliRunner().invoke(app, [*args, "--created-at", "2020-01-01"])
    assert shown.exit_code == 2 and "not older" in shown.output
