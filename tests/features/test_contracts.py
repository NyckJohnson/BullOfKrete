"""Tests for the features contract types."""

from __future__ import annotations

import dataclasses
import inspect
from datetime import UTC, datetime

import pytest

from bull.Modules.features.Contracts import (
    Backlog,
    BacklogItem,
    FeatureCycle,
    FeatureParker,
    FeaturePlan,
    FeatureResumer,
    Idea,
    ItemState,
    ParkResult,
    ResumeResult,
)

NOW = datetime(2026, 11, 7, tzinfo=UTC)


def _item() -> BacklogItem:
    return BacklogItem("a", "A", "desc", ItemState.QUEUED, NOW, "docs/features/a.md")


@pytest.mark.parametrize(
    ("member", "value"),
    [
        (ItemState.QUEUED, "queued"),
        (ItemState.ACTIVE, "active"),
        (ItemState.ACCEPTED, "accepted"),
        (ItemState.ABANDONED, "abandoned"),
        (ItemState.DROPPED, "dropped"),
        (ItemState.MERGED, "merged"),
    ],
)
def test_item_state_values_match_backlog_json(member: ItemState, value: str) -> None:
    assert member.value == value
    assert ItemState(value) is member


def test_item_state_has_exactly_six_members() -> None:
    # feature merge-queue-and-night-run: MERGED is the sixth member
    assert len(list(ItemState)) == 6


def test_item_state_rejects_unknown_value() -> None:
    with pytest.raises(ValueError):
        ItemState("done")


def test_backlog_item_holds_its_fields() -> None:
    item = _item()
    assert (item.slug, item.title, item.description) == ("a", "A", "desc")
    assert item.state is ItemState.QUEUED
    assert item.added == NOW
    assert item.brief == "docs/features/a.md"


def test_backlog_item_is_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        _item().slug = "b"  # type: ignore[misc]


def test_backlog_item_equal_by_value() -> None:
    assert _item() == _item()


def test_idea_holds_title_and_description() -> None:
    idea = Idea("Dark mode", "A darker theme.")
    assert idea.title == "Dark mode"
    assert idea.description == "A darker theme."


def test_idea_is_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        Idea("a", "b").title = "c"  # type: ignore[misc]


def test_feature_plan_holds_its_fields() -> None:
    plan = FeaturePlan({"Counter": (1, 2)}, ("New",), ("Counter",), True)
    assert plan.reopened == {"Counter": (1, 2)}
    assert plan.new_modules == ("New",)
    assert plan.contract_changes == ("Counter",)
    assert plan.skeleton_needed is True


def test_feature_plan_is_frozen() -> None:
    plan = FeaturePlan({}, (), (), False)
    with pytest.raises(dataclasses.FrozenInstanceError):
        plan.skeleton_needed = True  # type: ignore[misc]


def test_backlog_item_base_is_second_to_last_field_and_defaults_to_none() -> None:
    fields = dataclasses.fields(BacklogItem)
    assert fields[-2].name == "base"
    assert fields[-2].default is None
    assert _item().base is None


def test_backlog_item_tweak_is_last_field_and_defaults_to_false() -> None:
    fields = dataclasses.fields(BacklogItem)
    assert fields[-1].name == "tweak"
    assert fields[-1].default is False
    assert _item().tweak is False


def test_backlog_item_holds_a_tweak_flag() -> None:
    assert dataclasses.replace(_item(), tweak=True).tweak is True


def test_backlog_add_takes_idea_top_then_optional_tweak() -> None:
    params = inspect.signature(Backlog.add).parameters
    assert list(params) == ["self", "idea", "top", "tweak"]
    assert params["top"].default is False
    assert params["tweak"].default is False


def test_backlog_item_holds_a_base() -> None:
    item = dataclasses.replace(_item(), base="other")
    assert item.base == "other"


def test_backlog_set_state_takes_slug_state_and_optional_base() -> None:
    params = inspect.signature(Backlog.set_state).parameters
    assert list(params) == ["self", "slug", "state", "base"]
    assert params["base"].default is None


def test_backlog_place_takes_slug_and_after() -> None:
    params = inspect.signature(Backlog.place).parameters
    assert list(params) == ["self", "slug", "after"]


def test_cycle_start_takes_slug_base_then_optional_tweak() -> None:
    params = inspect.signature(FeatureCycle.start).parameters
    assert list(params) == ["self", "slug", "base", "tweak"]
    assert params["slug"].default is None
    assert params["base"].default is None
    assert params["tweak"].default is False


def test_cycle_declares_merge_queue() -> None:
    assert list(inspect.signature(FeatureCycle.merge_queue).parameters) == ["self"]


def test_resume_result_holds_fields() -> None:
    r = ResumeResult(slug="a", branch="feature/a/main", stage=6, conflicts=("x.md",))
    assert (r.slug, r.branch, r.stage, r.conflicts) == (
        "a",
        "feature/a/main",
        6,
        ("x.md",),
    )


def test_resume_result_is_frozen() -> None:
    r = ResumeResult("a", "b", 6, ())
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.stage = 5  # type: ignore[misc]


def test_feature_resumer_declares_resume_of_slug() -> None:
    params = list(inspect.signature(FeatureResumer.resume).parameters)
    assert params == ["self", "slug"]


def test_park_result_holds_fields_in_order() -> None:
    r = ParkResult(slug="a", branch="feature/a/main", stage=5, stash="bull park a")
    assert [f.name for f in dataclasses.fields(ParkResult)] == [
        "slug",
        "branch",
        "stage",
        "stash",
    ]
    assert (r.slug, r.branch, r.stage, r.stash) == (
        "a",
        "feature/a/main",
        5,
        "bull park a",
    )


def test_park_result_stash_may_be_none() -> None:
    assert ParkResult("a", "b", 1, None).stash is None


def test_park_result_is_frozen() -> None:
    r = ParkResult("a", "b", 1, None)
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.slug = "z"  # type: ignore[misc]


def test_feature_parker_declares_park_and_unpark() -> None:
    assert list(inspect.signature(FeatureParker.park).parameters) == ["self"]
    params = inspect.signature(FeatureParker.unpark).parameters
    assert list(params) == ["self", "without_stash"]
    assert params["without_stash"].default is False
