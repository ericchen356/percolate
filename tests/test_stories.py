"""The story clusterer, on hand-made vectors."""

from datetime import timedelta

import numpy as np
import pytest
from worlds import FUNDING, T0

from percolate.config import load_config
from percolate.push.stories import NearestStoryClusterer
from percolate.types import ChangeEvent

CONFIG = load_config().stories.model_copy(
    update={"window_hours": 48, "near_copy_similarity": 0.8, "cluster_similarity": 0.9}
)


def change(name, hours, text, url=None, is_update=False):
    return ChangeEvent(
        event_id=name,
        url=url or f"https://{name}.example",
        source="testsite",
        time_seen=T0 + timedelta(hours=hours),
        published=None,
        title="",
        new_text=text,
        old_hash=None,
        new_hash=name,
        is_update=is_update,
    )


def towards(degrees):
    """Unit vectors in a plane: 20 degrees apart is a similarity of 0.94, 30 is 0.87."""
    angle = np.radians(degrees)
    return np.array([[np.cos(angle), np.sin(angle)]], dtype=np.float32)


@pytest.fixture
def stories():
    return NearestStoryClusterer(CONFIG)


def test_a_change_joins_the_most_similar_story_above_the_threshold(stories):
    a = stories.assign(change("a", 0, "one"), towards(0))
    b = stories.assign(change("b", 1, "two"), towards(40))
    near_b = stories.assign(change("c", 2, "three"), towards(25))
    alone = stories.assign(change("d", 3, "four"), towards(90))
    assert (a.tier, b.tier, near_b.tier, alone.tier) == ("new", "new", "cluster", "new")
    assert near_b.story_id == b.story_id
    assert near_b.similarity == pytest.approx(np.cos(np.radians(15)))
    assert near_b.copy_group == "c"  # not a copy, so the judge still reads it
    assert len({a.story_id, b.story_id, alone.story_id}) == 3


def test_a_story_follows_an_event_that_moves_on(stories):
    first = stories.assign(change("a", 0, "one"), towards(0))
    stories.assign(change("b", 1, "two"), towards(20))
    assert stories.assign(change("c", 2, "three"), towards(40)).story_id == first.story_id


def test_only_changes_within_the_window_count(stories):
    old = stories.assign(change("a", 0, FUNDING), towards(0))
    assert stories.assign(change("b", 48, "two"), towards(0)).story_id == old.story_id
    late = stories.assign(change("c", 97, FUNDING), towards(0))
    assert (late.tier, late.story_id == old.story_id) == ("new", False)


def test_a_copy_is_recognised_by_its_words_and_numbers(stories):
    first = stories.assign(change("a", 0, FUNDING), towards(0))
    copy = stories.assign(change("b", 1, FUNDING + " Read more."), towards(90))
    assert (copy.tier, copy.story_id, copy.copy_group) == ("near_copy", first.story_id, "a")
    other = stories.assign(change("c", 2, FUNDING.replace("$20M", "$30M")), towards(5))
    assert (other.tier, other.story_id, other.copy_group) == ("cluster", first.story_id, "c")


def test_an_edit_stays_in_the_story_of_its_page(stories):
    page = stories.assign(change("a", 0, "one", url="https://x"), towards(0))
    stories.assign(change("b", 1, "two"), towards(90))
    edit = stories.assign(change("c", 2, "three", url="https://x", is_update=True), towards(90))
    assert (edit.tier, edit.story_id) == ("same_page", page.story_id)
    late = change("d", 60, "four", url="https://x", is_update=True)
    assert stories.assign(late, towards(45)).tier == "new"
