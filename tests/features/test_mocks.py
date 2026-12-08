"""Tests for the features mocks."""

from __future__ import annotations

import pytest

from bull.Modules.features.Contracts import (
    FeaturePlan,
    Idea,
    ItemState,
    ParkResult,
    ResumeResult,
)
from bull.Modules.features.mocks import (
    MockBacklog,
    MockFeatureCycle,
    MockFeatureParker,
    MockFeatureResumer,
    MockIdeaReader,
    sample_item,
)


def test_sample_item_is_queued_with_brief_path() -> None:
    item = sample_item("x-y", "X Y")
    assert item.slug == "x-y"
    assert item.title == "X Y"
    assert item.state is ItemState.QUEUED
    assert item.brief == "docs/features/x-y.md"


def test_backlog_starts_with_two_queued_items() -> None:
    items = MockBacklog().items()
    assert len(items) == 2
    assert all(i.state is ItemState.QUEUED for i in items)


def test_backlog_items_returns_a_copy() -> None:
    b = MockBacklog()
    b.items().clear()
    assert len(b.items()) == 2


def test_backlog_add_appends_queued_item_with_slug() -> None:
    b = MockBacklog()
    item = b.add(Idea("Export CSV!", "Write csv."))
    assert item.slug == "export-csv"
    assert item.description == "Write csv."
    assert item.state is ItemState.QUEUED
    assert b.items()[-1] == item


def test_backlog_add_top_inserts_first() -> None:
    b = MockBacklog()
    item = b.add(Idea("Urgent", "now"), top=True)
    assert b.items()[0] == item


def test_backlog_import_skips_existing_slugs() -> None:
    b = MockBacklog()
    added = b.import_ideas([Idea("Dark mode", "dup"), Idea("Export", "new")])
    assert [i.slug for i in added] == ["export"]
    assert len(b.items()) == 3


def test_backlog_import_empty_adds_nothing() -> None:
    assert MockBacklog().import_ideas([]) == []


def test_backlog_move_uses_one_based_position() -> None:
    b = MockBacklog()
    b.move("dark-mode", 1)
    assert [i.slug for i in b.items()] == ["dark-mode", "reset-button"]


def test_backlog_drop_marks_item_dropped_and_keeps_it() -> None:
    b = MockBacklog()
    b.drop("reset-button")
    states = {i.slug: i.state for i in b.items()}
    assert states == {"reset-button": ItemState.DROPPED, "dark-mode": ItemState.QUEUED}


def test_backlog_records_calls() -> None:
    b = MockBacklog()
    b.items()
    b.drop("dark-mode")
    assert [name for name, _ in b.calls] == ["items", "drop"]


def test_idea_reader_read_returns_canned_ideas_and_records_call() -> None:
    r = MockIdeaReader()
    ideas = r.read("text", "Section")
    assert ideas == r.ideas
    assert r.calls[-1] == ("read", ("text", "Section"))


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Dark Mode", "dark-mode"),
        ("  Hello,   World!! ", "hello-world"),
        ("A_b", "a-b"),
    ],
)
def test_idea_reader_slug_lowercases_and_dashes(title: str, expected: str) -> None:
    assert MockIdeaReader().slug(title, []) == expected


def test_idea_reader_slug_suffixes_when_taken() -> None:
    r = MockIdeaReader()
    assert r.slug("Dark mode", ["dark-mode"]) == "dark-mode-2"
    assert r.slug("Dark mode", ["dark-mode", "dark-mode-2"]) == "dark-mode-3"


def test_idea_reader_slug_is_at_most_40_chars() -> None:
    assert len(MockIdeaReader().slug("word " * 30, [])) <= 40


def test_cycle_start_marks_item_active() -> None:
    c = MockFeatureCycle()
    assert c.start("reset-button").state is ItemState.ACTIVE
    assert c.calls[-1] == ("start", ("reset-button",))


def test_cycle_start_without_slug_records_none() -> None:
    c = MockFeatureCycle()
    c.start()
    assert c.calls[-1] == ("start", (None,))


def test_cycle_plan_returns_configured_plan() -> None:
    c = MockFeatureCycle()
    plan = FeaturePlan({"X": (2,)}, ("Y",), (), True)
    c.feature_plan = plan
    assert c.plan() is plan


def test_cycle_accept_marks_accepted() -> None:
    assert MockFeatureCycle().accept().state is ItemState.ACCEPTED


def test_cycle_abandon_marks_abandoned() -> None:
    assert MockFeatureCycle().abandon().state is ItemState.ABANDONED


def test_backlog_set_state_changes_state_and_keeps_position() -> None:
    b = MockBacklog()
    item = b.set_state("reset-button", ItemState.ACCEPTED)
    assert b.calls[-1] == ("set_state", ("reset-button", ItemState.ACCEPTED, None))
    assert item.state is ItemState.ACCEPTED
    assert b.items()[0] == item


def test_backlog_set_state_sets_base_when_given() -> None:
    b = MockBacklog()
    item = b.set_state("dark-mode", ItemState.ACTIVE, "reset-button")
    assert item.base == "reset-button"
    assert b.items()[1].base == "reset-button"


def test_backlog_set_state_keeps_base_when_none_given() -> None:
    b = MockBacklog()
    b.set_state("dark-mode", ItemState.ACTIVE, "reset-button")
    item = b.set_state("dark-mode", ItemState.MERGED)
    assert item.state is ItemState.MERGED
    assert item.base == "reset-button"


def test_backlog_place_after_a_slug() -> None:
    b = MockBacklog()
    b.add(Idea("Export", "csv"))
    b.place("reset-button", "dark-mode")
    assert b.calls[-1] == ("place", ("reset-button", "dark-mode"))
    assert [i.slug for i in b.items()] == ["dark-mode", "reset-button", "export"]


def test_backlog_place_with_none_puts_item_first() -> None:
    b = MockBacklog()
    b.place("dark-mode", None)
    assert [i.slug for i in b.items()] == ["dark-mode", "reset-button"]


def test_cycle_start_with_base_records_it_and_sets_base() -> None:
    c = MockFeatureCycle()
    item = c.start("dark-mode", "reset-button")
    assert item.state is ItemState.ACTIVE
    assert item.base == "reset-button"
    assert c.calls[-1] == ("start", ("dark-mode", "reset-button"))


def test_cycle_start_without_base_leaves_base_none() -> None:
    assert MockFeatureCycle().start("reset-button").base is None


def test_cycle_merge_queue_returns_accepted_items_and_records_call() -> None:
    c = MockFeatureCycle()
    queue = c.merge_queue()
    assert queue == c.queue
    assert all(i.state is ItemState.ACCEPTED for i in queue)
    assert c.calls[-1] == ("merge_queue", ())


def test_cycle_merge_queue_returns_a_copy() -> None:
    c = MockFeatureCycle()
    c.merge_queue().clear()
    assert len(c.merge_queue()) == 2


def test_sample_item_is_not_a_tweak() -> None:
    assert sample_item().tweak is False


def test_backlog_add_defaults_to_a_non_tweak_and_records_idea_and_top() -> None:
    b = MockBacklog()
    idea = Idea("Export", "csv")
    item = b.add(idea)
    assert item.tweak is False
    assert b.calls[-1] == ("add", (idea, False))


def test_backlog_add_tweak_marks_item_and_records_the_flag() -> None:
    b = MockBacklog()
    idea = Idea("Bolder board", "Make it bold.")
    item = b.add(idea, tweak=True)
    assert item.tweak is True
    assert item.slug == "bolder-board"
    assert b.calls[-1] == ("add", (idea, False, True))
    assert b.items()[-1] == item


def test_backlog_add_tweak_with_top_inserts_first_and_records_both() -> None:
    b = MockBacklog()
    idea = Idea("Bolder board", "Make it bold.")
    item = b.add(idea, top=True, tweak=True)
    assert b.calls[-1] == ("add", (idea, True, True))
    assert b.items()[0] == item


def test_cycle_start_tweak_marks_item_and_records_the_flag() -> None:
    c = MockFeatureCycle()
    item = c.start("bolder-board", tweak=True)
    assert item.tweak is True
    assert item.state is ItemState.ACTIVE
    assert c.calls[-1] == ("start", ("bolder-board", None, True))


def test_cycle_start_without_tweak_leaves_item_a_non_tweak() -> None:
    assert MockFeatureCycle().start("reset-button").tweak is False


def test_resumer_defaults_to_stage_6_on_feature_branch() -> None:
    r = MockFeatureResumer().resume("my-feat")
    assert r == ResumeResult("my-feat", "feature/my-feat/main", 6, ())


def test_resumer_records_calls() -> None:
    m = MockFeatureResumer()
    m.resume("a")
    m.resume("b")
    assert m.calls == [("resume", ("a",)), ("resume", ("b",))]


def test_resumer_returns_configured_result() -> None:
    m = MockFeatureResumer()
    m.result = ResumeResult("a", "br", 3, ("f",))
    assert m.resume("zzz") is m.result


def test_resumer_raises_configured_error_and_records_call() -> None:
    m = MockFeatureResumer()
    m.error = RuntimeError("boom")
    with pytest.raises(RuntimeError, match="boom"):
        m.resume("a")
    assert m.calls == [("resume", ("a",))]


def test_parker_park_records_call_and_returns_a_result() -> None:
    m = MockFeatureParker()
    r = m.park()
    assert isinstance(r, ParkResult)
    assert m.calls == [("park", ())]


def test_parker_unpark_records_without_stash_argument() -> None:
    m = MockFeatureParker()
    m.unpark()
    m.unpark(without_stash=True)
    assert m.calls == [("unpark", (False,)), ("unpark", (True,))]


def test_parker_returns_configured_result() -> None:
    m = MockFeatureParker()
    m.result = ParkResult("a", "br", 3, None)
    assert m.park() is m.result
    assert m.unpark() is m.result


def test_parker_raises_configured_error_and_records_calls() -> None:
    m = MockFeatureParker()
    m.error = RuntimeError("boom")
    with pytest.raises(RuntimeError, match="boom"):
        m.park()
    with pytest.raises(RuntimeError, match="boom"):
        m.unpark(True)
    assert m.calls == [("park", ()), ("unpark", (True,))]
