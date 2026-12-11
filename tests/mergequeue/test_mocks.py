"""Tests for the mergequeue mocks."""

from __future__ import annotations

from pathlib import Path

import pytest

from bull.Modules.mergequeue.Contracts import (
    EntryResult,
    FixResult,
    LockInfo,
    MergedFile,
    Outcome,
    PushOutcome,
    PushResult,
    QueueEntry,
    QueueLockedError,
    QueueRun,
    ScheduleInfo,
)
from bull.Modules.mergequeue.mocks import (
    MockBookkeeping,
    MockMergeQueue,
    MockQueueLock,
    MockQueueSchedule,
    MockTrunkPusher,
    sample_entries,
    sample_lock_info,
    sample_push,
    sample_run,
)


def test_sample_entries_are_three_in_order_with_a_dependent() -> None:
    entries = sample_entries()
    assert [e.position for e in entries] == [1, 2, 3]
    assert [e.slug for e in entries] == ["reset-button", "dark-mode", "export-csv"]
    assert [e.base for e in entries] == [None, None, "dark-mode"]
    assert all(e.branch == f"feature/{e.slug}/main" for e in entries)


def test_sample_run_has_merged_failed_and_held() -> None:
    run = sample_run()
    assert [r.outcome for r in run.results] == [
        Outcome.MERGED,
        Outcome.FAILED,
        Outcome.HELD,
    ]
    assert run.results[0].sha is not None
    assert run.results[2].queue_branch is None


def test_bookkeeping_paths_are_recorded_and_configurable() -> None:
    b = MockBookkeeping()
    assert ".bull/status.json" in b.paths()
    b.bookkeeping_paths = ("x",)
    assert b.paths() == ("x",)
    assert b.calls == [("paths", ()), ("paths", ())]


def test_bookkeeping_merge_takes_ours_and_records_call() -> None:
    b = MockBookkeeping()
    out = b.merge("p", "base", "ours", "theirs", "memo")
    assert out == MergedFile("ours", ())
    assert b.calls == [("merge", ("p", "base", "ours", "theirs", "memo"))]


def test_bookkeeping_merge_falls_back_to_theirs_then_empty() -> None:
    b = MockBookkeeping()
    assert b.merge("p", None, None, "theirs").text == "theirs"
    assert b.merge("p", None, None, None).text == ""


def test_bookkeeping_merge_returns_configured_result_per_path() -> None:
    b = MockBookkeeping()
    b.merged["p"] = MergedFile("custom", ("docs/outline.md § X",))
    assert b.merge("p", None, "o", "t") == MergedFile(
        "custom", ("docs/outline.md § X",)
    )
    assert b.merge("other", None, "o", "t").text == "o"


def test_bookkeeping_merge_raises_configured_error_but_records() -> None:
    b = MockBookkeeping()
    b.error = RuntimeError("boom")
    with pytest.raises(RuntimeError, match="boom"):
        b.merge("p", None, "o", "t")
    assert b.calls[0][0] == "merge"


def test_queue_entries_returns_a_copy() -> None:
    q = MockMergeQueue()
    q.entries().clear()
    assert len(q.entries()) == 3
    assert all(isinstance(e, QueueEntry) for e in q.entries())


def test_queue_records_move_remove_run_fix_render() -> None:
    q = MockMergeQueue()
    q.move("a", 2)
    q.remove("a")
    q.run()
    q.run("b")
    q.fix("c")
    run = QueueRun(())
    q.render(run)
    assert q.calls == [
        ("move", ("a", 2)),
        ("remove", ("a",)),
        ("run", (None,)),
        ("run", ("b",)),
        ("fix", ("c",)),
        ("render", (run,)),
    ]


def test_queue_returns_configured_values() -> None:
    q = MockMergeQueue()
    q.removed_held = ["z"]
    q.queue_run = QueueRun((EntryResult("z", Outcome.CONFLICT, "q", None, ("p",)),))
    q.fix_result = FixResult("z", "feature/z/main", ("c",))
    q.rendered = "text"
    assert q.remove("z") == ["z"]
    assert q.run() is q.queue_run
    assert q.fix("z") is q.fix_result
    assert q.render(q.queue_run) == "text"


def test_queue_remove_returns_a_copy_of_held_list() -> None:
    q = MockMergeQueue()
    q.remove("a").clear()
    assert q.remove("a") == ["export-csv"]


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("entries", ()),
        ("move", ("a", 1)),
        ("remove", ("a",)),
        ("run", ("a",)),
        ("fix", ("a",)),
        ("render", (QueueRun(()),)),
    ],
)
def test_queue_raises_configured_error_per_method(name: str, args: tuple) -> None:  # type: ignore[type-arg]
    q = MockMergeQueue()
    q.errors[name] = ValueError(name)
    with pytest.raises(ValueError, match=name):
        getattr(q, name)(*args)
    assert q.calls[0][0] == name
    # other methods still work
    other = "entries" if name != "entries" else "run"
    getattr(q, other)(*(() if other == "entries" else (None,)))


def test_queue_run_records_tag_only_when_false() -> None:
    q = MockMergeQueue()
    q.run("a", tag=False)
    q.run(tag=False)
    assert q.calls == [("run", ("a", False)), ("run", (None, False))]


def test_lock_acquire_hands_out_a_token_and_records_calls() -> None:
    lock = MockQueueLock()
    token = lock.acquire(Path("/r"), "night")
    assert token and isinstance(token, str)
    lock.release(Path("/r"), token)
    assert lock.calls == [
        ("acquire", (Path("/r"), "night")),
        ("release", (Path("/r"), token)),
    ]


def test_lock_refuses_acquire_while_held() -> None:
    lock = MockQueueLock()
    lock.held = sample_lock_info()
    with pytest.raises(QueueLockedError):
        lock.acquire(Path("/r"), "queue run")
    assert lock.calls[0][0] == "acquire"


def test_lock_holder_reports_free_and_held() -> None:
    lock = MockQueueLock()
    assert lock.holder(Path("/r")) is None
    info = LockInfo("night", 1, "h", sample_lock_info().since)
    lock.held = info
    assert lock.holder(Path("/r")) is info
    assert lock.calls[-1] == ("holder", (Path("/r"),))


def test_sample_lock_info_is_a_night_run() -> None:
    assert sample_lock_info().holder == "night"


def test_lock_raises_configured_error_per_method() -> None:
    lock = MockQueueLock()
    lock.errors["release"] = ValueError("x")
    with pytest.raises(ValueError, match="x"):
        lock.release(Path("/r"), "t")
    assert lock.calls[0][0] == "release"


def test_schedule_records_on_off_show_and_returns_info() -> None:
    s = MockQueueSchedule()
    assert isinstance(s.info, ScheduleInfo)
    assert s.on(Path("/a")) is s.info
    assert s.off(Path("/a")) is s.info
    assert s.show() is s.info
    assert s.calls == [
        ("on", (Path("/a"),)),
        ("off", (Path("/a"),)),
        ("show", ()),
    ]


def test_schedule_reflects_opted_in_apps() -> None:
    s = MockQueueSchedule()
    assert len(s.show().apps) == 2
    assert s.show().installed is True
    s.info = ScheduleInfo(2, 7, (), False)
    assert s.show().apps == ()


@pytest.mark.parametrize("name", ["on", "off", "show"])
def test_schedule_raises_configured_error_per_method(name: str) -> None:
    s = MockQueueSchedule()
    s.errors[name] = ValueError(name)
    args = () if name == "show" else (Path("/a"),)
    with pytest.raises(ValueError, match=name):
        getattr(s, name)(*args)
    assert s.calls[0][0] == name


def test_sample_push_pushed_the_trunk_and_a_tag() -> None:
    p = sample_push()
    assert isinstance(p, PushResult)
    assert p.outcome is PushOutcome.PUSHED
    assert p.remote == "origin"
    assert len(p.refs) == 2


def test_pusher_is_enabled_by_default_and_records_enabled() -> None:
    m = MockTrunkPusher()
    assert m.enabled() is True
    m.is_enabled = False
    assert m.enabled() is False
    assert m.calls == [("enabled", ()), ("enabled", ())]


def test_pusher_push_records_root_and_returns_configured_result() -> None:
    m = MockTrunkPusher()
    assert m.push(Path("/r")) is m.result
    failed = PushResult(PushOutcome.FAILED, "origin", (), ("main (rejected: x)",))
    m.result = failed
    assert m.push(Path("/s")) is failed
    assert m.calls == [("push", (Path("/r"),)), ("push", (Path("/s"),))]


def test_pusher_render_records_result_and_returns_text() -> None:
    m = MockTrunkPusher()
    r = PushResult(PushOutcome.NO_REMOTE, None, (), ())
    assert m.render(r) == m.rendered
    m.rendered = "not pushed: no remote"
    assert m.render(r) == "not pushed: no remote"
    assert m.calls == [("render", (r,)), ("render", (r,))]


@pytest.mark.parametrize("name", ["enabled", "push", "render"])
def test_pusher_raises_configured_error_per_method(name: str) -> None:
    m = MockTrunkPusher()
    m.errors[name] = ValueError(name)
    args: tuple[object, ...] = {
        "enabled": (),
        "push": (Path("/r"),),
        "render": (m.result,),
    }[name]
    with pytest.raises(ValueError, match=name):
        getattr(m, name)(*args)
    assert m.calls[0][0] == name
