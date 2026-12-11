"""Tests for `bull.Modules.mergequeue.queue` (`LiveMergeQueue`), feature merge-queue-and-night-run.

Shapes chosen here (for the code-writer):
  - "queued" is what `FeatureCycle.merge_queue()` returns; an entry's base is the item's `base`.
  - A base counts as merged when the backlog item is `merged` (the tag also exists in these tests).
  - Bookkeeping files are written with `Files` at `app.root / <path>`; the merge base's version
    is `git.show_file(git.merge_base(...), path)`, ours is read from the queue branch, theirs from
    the feature branch.
  - A queue branch is created with `git.create_branch(root, name, <trunk or its sha>)`.
  - Refusals are `BullError`s whose message plus fix hold the quoted words.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from bull.Modules.features.Contracts import BacklogItem, ItemState
from bull.Modules.features.mocks import MockBacklog, MockFeatureCycle, sample_item
from bull.Modules.foundation.Contracts import BullError
from bull.Modules.foundation.mocks import MockClock, MockFiles, sample_layout
from bull.Modules.gates.Contracts import (
    Gate,
    GateMode,
    GateRequest,
    GateRun,
    StepResult,
    Verdict,
)
from bull.Modules.gates.mocks import MockGates
from bull.Modules.gitrepo.Contracts import GitError
from bull.Modules.gitrepo.mocks import SAMPLE_SHA, MockGit
from bull.Modules.mergequeue.Contracts import (
    EntryResult,
    FixResult,
    MergedFile,
    Outcome,
    PushOutcome,
    PushResult,
    QueueLockedError,
    QueueRun,
)
from bull.Modules.mergequeue.mocks import (
    MockBookkeeping,
    MockMergeQueue,
    MockQueueLock,
    MockTrunkPusher,
    sample_lock_info,
    sample_push,
    sample_run,
)
from bull.Modules.mergequeue.queue import LiveMergeQueue
from bull.Modules.status.Contracts import ActiveFeature, Track
from bull.Modules.status.mocks import MockRefs, MockStatusStore, sample_status

STATUS = ".bull/status.json"
BACKLOG = ".bull/backlog.json"
MEMO = "docs/outline.md"
TODAY = "2026-11-07"
BASE_SHA = "b" * 40


class SpyGit(MockGit):
    """MockGit with a conflict list per merged ref and a log of the branch at each call."""

    def __init__(self) -> None:
        super().__init__()
        self.conflicts_for: dict[str, list[str]] = {}
        self.errors_for: dict[str, GitError] = {}

    def merge(self, root, ref):  # type: ignore[no-untyped-def]  # mirrors the mock's signature
        conflicts = self.conflicts_for.get(ref)
        if conflicts is not None:
            self.calls.append(("merge", (root, ref)))
            return sorted(conflicts)
        return super().merge(root, ref)


class ScriptedGates(MockGates):
    """Gate runs answer from `verdicts` in order (default: pass); records the branch."""

    def __init__(self, git: MockGit) -> None:
        super().__init__()
        self.git = git
        self.steps_for: list[tuple[StepResult, ...] | None] = []
        self.branches: list[str | None] = []

    def run(self, app, request):  # type: ignore[no-untyped-def]  # mirrors the mock's signature
        self.branches.append(self.git.branch)
        n = len(self.branches) - 1
        steps = self.steps_for[n] if n < len(self.steps_for) else None
        if steps is None:
            return super().run(app, request)
        self.calls.append(("run", (app, request)))
        return GateRun(request, Verdict.FAIL, steps, 0, {}, (), False, "failed")


def failing(*labels: str, gate: Gate = Gate.TESTS) -> tuple[StepResult, ...]:
    return (StepResult(gate, "main", None, Verdict.FAIL, tuple(labels), 1.0, ""),)


def queued(slug: str, base: str | None = None) -> BacklogItem:
    item = sample_item(slug, slug.replace("-", " ").title())
    return replace(item, state=ItemState.ACCEPTED, base=base)


def backlog_text(*slugs: str) -> str:
    items = [{"slug": s, "state": "accepted", "title": s} for s in slugs]
    return json.dumps({"format": 1, "items": items}, indent=2, sort_keys=True) + "\n"


class Rig:
    def __init__(self, *items: BacklogItem) -> None:
        self.app = sample_layout()
        self.git = SpyGit()
        self.files = MockFiles()
        self.clock = MockClock()
        self.refs = MockRefs()
        status = sample_status()
        status = replace(
            status,
            app=replace(
                status.app, checkpoints=(*status.app.checkpoints, "app-accepted")
            ),
        )
        self.store = MockStatusStore(status)
        self.backlog = MockBacklog()
        self.cycle = MockFeatureCycle()
        self.gates = ScriptedGates(self.git)
        self.book = MockBookkeeping()
        self.lock = MockQueueLock()
        self.pusher = MockTrunkPusher()
        self.set_queue(*items)
        self.queue = LiveMergeQueue(
            self.app,
            self.git,
            self.files,
            self.clock,
            self.refs,
            self.store,
            self.backlog,
            self.cycle,
            self.gates,
            self.book,
            self.lock,
            self.pusher,
        )

    def set_queue(self, *items: BacklogItem) -> None:
        self.cycle.queue = list(items)
        self.backlog.backlog = list(items)
        for item in items:
            self.git.branches.add(f"feature/{item.slug}/main")
        self.book.merged[BACKLOG] = MergedFile(
            backlog_text(*(i.slug for i in items)), ()
        )

    def written(self, path: str) -> str | None:
        return self.files.texts.get(self.app.root / path)

    def calls(self, name: str) -> list[tuple[object, ...]]:
        return [args for n, args in self.git.calls if n == name]

    def merged_backlog_states(self) -> dict[str, str]:
        text = self.written(BACKLOG)
        assert text is not None
        return {i["slug"]: i["state"] for i in json.loads(text)["items"]}

    def writes_before_refusal(self) -> bool:
        git_writes = {"commit_all", "create_branch", "switch", "merge", "tag"}
        git_wrote = any(n in git_writes for n, _ in self.git.calls)
        backlog_wrote = any(
            n in {"place", "set_state", "move", "drop"} for n, _ in self.backlog.calls
        )
        return git_wrote or backlog_wrote or bool(self.gates.calls)


def refusal(e: pytest.ExceptionInfo[BullError]) -> str:
    return f"{e.value.message} {e.value.fix}"


# --- entries -------------------------------------------------------------------------------


def test_entries_are_numbered_from_one_with_branch_and_base() -> None:
    rig = Rig(queued("a"), queued("b", "a"))
    entries = rig.queue.entries()
    assert [(e.position, e.slug, e.title, e.branch, e.base) for e in entries] == [
        (1, "a", "A", "feature/a/main", None),
        (2, "b", "B", "feature/b/main", "a"),
    ]


def test_entries_of_an_empty_queue_is_empty() -> None:
    assert Rig().queue.entries() == []


# --- move ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("slug", "position", "after"),
    [("c", 1, None), ("a", 3, "c"), ("b", 2, "a"), ("a", 1, None), ("b", 3, "c")],
)
def test_move_places_the_item_after_the_one_before_its_new_position(
    slug: str, position: int, after: str | None
) -> None:
    rig = Rig(queued("a"), queued("b"), queued("c"))
    rig.queue.move(slug, position)
    assert ("place", (slug, after)) in rig.backlog.calls


def test_move_commits_with_the_position_in_the_message() -> None:
    rig = Rig(queued("a"), queued("b"), queued("c"))
    rig.queue.move("c", 1)
    assert rig.calls("commit_all")[-1][1] == "docs: merge queue: c to position 1"


def test_move_refuses_off_the_trunk() -> None:
    rig = Rig(queued("a"), queued("b"))
    rig.git.branch = "feature/x/main"
    with pytest.raises(BullError) as e:
        rig.queue.move("a", 2)
    assert "switch to main" in refusal(e)
    assert not rig.writes_before_refusal()


def test_move_refuses_a_dirty_tree() -> None:
    rig = Rig(queued("a"), queued("b"))
    rig.git.clean = False
    with pytest.raises(BullError) as e:
        rig.queue.move("a", 2)
    assert "commit first" in refusal(e)
    assert not rig.writes_before_refusal()


def test_move_refuses_a_slug_not_in_the_queue() -> None:
    rig = Rig(queued("a"))
    with pytest.raises(BullError) as e:
        rig.queue.move("ghost", 1)
    assert "ghost is not in the merge queue" in e.value.message
    assert "bull queue" in e.value.fix
    assert not rig.writes_before_refusal()


@pytest.mark.parametrize("position", [0, 3, -1])
def test_move_refuses_a_position_out_of_range(position: int) -> None:
    rig = Rig(queued("a"), queued("b"))
    with pytest.raises(BullError):
        rig.queue.move("a", position)
    assert not rig.writes_before_refusal()


# --- remove --------------------------------------------------------------------------------


def test_remove_abandons_the_item_and_commits() -> None:
    rig = Rig(queued("a"), queued("b"))
    rig.queue.remove("b")
    assert ("set_state", ("b", ItemState.ABANDONED, None)) in rig.backlog.calls
    assert rig.calls("commit_all")[-1][1] == "docs: merge queue: remove b"


def test_remove_leaves_the_branch_and_trunk_alone() -> None:
    rig = Rig(queued("a"))
    rig.queue.remove("a")
    assert not rig.calls("merge")
    assert not rig.calls("fast_forward")
    assert not rig.calls("tag")
    assert "feature/a/main" in rig.git.branches


def test_remove_returns_the_dependents_directly_and_through_others() -> None:
    rig = Rig(queued("a"), queued("b", "a"), queued("c", "b"), queued("d"))
    assert rig.queue.remove("a") == ["b", "c"]


def test_remove_returns_nothing_when_no_feature_depends_on_it() -> None:
    rig = Rig(queued("a"), queued("b", "a"))
    assert rig.queue.remove("b") == []


def test_remove_refuses_off_the_trunk() -> None:
    rig = Rig(queued("a"))
    rig.git.branch = "feature/x/main"
    with pytest.raises(BullError) as e:
        rig.queue.remove("a")
    assert "switch to main" in refusal(e)
    assert not rig.writes_before_refusal()


def test_remove_refuses_a_dirty_tree() -> None:
    rig = Rig(queued("a"))
    rig.git.clean = False
    with pytest.raises(BullError) as e:
        rig.queue.remove("a")
    assert "commit first" in refusal(e)
    assert not rig.writes_before_refusal()


def test_remove_refuses_a_slug_not_in_the_queue() -> None:
    rig = Rig(queued("a"))
    with pytest.raises(BullError) as e:
        rig.queue.remove("ghost")
    assert "ghost is not in the merge queue" in e.value.message
    assert "bull queue" in e.value.fix
    assert not rig.writes_before_refusal()


# --- run: refusals -------------------------------------------------------------------------


def test_run_refuses_a_dirty_tree() -> None:
    rig = Rig(queued("a"))
    rig.git.clean = False
    with pytest.raises(BullError):
        rig.queue.run()
    assert not rig.writes_before_refusal()


def test_run_refuses_before_the_app_is_accepted() -> None:
    rig = Rig(queued("a"))
    track = Track(5, ("outline-approved", "setup"))
    rig.store.status = replace(rig.store.status, app=track)
    with pytest.raises(BullError):
        rig.queue.run()
    assert not rig.writes_before_refusal()


def test_run_refuses_during_an_adoption() -> None:
    rig = Rig(queued("a"))
    rig.store.status = replace(rig.store.status, adoption=Track(3, ()))
    with pytest.raises(BullError):
        rig.queue.run()
    assert not rig.writes_before_refusal()


def test_run_refuses_a_slug_not_in_the_queue() -> None:
    rig = Rig(queued("a"))
    with pytest.raises(BullError) as e:
        rig.queue.run("ghost")
    assert "ghost" in e.value.message
    assert not rig.writes_before_refusal()


def test_run_of_an_empty_queue_is_an_empty_run() -> None:
    rig = Rig()
    assert rig.queue.run() == QueueRun(())
    assert not rig.writes_before_refusal()


def test_run_is_allowed_with_an_active_feature_and_returns_to_its_branch() -> None:
    rig = Rig(queued("a"))
    rig.git.branch = "feature/x/main"
    rig.git.branches.add("feature/x/main")
    feature = ActiveFeature("x", Track(3, ()), ())
    rig.store.status = replace(rig.store.status, feature=feature)
    run = rig.queue.run()
    assert [r.outcome for r in run.results] == [Outcome.MERGED]
    assert rig.git.branch == "feature/x/main"


def test_run_returns_to_the_starting_branch_after_a_failure() -> None:
    rig = Rig(queued("a"))
    rig.gates.steps_for = [failing("t")]
    rig.queue.run()
    assert rig.git.branch == "main"


# --- run: order ----------------------------------------------------------------------------


def slugs(run: QueueRun) -> list[str]:
    return [r.slug for r in run.results]


@pytest.mark.parametrize(
    ("items", "expected"),
    [
        ((queued("a"), queued("b"), queued("c")), ["a", "b", "c"]),
        ((queued("a"), queued("b"), queued("c", "a")), ["a", "c", "b"]),
        (
            (queued("a"), queued("b"), queued("c", "a"), queued("d", "a")),
            ["a", "c", "d", "b"],
        ),
        (
            (queued("a"), queued("b"), queued("c", "a"), queued("d", "c")),
            ["a", "c", "d", "b"],
        ),
        ((queued("c", "a"), queued("b"), queued("a")), ["a", "c", "b"]),
    ],
)
def test_run_order_is_the_queue_order_with_a_base_right_before_its_dependents(
    items: tuple[BacklogItem, ...], expected: list[str]
) -> None:
    rig = Rig(*items)
    assert slugs(rig.queue.run()) == expected


def test_run_with_a_slug_runs_that_entry_and_its_queued_bases_first() -> None:
    rig = Rig(queued("a"), queued("b"), queued("c", "b"), queued("d", "c"))
    assert slugs(rig.queue.run("c")) == ["b", "c"]


def test_run_with_a_slug_runs_only_that_entry_when_it_has_no_base() -> None:
    rig = Rig(queued("a"), queued("b"))
    assert slugs(rig.queue.run("b")) == ["b"]


# --- run: a merged entry -------------------------------------------------------------------


def test_run_merges_tests_and_fast_forwards_the_trunk() -> None:
    rig = Rig(queued("a"))
    run = rig.queue.run()
    [result] = run.results
    branch = f"queue/{TODAY}/a"
    assert result.outcome is Outcome.MERGED
    assert result.queue_branch == branch
    assert result.sha == rig.git.heads["main"]
    assert result.sha != SAMPLE_SHA
    assert (rig.app.root, "main", branch) in rig.calls("fast_forward")
    assert rig.git.heads["feature/a/accepted"] == result.sha
    assert "feature/a/accepted" in rig.git.tag_names
    assert rig.git.branch == "main"


def test_run_creates_the_queue_branch_from_the_trunk_head() -> None:
    rig = Rig(queued("a"))
    rig.queue.run()
    [(_root, name, start, _switch)] = rig.calls("create_branch")
    assert (name, start in ("main", SAMPLE_SHA)) == (f"queue/{TODAY}/a", True)


def test_run_merges_the_feature_branch_into_the_queue_branch() -> None:
    rig = Rig(queued("a"))
    rig.queue.run()
    assert (rig.app.root, "feature/a/main") in rig.calls("merge")


def test_run_commits_the_merge_with_its_message() -> None:
    rig = Rig(queued("a"))
    rig.queue.run()
    assert (rig.app.root, "Merge feature/a/main (merge queue)") in rig.calls(
        "commit_all"
    )


def test_run_runs_all_gates_on_the_queue_branch() -> None:
    rig = Rig(queued("a"))
    rig.queue.run()
    assert rig.gates.calls == [("run", (rig.app, GateRequest(GateMode.ALL)))]
    assert rig.gates.branches == [f"queue/{TODAY}/a"]


def test_run_takes_the_date_from_the_clock() -> None:
    rig = Rig(queued("a"))
    rig.clock.time = datetime(2027, 1, 9, 8, 0, tzinfo=UTC)
    [result] = rig.queue.run().results
    assert result.queue_branch == "queue/2027-01-09/a"


def test_run_numbers_a_queue_branch_whose_name_is_taken() -> None:
    rig = Rig(queued("a"))
    rig.git.branches.add(f"queue/{TODAY}/a")
    [result] = rig.queue.run().results
    assert result.queue_branch == f"queue/{TODAY}/a-2"
    rig = Rig(queued("a"))
    rig.git.branches |= {f"queue/{TODAY}/a", f"queue/{TODAY}/a-2"}
    [result] = rig.queue.run().results
    assert result.queue_branch == f"queue/{TODAY}/a-3"


def test_run_next_entry_starts_from_the_new_trunk() -> None:
    rig = Rig(queued("a"), queued("b"))
    first, second = rig.queue.run().results
    assert first.outcome is Outcome.MERGED
    assert second.outcome is Outcome.MERGED
    first_start = rig.calls("create_branch")[0][2]
    second_start = rig.calls("create_branch")[1][2]
    assert first_start in ("main", SAMPLE_SHA)
    assert second_start in ("main", first.sha)
    assert second.sha != first.sha


def test_run_never_deletes_queue_branches() -> None:
    rig = Rig(queued("a"), queued("b"))
    rig.gates.steps_for = [None, failing("t")]
    rig.queue.run()
    assert {f"queue/{TODAY}/a", f"queue/{TODAY}/b"} <= rig.git.branches


# --- run: bookkeeping ----------------------------------------------------------------------


def seed_versions(rig: Rig, slug: str) -> None:
    branch = f"queue/{TODAY}/{slug}"
    rig.git.base_sha = BASE_SHA
    for path in (STATUS, BACKLOG, MEMO):
        rig.git.files_at[(BASE_SHA, path)] = f"BASE {path}"
        for ours in (branch, "HEAD", "main"):
            rig.git.files_at[(ours, path)] = f"OURS {path}"
        rig.git.files_at[(f"feature/{slug}/main", path)] = f"THEIRS {path}"


def test_run_merges_each_bookkeeping_path_from_base_ours_and_theirs() -> None:
    rig = Rig(queued("a"))
    seed_versions(rig, "a")
    rig.queue.run()
    merges = [args for name, args in rig.book.calls if name == "merge"]
    by_path = {m[0]: m for m in merges}
    assert set(by_path) == {STATUS, BACKLOG, MEMO}
    for path, (_p, base, ours, theirs, _memo) in by_path.items():
        assert (base, ours, theirs) == (
            f"BASE {path}",
            f"OURS {path}",
            f"THEIRS {path}",
        )


def test_run_merges_the_memo_first_and_gives_status_the_merged_memo() -> None:
    rig = Rig(queued("a"))
    rig.book.merged[MEMO] = MergedFile("MERGED MEMO\n", ())
    rig.queue.run()
    merges = [args for name, args in rig.book.calls if name == "merge"]
    assert merges[0][0] == MEMO
    status = next(m for m in merges if m[0] == STATUS)
    assert status[4] == "MERGED MEMO\n"


def test_run_writes_the_merged_bookkeeping_files() -> None:
    rig = Rig(queued("a"))
    rig.book.merged[MEMO] = MergedFile("MERGED MEMO\n", ())
    rig.book.merged[STATUS] = MergedFile("MERGED STATUS\n", ())
    rig.queue.run()
    assert rig.written(MEMO) == "MERGED MEMO\n"
    assert rig.written(STATUS) == "MERGED STATUS\n"


def test_run_marks_the_item_merged_in_the_merged_backlog() -> None:
    rig = Rig(queued("a"), queued("b"))
    rig.book.merged[BACKLOG] = MergedFile(backlog_text("a", "b"), ())
    rig.queue.run("a")
    assert rig.merged_backlog_states() == {"a": "merged", "b": "accepted"}


def test_run_writes_the_bookkeeping_before_the_merge_commit() -> None:
    rig = Rig(queued("a"))
    seen: list[str | None] = []
    original = rig.git.commit_all

    def spy(root, message):  # type: ignore[no-untyped-def]  # test spy
        seen.append(rig.written(MEMO))
        return original(root, message)

    rig.git.commit_all = spy  # type: ignore[method-assign]  # spy on the mock
    rig.book.merged[MEMO] = MergedFile("MERGED MEMO\n", ())
    rig.queue.run()
    assert seen[-1] == "MERGED MEMO\n"


def test_run_writes_the_bookkeeping_even_when_git_conflicted_on_it() -> None:
    rig = Rig(queued("a"))
    rig.git.conflicts_for["feature/a/main"] = [STATUS, BACKLOG]
    rig.book.merged[STATUS] = MergedFile("MERGED STATUS\n", ())
    [result] = rig.queue.run().results
    assert result.outcome is Outcome.MERGED
    assert rig.written(STATUS) == "MERGED STATUS\n"


# --- run: conflicts ------------------------------------------------------------------------


def test_run_reports_a_code_conflict_and_aborts_the_merge() -> None:
    rig = Rig(queued("a"))
    rig.git.conflicts_for["feature/a/main"] = ["src/x.py", "src/y.py"]
    [result] = rig.queue.run().results
    assert result.outcome is Outcome.CONFLICT
    assert result.queue_branch == f"queue/{TODAY}/a"
    assert result.sha is None
    assert set(result.detail) >= {"src/x.py", "src/y.py"}
    assert rig.calls("abort_merge")
    assert not rig.gates.calls
    assert not rig.calls("fast_forward")
    assert not rig.calls("tag")
    assert rig.git.heads["main"] == SAMPLE_SHA


def test_run_reports_a_bookkeeping_conflict_with_its_section() -> None:
    rig = Rig(queued("a"))
    conflict = f"{MEMO} § Behavior"
    rig.book.merged[MEMO] = MergedFile("<<<<", (conflict,))
    [result] = rig.queue.run().results
    assert result.outcome is Outcome.CONFLICT
    assert conflict in result.detail
    assert rig.calls("abort_merge")
    assert not rig.gates.calls
    assert not rig.calls("fast_forward")


def test_run_conflict_does_not_commit_the_merge() -> None:
    rig = Rig(queued("a"))
    rig.git.conflicts_for["feature/a/main"] = ["src/x.py"]
    rig.queue.run()
    assert not rig.calls("commit_all")


# --- run: failures -------------------------------------------------------------------------


def test_run_fails_an_entry_whose_branch_is_missing() -> None:
    rig = Rig(queued("a"))
    rig.git.branches.discard("feature/a/main")
    [result] = rig.queue.run().results
    assert result.outcome is Outcome.FAILED
    assert result.sha is None
    assert result.detail == ("branch feature/a/main is missing",)
    assert not rig.gates.calls
    assert not rig.calls("fast_forward")


def test_run_fails_when_the_gates_fail_and_keeps_the_branch_and_trunk() -> None:
    rig = Rig(queued("a"))
    rig.gates.steps_for = [failing("tests/x.py::test_one", "tests/x.py::test_two")]
    [result] = rig.queue.run().results
    assert result.outcome is Outcome.FAILED
    assert result.queue_branch == f"queue/{TODAY}/a"
    assert result.sha is None
    assert result.detail == (
        "tests: tests/x.py::test_one",
        "tests: tests/x.py::test_two",
    )
    assert not rig.calls("fast_forward")
    assert not rig.calls("tag")
    assert rig.git.heads["main"] == SAMPLE_SHA
    assert f"queue/{TODAY}/a" in rig.git.branches


def test_run_failure_detail_names_the_gate_of_each_failing_step() -> None:
    rig = Rig(queued("a"))
    steps = (
        *failing("l1", gate=Gate.LINT),
        StepResult(Gate.BUILD, "main", None, Verdict.PASS, ("ok",), 1.0, ""),
        *failing("c1", gate=Gate.COVERAGE),
    )
    rig.gates.steps_for = [steps]
    [result] = rig.queue.run().results
    assert result.detail == ("lint: l1", "coverage: c1")


def test_run_failure_detail_is_capped_at_ten_lines_then_counts_the_rest() -> None:
    rig = Rig(queued("a"))
    rig.gates.steps_for = [failing(*(f"t{n}" for n in range(12)))]
    [result] = rig.queue.run().results
    assert result.detail == (*(f"tests: t{n}" for n in range(10)), "… and 2 more")


def test_run_failure_detail_with_exactly_ten_has_no_more_line() -> None:
    rig = Rig(queued("a"))
    rig.gates.steps_for = [failing(*(f"t{n}" for n in range(10)))]
    [result] = rig.queue.run().results
    assert result.detail == tuple(f"tests: t{n}" for n in range(10))


def test_run_after_a_failure_the_next_entry_still_starts_from_the_trunk() -> None:
    rig = Rig(queued("a"), queued("b"))
    rig.gates.steps_for = [failing("t")]
    first, second = rig.queue.run().results
    assert first.outcome is Outcome.FAILED
    assert second.outcome is Outcome.MERGED
    assert rig.calls("create_branch")[1][2] in ("main", SAMPLE_SHA)


# --- run: held -----------------------------------------------------------------------------


def test_run_holds_dependents_of_a_failed_entry() -> None:
    rig = Rig(queued("a"), queued("b", "a"), queued("c", "b"), queued("d"))
    rig.gates.steps_for = [failing("t")]
    run = rig.queue.run()
    outcomes = {r.slug: r for r in run.results}
    assert outcomes["a"].outcome is Outcome.FAILED
    assert outcomes["b"].outcome is Outcome.HELD
    assert outcomes["b"].detail == ("waits for a",)
    assert outcomes["c"].outcome is Outcome.HELD
    assert outcomes["c"].detail == ("waits for b",)
    assert outcomes["d"].outcome is Outcome.MERGED
    assert outcomes["b"].queue_branch is None
    assert outcomes["b"].sha is None
    assert "feature/b/accepted" not in rig.git.tag_names


def test_run_holds_dependents_of_a_conflicted_entry() -> None:
    rig = Rig(queued("a"), queued("b", "a"))
    rig.git.conflicts_for["feature/a/main"] = ["src/x.py"]
    run = rig.queue.run()
    assert [(r.slug, r.outcome) for r in run.results] == [
        ("a", Outcome.CONFLICT),
        ("b", Outcome.HELD),
    ]
    assert run.results[1].detail == ("waits for a",)


def test_run_holds_dependents_of_an_entry_with_a_missing_branch() -> None:
    rig = Rig(queued("a"), queued("b", "a"))
    rig.git.branches.discard("feature/a/main")
    run = rig.queue.run()
    assert run.results[1].outcome is Outcome.HELD
    assert run.results[1].detail == ("waits for a",)


def test_run_holds_an_entry_whose_base_left_the_queue() -> None:
    rig = Rig(queued("b", "a"))
    rig.backlog.backlog.append(replace(queued("a"), state=ItemState.ABANDONED))
    [result] = rig.queue.run().results
    assert result.outcome is Outcome.HELD
    assert result.detail == ("its base a left the queue",)
    assert not rig.calls("create_branch")


def test_run_holds_an_entry_whose_base_is_not_in_the_backlog_at_all() -> None:
    rig = Rig(queued("b", "a"))
    [result] = rig.queue.run().results
    assert result.outcome is Outcome.HELD
    assert result.detail == ("its base a left the queue",)


def test_run_does_not_hold_an_entry_whose_base_was_merged_already() -> None:
    rig = Rig(queued("b", "a"))
    rig.backlog.backlog.append(replace(queued("a"), state=ItemState.MERGED))
    rig.git.tag_names.append("feature/a/accepted")
    [result] = rig.queue.run().results
    assert result.outcome is Outcome.MERGED


def test_run_with_a_slug_holds_it_when_its_base_fails() -> None:
    rig = Rig(queued("a"), queued("b", "a"), queued("c"))
    rig.gates.steps_for = [failing("t")]
    run = rig.queue.run("b")
    assert [(r.slug, r.outcome) for r in run.results] == [
        ("a", Outcome.FAILED),
        ("b", Outcome.HELD),
    ]


# --- render --------------------------------------------------------------------------------


def lines(text: str) -> list[str]:
    return text.rstrip("\n").split("\n")


def test_render_formats_each_outcome_and_counts() -> None:
    rig = Rig()
    expected = lines(MockMergeQueue().rendered)
    assert lines(rig.queue.render(sample_run())) == expected


def test_render_a_merged_line_has_the_short_sha_and_tag() -> None:
    rig = Rig()
    run = QueueRun(
        (
            EntryResult(
                "a", Outcome.MERGED, f"queue/{TODAY}/a", "1234567" + "0" * 33, ()
            ),
        )
    )
    assert lines(rig.queue.render(run)) == [
        "merged a (1234567, tag feature/a/accepted)",
        "1 merged, 0 left in the queue",
    ]


def test_render_a_conflict_line_names_the_paths_and_the_fix() -> None:
    rig = Rig()
    result = EntryResult("a", Outcome.CONFLICT, f"queue/{TODAY}/a", None, ("x.py",))
    assert lines(rig.queue.render(QueueRun((result,)))) == [
        "conflict a: x.py; fix with `bull queue fix a`",
        "0 merged, 1 left in the queue",
    ]


def test_render_a_failed_line_names_the_branch_detail_and_the_fix() -> None:
    rig = Rig()
    result = EntryResult(
        "a", Outcome.FAILED, f"queue/{TODAY}/a", None, ("tests: t::one",)
    )
    assert lines(rig.queue.render(QueueRun((result,)))) == [
        f"failed a on queue/{TODAY}/a: tests: t::one; fix with `bull queue fix a`",
        "0 merged, 1 left in the queue",
    ]


def test_render_a_held_line_gives_the_reason() -> None:
    rig = Rig()
    result = EntryResult("b", Outcome.HELD, None, None, ("waits for a",))
    assert lines(rig.queue.render(QueueRun((result,)))) == [
        "held b: waits for a",
        "0 merged, 1 left in the queue",
    ]


def test_render_an_empty_run_says_the_queue_is_empty() -> None:
    assert Rig().queue.render(QueueRun(())).strip() == "The merge queue is empty."


# --- guards (coverage triage) -------------------------------------------------------------


def test_run_with_a_cycle_in_bases_terminates_and_tries_each_entry_at_most_once() -> (
    None
):
    rig = Rig(queued("a", "b"), queued("b", "a"))
    run = rig.queue.run()
    seen = slugs(run)
    assert len(seen) == len(set(seen))
    assert set(seen) <= {"a", "b"}
    assert len(rig.gates.calls) <= 2
    assert rig.git.branch == "main"


def test_run_with_gates_aborted_and_no_failing_step_says_gates_aborted() -> None:
    rig = Rig(queued("a"))
    rig.gates.result = GateRun(
        GateRequest(GateMode.ALL), Verdict.ABORTED, (), 0, {}, (), False, ""
    )
    [result] = rig.queue.run().results
    assert result.outcome is Outcome.FAILED
    assert result.detail == ("gates aborted",)
    assert not rig.calls("fast_forward")


def test_run_with_gates_failed_and_no_failing_step_says_gates_failed() -> None:
    rig = Rig(queued("a"))
    rig.gates.result = GateRun(
        GateRequest(GateMode.ALL), Verdict.FAIL, (), 0, {}, (), False, ""
    )
    [result] = rig.queue.run().results
    assert result.outcome is Outcome.FAILED
    assert result.detail == ("gates failed",)


@pytest.mark.parametrize("text", ["{not json", '{"format": 1}', '{"items": "x"}'])
def test_run_with_a_malformed_merged_backlog_fails_the_entry_and_aborts_the_merge(
    text: str,
) -> None:
    rig = Rig(queued("a"))
    rig.book.merged[BACKLOG] = MergedFile(text, ())
    [result] = rig.queue.run().results
    assert result.outcome is Outcome.FAILED
    assert result.detail
    assert rig.calls("abort_merge")
    assert rig.git.branch == "main"
    assert not rig.calls("fast_forward")


def test_run_fails_the_entry_and_aborts_the_merge_when_the_commit_fails() -> None:
    rig = Rig(queued("a"))

    def boom(root, message):  # type: ignore[no-untyped-def]  # test stand-in
        raise GitError("commit exploded")

    rig.git.commit_all = boom  # type: ignore[method-assign]  # stand-in for the mock
    [result] = rig.queue.run().results
    assert result.outcome is Outcome.FAILED
    assert "commit exploded" in " ".join(result.detail)
    assert rig.calls("abort_merge")
    assert rig.git.branch == "main"


def test_run_fails_the_entry_and_aborts_the_merge_when_a_file_write_fails() -> None:
    rig = Rig(queued("a"))

    def boom(path, text):  # type: ignore[no-untyped-def]  # test stand-in
        raise BullError("disk full")

    rig.files.write_atomic = boom  # type: ignore[method-assign]  # stand-in for the mock
    [result] = rig.queue.run().results
    assert result.outcome is Outcome.FAILED
    assert "disk full" in " ".join(result.detail)
    assert rig.calls("abort_merge")
    assert rig.git.branch == "main"


# --- run: an error inside one entry (verify fix) ---------------------------------------------


def test_run_fails_only_the_entry_whose_merge_raises_and_keeps_going() -> None:
    rig = Rig(queued("a"), queued("b"), queued("c"))
    real = rig.git.merge

    def merge(root, ref):  # type: ignore[no-untyped-def]  # test stand-in
        if ref == "feature/b/main":
            raise GitError("Already up to date: already merged")
        return real(root, ref)

    rig.git.merge = merge  # type: ignore[method-assign]  # stand-in for the mock
    run = rig.queue.run()
    by_slug = {r.slug: r for r in run.results}
    assert by_slug["a"].outcome is Outcome.MERGED
    assert by_slug["a"].sha is not None
    assert by_slug["b"].outcome is Outcome.FAILED
    assert "already merged" in " ".join(by_slug["b"].detail)
    assert by_slug["c"].outcome is Outcome.MERGED
    assert "feature/b/accepted" not in rig.git.tag_names
    assert rig.git.branch == "main"


def test_run_aborts_a_merge_in_progress_when_the_entry_errors_after_it() -> None:
    rig = Rig(queued("a"))
    rig.gates.run = lambda app, request: (_ for _ in ()).throw(  # type: ignore[method-assign]
        BullError("gates cannot run")
    )
    [result] = rig.queue.run().results
    assert result.outcome is Outcome.FAILED
    assert "gates cannot run" in " ".join(result.detail)
    assert rig.git.branch == "main"
    assert not rig.calls("fast_forward")
    assert rig.git.heads["main"] == SAMPLE_SHA


def test_run_fails_the_entry_when_creating_the_queue_branch_raises() -> None:
    rig = Rig(queued("a"), queued("b"))
    real = rig.git.create_branch
    seen: list[str] = []

    def create(root, name, start, switch=True):  # type: ignore[no-untyped-def]  # test stand-in
        seen.append(name)
        if len(seen) == 1:
            raise GitError("cannot create branch")
        real(root, name, start, switch)

    rig.git.create_branch = create  # type: ignore[method-assign]  # stand-in for the mock
    run = rig.queue.run()
    by_slug = {r.slug: r for r in run.results}
    assert by_slug["a"].outcome is Outcome.FAILED
    assert "cannot create branch" in " ".join(by_slug["a"].detail)
    assert by_slug["b"].outcome is Outcome.MERGED
    assert rig.git.branch == "main"


def test_run_keeps_an_earlier_merged_result_when_a_later_entry_errors() -> None:
    rig = Rig(queued("a"), queued("b"))
    calls = {"n": 0}
    real = rig.gates.run

    def run(app, request):  # type: ignore[no-untyped-def]  # test stand-in
        calls["n"] += 1
        if calls["n"] == 2:
            raise BullError("gates exploded")
        return real(app, request)

    rig.gates.run = run  # type: ignore[method-assign]  # stand-in for the mock
    results = rig.queue.run().results
    assert [(r.slug, r.outcome) for r in results] == [
        ("a", Outcome.MERGED),
        ("b", Outcome.FAILED),
    ]
    assert "gates exploded" in " ".join(results[1].detail)
    assert "feature/a/accepted" in rig.git.tag_names
    assert rig.git.branch == "main"


def test_run_holds_the_dependents_of_an_entry_that_errors() -> None:
    rig = Rig(queued("a"), queued("b", "a"), queued("c"))
    real = rig.git.merge

    def merge(root, ref):  # type: ignore[no-untyped-def]  # test stand-in
        if ref == "feature/a/main":
            raise GitError("already merged")
        return real(root, ref)

    rig.git.merge = merge  # type: ignore[method-assign]  # stand-in for the mock
    by_slug = {r.slug: r for r in rig.queue.run().results}
    assert by_slug["a"].outcome is Outcome.FAILED
    assert by_slug["b"].outcome is Outcome.HELD
    assert by_slug["b"].detail == ("waits for a",)
    assert by_slug["c"].outcome is Outcome.MERGED


def test_fix_on_the_queue_returns_the_fix_result() -> None:
    rig = Rig(queued("a"))
    result = rig.queue.fix("a")
    assert result == FixResult("a", "feature/a/main", ())


def test_run_with_a_slug_in_a_base_cycle_terminates_and_tries_each_entry_once() -> None:
    rig = Rig(queued("a", "b"), queued("b", "a"))
    run = rig.queue.run("a")
    seen = slugs(run)
    assert len(seen) == len(set(seen))
    assert set(seen) <= {"a", "b"}
    assert len(rig.gates.calls) <= 2
    assert rig.git.branch == "main"


# --- the night run: run(tag=False) (feature night-run) ----------------------------------------


def test_run_without_tag_merges_the_entry_but_does_not_tag_it() -> None:
    rig = Rig(queued("a"))
    [result] = rig.queue.run(tag=False).results
    assert result.outcome is Outcome.MERGED
    assert result.sha == rig.git.heads["main"]
    assert result.sha != SAMPLE_SHA
    assert rig.calls("fast_forward")
    assert not rig.calls("tag")
    assert "feature/a/accepted" not in rig.git.tag_names
    assert rig.git.branch == "main"


def test_run_without_tag_still_marks_the_item_merged_in_the_backlog() -> None:
    rig = Rig(queued("a"), queued("b"))
    rig.queue.run(tag=False)
    assert rig.merged_backlog_states()["b"] == "merged"


def test_run_without_tag_still_fails_a_failing_entry_and_holds_its_dependents() -> None:
    rig = Rig(queued("a"), queued("b", "a"))
    rig.gates.steps_for = [failing("tests/x.py::t")]
    by_slug = {r.slug: r for r in rig.queue.run(tag=False).results}
    assert by_slug["a"].outcome is Outcome.FAILED
    assert by_slug["b"].outcome is Outcome.HELD
    assert not rig.calls("fast_forward")


def test_run_without_tag_runs_each_entry_in_order() -> None:
    rig = Rig(queued("a"), queued("b"))
    results = rig.queue.run(tag=False).results
    assert [(r.slug, r.outcome) for r in results] == [
        ("a", Outcome.MERGED),
        ("b", Outcome.MERGED),
    ]
    assert not rig.calls("tag")


def test_run_with_tag_true_tags_as_before() -> None:
    rig = Rig(queued("a"))
    rig.queue.run(tag=True)
    assert "feature/a/accepted" in rig.git.tag_names


def test_run_without_tag_keeps_the_same_refusals() -> None:
    rig = Rig(queued("a"))
    rig.git.clean = False
    with pytest.raises(BullError):
        rig.queue.run(tag=False)
    assert not rig.writes_before_refusal()


def test_render_after_run_without_tag_says_not_tagged_yet() -> None:
    rig = Rig(queued("a"))
    run = rig.queue.run(tag=False)
    short = run.results[0].sha[:7]  # type: ignore[index]
    assert lines(rig.queue.render(run)) == [
        f"merged a ({short}, not tagged yet)",
        "1 merged, 0 left in the queue",
    ]


def test_render_after_run_with_tag_says_the_tag() -> None:
    rig = Rig(queued("a"))
    run = rig.queue.run(tag=True)
    short = run.results[0].sha[:7]  # type: ignore[index]
    assert lines(rig.queue.render(run))[0] == (
        f"merged a ({short}, tag feature/a/accepted)"
    )


# --- the queue lock (feature night-run) -------------------------------------------------------


def lock_calls(rig: Rig) -> list[str]:
    return [name for name, _ in rig.lock.calls]


def test_run_takes_the_lock_as_queue_run_with_the_app_root_and_releases_its_token() -> (
    None
):
    rig = Rig(queued("a"))
    rig.queue.run()
    assert rig.lock.calls == [
        ("acquire", (rig.app.root, "queue run")),
        ("release", (rig.app.root, rig.lock.token)),
    ]


def test_run_without_tag_takes_and_releases_the_lock_too() -> None:
    rig = Rig(queued("a"))
    rig.queue.run(tag=False)
    assert lock_calls(rig) == ["acquire", "release"]


def test_run_takes_the_lock_before_the_clean_tree_check() -> None:
    rig = Rig(queued("a"))
    order: list[str] = []
    real = rig.git.is_clean

    def is_clean(root):  # type: ignore[no-untyped-def]  # test stand-in
        order.append("is_clean")
        return real(root)

    rig.git.is_clean = is_clean  # type: ignore[method-assign]  # stand-in for the mock
    real_acquire = rig.lock.acquire

    def acquire(root, holder):  # type: ignore[no-untyped-def]  # test stand-in
        order.append("acquire")
        return real_acquire(root, holder)

    rig.lock.acquire = acquire  # type: ignore[method-assign]  # stand-in for the mock
    rig.queue.run()
    assert order[0] == "acquire"
    assert "is_clean" in order


def test_run_takes_the_lock_before_the_acceptance_check() -> None:
    rig = Rig(queued("a"))
    track = Track(5, ("outline-approved", "setup"))
    rig.store.status = replace(rig.store.status, app=track)
    rig.git.clean = False
    with pytest.raises(BullError):
        rig.queue.run()
    assert lock_calls(rig)[0] == "acquire"


def test_run_releases_the_lock_after_a_dirty_tree_refusal() -> None:
    rig = Rig(queued("a"))
    rig.git.clean = False
    with pytest.raises(BullError):
        rig.queue.run()
    assert rig.lock.calls[-1] == ("release", (rig.app.root, rig.lock.token))


def test_run_releases_the_lock_after_a_not_accepted_refusal() -> None:
    rig = Rig(queued("a"))
    track = Track(5, ("outline-approved", "setup"))
    rig.store.status = replace(rig.store.status, app=track)
    with pytest.raises(BullError):
        rig.queue.run()
    assert lock_calls(rig) == ["acquire", "release"]


def test_run_releases_the_lock_after_an_unknown_slug_refusal() -> None:
    rig = Rig(queued("a"))
    with pytest.raises(BullError):
        rig.queue.run("ghost")
    assert lock_calls(rig) == ["acquire", "release"]


def test_run_releases_the_lock_for_an_empty_queue() -> None:
    rig = Rig()
    rig.queue.run()
    assert lock_calls(rig) == ["acquire", "release"]


def test_run_releases_the_lock_after_an_error_mid_run() -> None:
    rig = Rig(queued("a"))

    def boom():  # type: ignore[no-untyped-def]  # test stand-in
        raise BullError("backlog unreadable")

    rig.cycle.merge_queue = boom  # type: ignore[method-assign]  # stand-in for the mock
    with pytest.raises(BullError, match="backlog unreadable"):
        rig.queue.run()
    assert rig.lock.calls[-1] == ("release", (rig.app.root, rig.lock.token))


def test_run_with_the_lock_held_raises_and_does_nothing_else() -> None:
    rig = Rig(queued("a"))
    rig.lock.held = sample_lock_info()
    with pytest.raises(QueueLockedError):
        rig.queue.run()
    assert lock_calls(rig) == ["acquire"]
    assert rig.git.calls == []
    assert rig.gates.calls == []
    assert not rig.writes_before_refusal()


def test_run_without_tag_with_the_lock_held_raises_too() -> None:
    rig = Rig(queued("a"))
    rig.lock.held = sample_lock_info()
    with pytest.raises(QueueLockedError):
        rig.queue.run(tag=False)
    assert rig.git.calls == []


def test_move_and_remove_do_not_take_the_lock() -> None:
    rig = Rig(queued("a"), queued("b"))
    rig.queue.move("b", 1)
    rig.queue.remove("a")
    assert rig.lock.calls == []


# --- push after merge (feature push-after-merge) ----------------------------------------------


class SpyPusher(MockTrunkPusher):
    """Records the branch and the lock state at the moment of each push."""

    def __init__(self, git: MockGit, lock: MockQueueLock) -> None:
        super().__init__()
        self.git = git
        self.lock = lock
        self.seen: list[tuple[str | None, list[str]]] = []

    def push(self, root):  # type: ignore[no-untyped-def]  # mirrors the mock's signature
        self.seen.append((self.git.branch, [n for n, _ in self.lock.calls]))
        return super().push(root)


def pushes(rig: Rig) -> list[tuple[object, ...]]:
    return [args for n, args in rig.pusher.calls if n == "push"]


def failed_push() -> PushResult:
    return PushResult(
        PushOutcome.FAILED, "origin", (), ("main (rejected: non-fast-forward)",)
    )


def test_run_pushes_once_with_the_app_root_after_a_merge_when_enabled() -> None:
    rig = Rig(queued("a"), queued("b"))
    run = rig.queue.run()
    assert pushes(rig) == [(rig.app.root,)]
    assert run.push == sample_push()


def test_run_does_not_push_when_nothing_merged() -> None:
    rig = Rig(queued("a"))
    rig.gates.steps_for = [failing("t")]
    run = rig.queue.run()
    assert run.push is None
    assert pushes(rig) == []


def test_run_of_an_empty_queue_does_not_push() -> None:
    rig = Rig()
    assert rig.queue.run().push is None
    assert pushes(rig) == []


def test_run_does_not_push_when_push_is_disabled() -> None:
    rig = Rig(queued("a"))
    rig.pusher.is_enabled = False
    run = rig.queue.run()
    assert run.push is None
    assert pushes(rig) == []
    assert run.results[0].outcome is Outcome.MERGED


def test_run_without_tag_never_pushes() -> None:
    rig = Rig(queued("a"))
    run = rig.queue.run(tag=False)
    assert run.push is None
    assert pushes(rig) == []


def test_run_pushes_when_one_entry_merged_and_another_failed() -> None:
    rig = Rig(queued("a"), queued("b"))
    rig.gates.steps_for = [None, failing("t")]
    run = rig.queue.run()
    assert [r.outcome for r in run.results] == [Outcome.MERGED, Outcome.FAILED]
    assert pushes(rig) == [(rig.app.root,)]


def test_run_pushes_on_the_starting_branch_while_the_lock_is_held() -> None:
    rig = Rig(queued("a"))
    spy = SpyPusher(rig.git, rig.lock)
    rig.queue = LiveMergeQueue(
        rig.app,
        rig.git,
        rig.files,
        rig.clock,
        rig.refs,
        rig.store,
        rig.backlog,
        rig.cycle,
        rig.gates,
        rig.book,
        rig.lock,
        spy,
    )
    rig.git.branch = "feature/x/main"
    rig.git.branches.add("feature/x/main")
    rig.queue.run()
    assert spy.seen == [("feature/x/main", ["acquire"])]
    assert lock_calls(rig) == ["acquire", "release"]


def test_a_failed_push_leaves_every_entry_outcome_unchanged() -> None:
    rig = Rig(queued("a"), queued("b"))
    baseline = Rig(queued("a"), queued("b")).queue.run()
    rig.pusher.result = failed_push()
    run = rig.queue.run()
    assert run.results == baseline.results
    assert run.push == failed_push()
    assert rig.git.heads["main"] == run.results[-1].sha
    assert "feature/a/accepted" in rig.git.tag_names


def test_run_releases_the_lock_after_a_failed_push() -> None:
    rig = Rig(queued("a"))
    rig.pusher.result = failed_push()
    rig.queue.run()
    assert lock_calls(rig) == ["acquire", "release"]


def test_render_puts_the_push_line_after_the_results_and_before_the_count() -> None:
    rig = Rig()
    rig.pusher.rendered = "pushed main and 1 tag(s) to origin"
    plain = lines(rig.queue.render(sample_run()))
    out = lines(rig.queue.render(replace(sample_run(), push=sample_push())))
    assert out == [*plain[:-1], "pushed main and 1 tag(s) to origin", plain[-1]]
    assert ("render", (sample_push(),)) in rig.pusher.calls


def test_render_without_a_push_has_no_push_line() -> None:
    rig = Rig()
    rig.pusher.rendered = "PUSH LINE"
    out = rig.queue.render(sample_run())
    assert "PUSH LINE" not in out
    assert [n for n, _ in rig.pusher.calls if n == "render"] == []
