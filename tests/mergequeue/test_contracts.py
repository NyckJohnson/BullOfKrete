"""Tests for the mergequeue contract types."""

from __future__ import annotations

import dataclasses
import inspect
from datetime import UTC, datetime
from pathlib import Path

import pytest

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.mergequeue.Contracts import (
    Bookkeeping,
    EntryResult,
    FixResult,
    LockInfo,
    MergedFile,
    MergeQueue,
    Outcome,
    PushOutcome,
    PushResult,
    QueueEntry,
    QueueLock,
    QueueLockedError,
    QueueRun,
    QueueSchedule,
    ScheduleInfo,
    TrunkPusher,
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
        (QueueRun, ["results", "push"]),  # signature updated (feature push-after-merge)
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
        ("run", ["slug", "tag"]),
        ("fix", ["slug"]),
        ("render", ["run"]),
    ],
)
def test_merge_queue_protocol_members(name: str, params: list[str]) -> None:
    assert _params(MergeQueue, name) == params


def test_merge_queue_run_slug_defaults_to_none() -> None:
    assert inspect.signature(MergeQueue.run).parameters["slug"].default is None


def test_merge_queue_run_tag_defaults_to_true() -> None:
    assert inspect.signature(MergeQueue.run).parameters["tag"].default is True


def test_queue_locked_error_is_a_bull_error() -> None:
    assert issubclass(QueueLockedError, BullError)


@pytest.mark.parametrize(
    ("cls", "fields"),
    [
        (LockInfo, ["holder", "pid", "host", "since"]),
        (ScheduleInfo, ["hour", "stop_at", "apps", "installed"]),
    ],
)
def test_night_dataclass_fields_and_order(cls: type, fields: list[str]) -> None:
    assert [f.name for f in dataclasses.fields(cls)] == fields
    assert cls.__dataclass_params__.frozen  # type: ignore[attr-defined]


def test_lock_info_holds_its_fields_and_is_immutable() -> None:
    since = datetime(2026, 12, 8, 1, 0, tzinfo=UTC)
    info = LockInfo("night", 42, "host", since)
    assert (info.holder, info.pid, info.host, info.since) == (
        "night",
        42,
        "host",
        since,
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        info.pid = 1  # type: ignore[misc]


def test_schedule_info_holds_its_fields_and_is_immutable() -> None:
    info = ScheduleInfo(1, 6, (Path("/a"),), True)
    assert (info.hour, info.stop_at, info.apps, info.installed) == (
        1,
        6,
        (Path("/a"),),
        True,
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        info.hour = 2  # type: ignore[misc]


@pytest.mark.parametrize(
    ("proto", "name", "params"),
    [
        (QueueLock, "acquire", ["root", "holder"]),
        (QueueLock, "release", ["root", "token"]),
        (QueueLock, "holder", ["root"]),
        (QueueSchedule, "on", ["app"]),
        (QueueSchedule, "off", ["app"]),
        (QueueSchedule, "show", []),
    ],
)
def test_night_protocol_members(proto: type, name: str, params: list[str]) -> None:
    assert _params(proto, name) == params


@pytest.mark.parametrize(
    ("member", "value"),
    [
        (PushOutcome.PUSHED, "pushed"),
        (PushOutcome.UP_TO_DATE, "up-to-date"),
        (PushOutcome.NO_REMOTE, "no-remote"),
        (PushOutcome.FAILED, "failed"),
    ],
)
def test_push_outcome_values(member: PushOutcome, value: str) -> None:
    assert member.value == value
    assert PushOutcome(value) is member


def test_push_outcome_has_exactly_four_members() -> None:
    assert len(list(PushOutcome)) == 4


def test_push_outcome_rejects_unknown_value() -> None:
    with pytest.raises(ValueError):
        PushOutcome("forced")


def test_push_result_fields_order_and_frozen() -> None:
    assert [f.name for f in dataclasses.fields(PushResult)] == [
        "outcome",
        "remote",
        "refs",
        "detail",
    ]
    assert PushResult.__dataclass_params__.frozen  # type: ignore[attr-defined]


def test_push_result_holds_its_fields_and_is_immutable() -> None:
    r = PushResult(PushOutcome.PUSHED, "origin", ("main", "feature/a/accepted"), ())
    assert r.outcome is PushOutcome.PUSHED
    assert (r.remote, r.refs, r.detail) == (
        "origin",
        ("main", "feature/a/accepted"),
        (),
    )
    none = PushResult(PushOutcome.NO_REMOTE, None, (), ())
    assert none.remote is None
    assert r == PushResult(
        PushOutcome.PUSHED, "origin", ("main", "feature/a/accepted"), ()
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.remote = "x"  # type: ignore[misc]


def test_queue_run_push_defaults_to_none() -> None:
    assert QueueRun(()).push is None
    run = QueueRun(())
    assert run == QueueRun((), None)


def test_queue_run_holds_a_push_result() -> None:
    p = PushResult(PushOutcome.UP_TO_DATE, "origin", (), ())
    assert QueueRun((), p).push is p


@pytest.mark.parametrize(
    ("name", "params"),
    [("enabled", []), ("push", ["root"]), ("render", ["result"])],
)
def test_trunk_pusher_protocol_members(name: str, params: list[str]) -> None:
    assert _params(TrunkPusher, name) == params
