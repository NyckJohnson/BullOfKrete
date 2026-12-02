"""Tests for the mergequeue mocks."""

from __future__ import annotations

import pytest

from bull.Modules.mergequeue.Contracts import (
    EntryResult,
    FixResult,
    MergedFile,
    Outcome,
    QueueEntry,
    QueueRun,
)
from bull.Modules.mergequeue.mocks import (
    MockBookkeeping,
    MockMergeQueue,
    sample_entries,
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
