"""Tests for the mergequeue contract types."""

from __future__ import annotations

import dataclasses
import inspect

import pytest

from bull.Modules.mergequeue.Contracts import (
    Bookkeeping,
    EntryResult,
    FixResult,
    MergedFile,
    MergeQueue,
    Outcome,
    QueueEntry,
    QueueRun,
)


@pytest.mark.parametrize(
    ("member", "value"),
    [
        (Outcome.MERGED, "merged"),
        (Outcome.FAILED, "failed"),
        (Outcome.CONFLICT, "conflict"),
        (Outcome.HELD, "held"),
    ],
)
def test_outcome_values(member: Outcome, value: str) -> None:
    assert member.value == value
    assert Outcome(value) is member


def test_outcome_has_exactly_four_members() -> None:
    assert len(list(Outcome)) == 4


def test_outcome_rejects_unknown_value() -> None:
    with pytest.raises(ValueError):
        Outcome("queued")


@pytest.mark.parametrize(
    ("cls", "fields"),
    [
        (QueueEntry, ["position", "slug", "title", "branch", "base"]),
        (
            EntryResult,
            ["slug", "outcome", "queue_branch", "sha", "detail"],
        ),
        (QueueRun, ["results"]),
        (FixResult, ["slug", "branch", "conflicts"]),
        (MergedFile, ["text", "conflicts"]),
    ],
)
def test_dataclass_fields_and_order(cls: type, fields: list[str]) -> None:
    assert [f.name for f in dataclasses.fields(cls)] == fields


@pytest.mark.parametrize(
    "cls", [QueueEntry, EntryResult, QueueRun, FixResult, MergedFile]
)
def test_dataclasses_are_frozen(cls: type) -> None:
    assert cls.__dataclass_params__.frozen  # type: ignore[attr-defined]


def test_queue_entry_holds_its_fields_and_is_immutable() -> None:
    e = QueueEntry(2, "a", "A", "feature/a/main", "b")
    assert (e.position, e.slug, e.title, e.branch, e.base) == (
        2,
        "a",
        "A",
        "feature/a/main",
        "b",
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        e.slug = "x"  # type: ignore[misc]


def test_entry_result_holds_its_fields() -> None:
    r = EntryResult("a", Outcome.MERGED, "queue/d/a", "abc", ())
    assert r.outcome is Outcome.MERGED
    assert (r.queue_branch, r.sha, r.detail) == ("queue/d/a", "abc", ())
    held = EntryResult("b", Outcome.HELD, None, None, ("waits for a",))
    assert held.queue_branch is None and held.sha is None


def test_queue_run_and_results_compare_by_value() -> None:
    r = EntryResult("a", Outcome.FAILED, "q", None, ("test: x",))
    assert QueueRun((r,)) == QueueRun((r,))
    assert QueueRun(()).results == ()


def test_fix_result_and_merged_file_hold_their_fields() -> None:
    f = FixResult("a", "feature/a/main", ("docs/outline.md § X",))
    assert f.conflicts == ("docs/outline.md § X",)
    m = MergedFile("text", ())
    assert (m.text, m.conflicts) == ("text", ())


def _params(proto: type, name: str) -> list[str]:
    sig = inspect.signature(getattr(proto, name))
    return [p for p in sig.parameters if p != "self"]


def test_bookkeeping_protocol_members() -> None:
    assert _params(Bookkeeping, "paths") == []
    assert _params(Bookkeeping, "merge") == [
        "path",
        "base",
        "ours",
        "theirs",
        "memo",
    ]
    assert inspect.signature(Bookkeeping.merge).parameters["memo"].default is None


@pytest.mark.parametrize(
    ("name", "params"),
    [
        ("entries", []),
        ("move", ["slug", "position"]),
        ("remove", ["slug"]),
        ("run", ["slug", "tag"]),  # signature updated (feature night-run)
        ("fix", ["slug"]),
        ("render", ["run"]),
    ],
)
def test_merge_queue_protocol_members(name: str, params: list[str]) -> None:
    assert _params(MergeQueue, name) == params


def test_merge_queue_run_slug_defaults_to_none() -> None:
    assert inspect.signature(MergeQueue.run).parameters["slug"].default is None
