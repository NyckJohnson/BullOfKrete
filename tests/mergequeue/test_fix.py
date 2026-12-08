"""Tests for `bull.Modules.mergequeue.fix` (`fix_queued`), feature merge-queue-and-night-run.

Shapes chosen here: "queued" is what `FeatureCycle.merge_queue()` returns; the merge base's
version of a bookkeeping file is `git.show_file(git.merge_base(...), path)`, ours is the feature
branch's (read as `HEAD` or the branch), theirs is the trunk's. Refusals are `BullError`s.
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from bull.Modules.features.Contracts import BacklogItem, ItemState
from bull.Modules.features.mocks import MockBacklog, MockFeatureCycle, sample_item
from bull.Modules.foundation.Contracts import BullError
from bull.Modules.foundation.mocks import MockFiles, sample_layout
from bull.Modules.mergequeue.Contracts import FixResult, MergedFile
from bull.Modules.mergequeue.fix import fix_queued
from bull.Modules.mergequeue.mocks import MockBookkeeping
from bull.Modules.status.Contracts import ActiveFeature, Track
from bull.Modules.status.mocks import MockRefs, MockStatusStore, sample_status

from .test_queue import SpyGit

STATUS = ".bull/status.json"
BACKLOG = ".bull/backlog.json"
MEMO = "docs/outline.md"
BASE_SHA = "b" * 40
SLUG = "dark-mode"
BRANCH = f"feature/{SLUG}/main"
MESSAGE = f"chore: fix queued feature {SLUG}"


def queued(slug: str) -> BacklogItem:
    return replace(sample_item(slug, slug), state=ItemState.ACCEPTED)


class Rig:
    def __init__(self, *slugs: str) -> None:
        self.app = sample_layout()
        self.git = SpyGit()
        self.files = MockFiles()
        self.refs = MockRefs()
        status = sample_status()
        status = replace(
            status,
            app=replace(
                status.app, checkpoints=(*status.app.checkpoints, "app-accepted")
            ),
            feature=None,
        )
        self.store = MockStatusStore(status)
        self.backlog = MockBacklog()
        self.cycle = MockFeatureCycle()
        self.book = MockBookkeeping()
        items = [queued(s) for s in (slugs or (SLUG,))]
        self.cycle.queue = list(items)
        self.backlog.backlog = list(items)
        for item in items:
            self.git.branches.add(f"feature/{item.slug}/main")
        self.log: list[tuple[str, str | None]] = []
        original = self.git.commit_all

        def spy(root, message):  # type: ignore[no-untyped-def]  # test spy
            self.log.append((message, self.git.branch))
            return original(root, message)

        self.git.commit_all = spy  # type: ignore[method-assign]  # spy on the mock

    def fix(self, slug: str = SLUG) -> FixResult:
        return fix_queued(
            slug,
            app=self.app,
            git=self.git,
            files=self.files,
            refs=self.refs,
            store=self.store,
            backlog=self.backlog,
            cycle=self.cycle,
            bookkeeping=self.book,
        )

    def calls(self, name: str) -> list[tuple[object, ...]]:
        return [args for n, args in self.git.calls if n == name]

    def written(self, path: str) -> str | None:
        return self.files.texts.get(self.app.root / path)

    def wrote_anything(self) -> bool:
        git_writes = {"commit_all", "create_branch", "switch", "merge", "tag"}
        git_wrote = any(n in git_writes for n, _ in self.git.calls)
        backlog_wrote = any(n == "set_state" for n, _ in self.backlog.calls)
        store_wrote = any(n == "resume_feature" for n, _ in self.store.calls)
        return git_wrote or backlog_wrote or store_wrote or bool(self.files.texts)

    def seed(self) -> None:
        self.git.base_sha = BASE_SHA
        for path in (STATUS, BACKLOG, MEMO):
            self.git.files_at[(BASE_SHA, path)] = f"BASE {path}"
            for ours in (BRANCH, "HEAD"):
                self.git.files_at[(ours, path)] = f"OURS {path}"
            self.git.files_at[("main", path)] = f"THEIRS {path}"


def refusal(e: pytest.ExceptionInfo[BullError]) -> str:
    return f"{e.value.message} {e.value.fix}"


# --- refusals ------------------------------------------------------------------------------


def test_refuses_off_the_trunk() -> None:
    rig = Rig()
    rig.git.branch = "feature/x/main"
    with pytest.raises(BullError) as e:
        rig.fix()
    assert "switch to main" in refusal(e)
    assert not rig.wrote_anything()


def test_off_the_trunk_refusal_still_names_the_merge_queue() -> None:
    rig = Rig()
    rig.git.branch = "feature/x/main"
    with pytest.raises(BullError) as e:
        rig.fix()
    assert "merge queue" in refusal(e)
    assert not rig.wrote_anything()


def test_refuses_a_dirty_tree() -> None:
    rig = Rig()
    rig.git.clean = False
    with pytest.raises(BullError) as e:
        rig.fix()
    assert "commit first" in refusal(e)
    assert not rig.wrote_anything()


def test_refuses_before_the_app_is_accepted() -> None:
    rig = Rig()
    rig.store.status = replace(
        rig.store.status, app=Track(5, ("outline-approved", "setup"))
    )
    with pytest.raises(BullError):
        rig.fix()
    assert not rig.wrote_anything()


def test_refuses_during_an_adoption() -> None:
    rig = Rig()
    rig.store.status = replace(rig.store.status, adoption=Track(3, ()))
    with pytest.raises(BullError):
        rig.fix()
    assert not rig.wrote_anything()


def test_refuses_while_a_feature_is_active() -> None:
    rig = Rig()
    feature = ActiveFeature("other", Track(3, ()), ())
    rig.store.status = replace(rig.store.status, feature=feature)
    with pytest.raises(BullError) as e:
        rig.fix()
    assert "finish or accept other first" in refusal(e)
    assert not rig.wrote_anything()


def test_refuses_a_slug_not_in_the_merge_queue() -> None:
    rig = Rig()
    with pytest.raises(BullError) as e:
        rig.fix("ghost")
    assert "ghost" in refusal(e)
    assert not rig.wrote_anything()


# --- reopening -----------------------------------------------------------------------------


def test_reopens_the_item_and_resumes_the_feature_on_the_trunk_and_commits() -> None:
    rig = Rig()
    rig.fix()
    assert ("set_state", (SLUG, ItemState.ACTIVE, None)) in rig.backlog.calls
    assert ("resume_feature", (SLUG,)) in rig.store.calls
    assert rig.log[0] == (MESSAGE, "main")


def test_makes_the_same_changes_and_commit_on_the_feature_branch() -> None:
    rig = Rig()
    rig.fix()
    assert rig.calls("switch") == [(rig.app.root, BRANCH)]
    assert rig.log[1] == (MESSAGE, BRANCH)
    assert [n for n, _ in rig.backlog.calls].count("set_state") == 2
    assert [n for n, _ in rig.store.calls].count("resume_feature") == 2


def test_merges_the_trunk_into_the_feature_branch() -> None:
    rig = Rig()
    rig.fix()
    assert rig.calls("merge") == [(rig.app.root, "main")]
    assert rig.git.branch == BRANCH


def test_the_merge_comes_after_the_branch_commit() -> None:
    rig = Rig()
    rig.fix()
    names = [n for n, _ in rig.git.calls if n in {"commit_all", "switch", "merge"}]
    assert names == ["commit_all", "switch", "commit_all", "merge", "commit_all"]


# --- a clean merge -------------------------------------------------------------------------


def test_a_clean_merge_is_committed_and_reported() -> None:
    rig = Rig()
    result = rig.fix()
    assert result == FixResult(SLUG, BRANCH, ())
    assert rig.log[-1] == (f"Merge main into {BRANCH}", BRANCH)
    assert len(rig.log) == 3


def test_the_clean_merge_commit_follows_the_bookkeeping_writes() -> None:
    rig = Rig()
    rig.book.merged[MEMO] = MergedFile("MERGED MEMO\n", ())
    seen: list[str | None] = []
    original = rig.git.commit_all

    def spy(root, message):  # type: ignore[no-untyped-def]  # test spy
        seen.append(rig.written(MEMO))
        return original(root, message)

    rig.git.commit_all = spy  # type: ignore[method-assign]  # spy on the spy
    rig.fix()
    assert seen[-1] == "MERGED MEMO\n"


# --- bookkeeping ---------------------------------------------------------------------------


def test_merges_each_bookkeeping_path_from_base_ours_and_theirs() -> None:
    rig = Rig()
    rig.seed()
    rig.fix()
    merges = {args[0]: args for name, args in rig.book.calls if name == "merge"}
    assert set(merges) == {STATUS, BACKLOG, MEMO}
    for path, (_p, base, ours, theirs, _memo) in merges.items():
        assert (base, ours, theirs) == (
            f"BASE {path}",
            f"OURS {path}",
            f"THEIRS {path}",
        )


def test_merges_the_memo_first_and_gives_status_the_merged_memo() -> None:
    rig = Rig()
    rig.book.merged[MEMO] = MergedFile("MERGED MEMO\n", ())
    rig.fix()
    merges = [args for name, args in rig.book.calls if name == "merge"]
    assert merges[0][0] == MEMO
    status = next(m for m in merges if m[0] == STATUS)
    assert status[4] == "MERGED MEMO\n"


def test_writes_the_merged_bookkeeping_files() -> None:
    rig = Rig()
    rig.book.merged[MEMO] = MergedFile("MERGED MEMO\n", ())
    rig.book.merged[STATUS] = MergedFile("MERGED STATUS\n", ())
    rig.book.merged[BACKLOG] = MergedFile("MERGED BACKLOG\n", ())
    rig.fix()
    assert rig.written(MEMO) == "MERGED MEMO\n"
    assert rig.written(STATUS) == "MERGED STATUS\n"
    assert rig.written(BACKLOG) == "MERGED BACKLOG\n"


def test_git_conflicts_on_bookkeeping_paths_alone_are_not_conflicts() -> None:
    rig = Rig()
    rig.git.conflicts_for["main"] = [STATUS, BACKLOG, MEMO]
    result = rig.fix()
    assert result.conflicts == ()
    assert rig.log[-1] == (f"Merge main into {BRANCH}", BRANCH)


# --- conflicts -----------------------------------------------------------------------------


def test_other_conflicts_leave_the_merge_in_progress() -> None:
    rig = Rig()
    rig.git.conflicts_for["main"] = ["src/x.py", "src/y.py"]
    result = rig.fix()
    assert result.slug == SLUG
    assert result.branch == BRANCH
    assert set(result.conflicts) == {"src/x.py", "src/y.py"}
    assert not rig.calls("abort_merge")
    assert len(rig.log) == 2
    assert all(not m.startswith("Merge") for m, _ in rig.log)


def test_other_conflicts_still_write_the_bookkeeping_files() -> None:
    rig = Rig()
    rig.git.conflicts_for["main"] = ["src/x.py", STATUS]
    rig.book.merged[STATUS] = MergedFile("MERGED STATUS\n", ())
    result = rig.fix()
    assert rig.written(STATUS) == "MERGED STATUS\n"
    assert "src/x.py" in result.conflicts
    assert STATUS not in result.conflicts


def test_a_bookkeeping_conflict_is_listed_and_the_merge_left_in_progress() -> None:
    rig = Rig()
    conflict = f"{MEMO} § Behavior"
    rig.book.merged[MEMO] = MergedFile("<<<<", (conflict,))
    result = rig.fix()
    assert conflict in result.conflicts
    assert rig.written(MEMO) == "<<<<"
    assert not rig.calls("abort_merge")
    assert all(not m.startswith("Merge") for m, _ in rig.log)


# --- guards (coverage triage) --------------------------------------------------------------


def test_a_missing_feature_branch_is_refused_before_any_change() -> None:
    rig = Rig()
    rig.git.branches.discard(BRANCH)
    with pytest.raises(BullError, match="is missing"):
        rig.fix()
    assert not rig.wrote_anything()


def test_a_bookkeeping_merge_error_aborts_the_merge_and_reraises() -> None:
    rig = Rig()
    rig.book.error = BullError("bookkeeping exploded")
    with pytest.raises(BullError, match="bookkeeping exploded"):
        rig.fix()
    assert rig.calls("abort_merge")
    assert [m for m, _ in rig.log] == [MESSAGE, MESSAGE]
    assert [b for _, b in rig.log] == ["main", BRANCH]


# --- (Verify) staging the bookkeeping files bull wrote ---------------------------------------


def staged(rig: Rig) -> list[set[str]]:
    return [set(paths) for _root, paths in rig.calls("stage")]  # type: ignore[attr-defined]


def test_stages_the_clean_bookkeeping_files_when_other_conflicts_remain() -> None:
    rig = Rig()
    rig.git.conflicts_for["main"] = ["src/x.py", STATUS, BACKLOG, MEMO]
    result = rig.fix()
    assert staged(rig) == [{STATUS, BACKLOG, MEMO}]
    assert result.conflicts == ("src/x.py",)


def test_staged_paths_are_staged_after_they_are_written() -> None:
    rig = Rig()
    rig.git.conflicts_for["main"] = ["src/x.py"]
    order: list[str] = []
    original = rig.git.stage

    def spy(root, paths):  # type: ignore[no-untyped-def]  # test spy
        order.append(f"stage:{rig.written(MEMO)}")
        return original(root, paths)

    rig.git.stage = spy  # type: ignore[method-assign]  # spy on the mock
    rig.book.merged[MEMO] = MergedFile("MERGED MEMO\n", ())
    rig.fix()
    assert order == ["stage:MERGED MEMO\n"]


def test_a_bookkeeping_file_with_its_own_conflict_is_not_staged() -> None:
    rig = Rig()
    rig.git.conflicts_for["main"] = ["src/x.py", MEMO]
    rig.book.merged[MEMO] = MergedFile("<<<<", (f"{MEMO} § Behavior",))
    result = rig.fix()
    assert staged(rig) == [{STATUS, BACKLOG}]
    assert f"{MEMO} § Behavior" in result.conflicts
    assert "src/x.py" in result.conflicts


def test_only_a_bookkeeping_conflict_stages_the_other_bookkeeping_files() -> None:
    rig = Rig()
    rig.book.merged[MEMO] = MergedFile("<<<<", (f"{MEMO} § Behavior",))
    result = rig.fix()
    assert staged(rig) == [{STATUS, BACKLOG}]
    assert result.conflicts == (f"{MEMO} § Behavior",)


def test_a_clean_merge_stages_nothing() -> None:
    rig = Rig()
    rig.fix()
    assert not rig.calls("stage")


def test_git_conflicts_on_bookkeeping_paths_alone_stage_nothing() -> None:
    rig = Rig()
    rig.git.conflicts_for["main"] = [STATUS, BACKLOG, MEMO]
    result = rig.fix()
    assert result.conflicts == ()
    assert not rig.calls("stage")


# --- (Verify) fixing a feature `queue remove` took out ---------------------------------------


def removed_rig(branch_state: str = "accepted") -> Rig:
    rig = Rig()
    item = replace(sample_item(SLUG, SLUG), state=ItemState.ABANDONED)
    rig.cycle.queue = []
    rig.backlog.backlog = [item]
    text = json.dumps(
        {"format": 1, "items": [{"slug": SLUG, "state": branch_state, "title": SLUG}]}
    )
    rig.git.files_at[(BRANCH, BACKLOG)] = text
    return rig


def test_a_removed_feature_is_reopened_on_both_branches() -> None:
    rig = removed_rig()
    result = rig.fix()
    assert result == FixResult(SLUG, BRANCH, ())
    assert ("set_state", (SLUG, ItemState.ACTIVE, None)) in rig.backlog.calls
    assert [n for n, _ in rig.backlog.calls].count("set_state") == 2
    assert [n for n, _ in rig.store.calls].count("resume_feature") == 2
    assert ("resume_feature", (SLUG,)) in rig.store.calls
    assert rig.log[0] == (MESSAGE, "main")
    assert rig.log[1] == (MESSAGE, BRANCH)
    assert rig.calls("merge") == [(rig.app.root, "main")]


def test_a_feature_abandoned_during_its_cycle_stays_refused() -> None:
    rig = removed_rig("active")
    with pytest.raises(BullError) as e:
        rig.fix()
    assert f"{SLUG} is not in the merge queue" in refusal(e)
    assert not rig.wrote_anything()


def test_an_abandoned_feature_without_a_branch_stays_refused() -> None:
    rig = removed_rig()
    rig.git.branches.discard(BRANCH)
    with pytest.raises(BullError) as e:
        rig.fix()
    assert f"{SLUG} is not in the merge queue" in refusal(e)
    assert not rig.wrote_anything()


def test_an_abandoned_feature_whose_branch_has_no_backlog_stays_refused() -> None:
    rig = removed_rig()
    del rig.git.files_at[(BRANCH, BACKLOG)]
    with pytest.raises(BullError) as e:
        rig.fix()
    assert f"{SLUG} is not in the merge queue" in refusal(e)
    assert not rig.wrote_anything()


def test_a_dropped_feature_stays_refused() -> None:
    rig = removed_rig()
    rig.backlog.backlog = [replace(rig.backlog.backlog[0], state=ItemState.DROPPED)]
    with pytest.raises(BullError) as e:
        rig.fix()
    assert f"{SLUG} is not in the merge queue" in refusal(e)
    assert not rig.wrote_anything()


def test_a_removed_feature_with_conflicts_is_left_for_resolving() -> None:
    rig = removed_rig()
    rig.git.conflicts_for["main"] = ["src/x.py", STATUS]
    result = rig.fix()
    assert result.conflicts == ("src/x.py",)
    assert staged(rig) == [{STATUS, BACKLOG, MEMO}]


@pytest.mark.parametrize(
    "text",
    ["{not json", '{"items": {}}', "[1, 2]", '{"items": [{"state": "accepted"}]}'],
)
def test_an_abandoned_feature_with_an_unreadable_branch_backlog_stays_refused(
    text: str,
) -> None:
    rig = removed_rig()
    rig.git.files_at[(BRANCH, BACKLOG)] = text
    with pytest.raises(BullError) as e:
        rig.fix()
    assert f"{SLUG} is not in the merge queue" in refusal(e)
    assert not rig.wrote_anything()


# --- parking follows the trunk (feature park-and-unpark) -------------------------------------

PARKED_X = {
    "slug": "big-font",
    "stage": 5,
    "checkpoints": ["outline-approved", "setup"],
    "applied_contracts": [],
    "standalone_tweak": False,
    "branch": "feature/big-font/main",
    "stash": None,
}
PARKED_Y = {**PARKED_X, "slug": "other", "branch": "feature/other/main", "stash": "s"}


def status_text(parked: object = ..., **extra: object) -> str:
    data: dict[str, object] = {"format": 1, "kind": "app", **extra}
    if parked is not ...:
        data["parked"] = parked
    return json.dumps(data)


def fix_parked(
    branch_text: str, trunk_text: str | None
) -> tuple[Rig, dict[str, object]]:
    rig = Rig()
    rig.git.base_sha = BASE_SHA
    for ours in (BRANCH, "HEAD"):
        rig.git.files_at[(ours, STATUS)] = branch_text
    if trunk_text is not None:
        rig.git.files_at[("main", STATUS)] = trunk_text
    rig.fix()
    written = rig.written(STATUS)
    assert written is not None
    return rig, json.loads(written)


def test_fix_clears_the_branchs_stale_parked_when_the_trunk_has_none() -> None:
    _rig, data = fix_parked(status_text(PARKED_Y), status_text(None))
    assert data["parked"] is None


def test_fix_takes_the_trunks_parked_record_over_the_branchs() -> None:
    _rig, data = fix_parked(status_text(PARKED_Y), status_text(PARKED_X))
    assert data["parked"] == PARKED_X


def test_fix_takes_the_trunks_parked_record_when_the_branch_has_none() -> None:
    _rig, data = fix_parked(status_text(None), status_text(PARKED_X))
    assert data["parked"] == PARKED_X


def test_fix_reads_a_trunk_status_without_a_parked_field_as_null() -> None:
    _rig, data = fix_parked(status_text(PARKED_Y), status_text())
    assert data["parked"] is None


def test_fix_reads_a_missing_trunk_status_file_as_no_parked_feature() -> None:
    _rig, data = fix_parked(status_text(PARKED_Y), None)
    assert data["parked"] is None


def test_fix_keeps_the_other_status_fields_from_the_branch() -> None:
    branch = status_text(PARKED_Y, feature={"slug": SLUG, "stage": 4})
    trunk = status_text(PARKED_X, feature=None, kind="other")
    _rig, data = fix_parked(branch, trunk)
    assert data["feature"] == {"slug": SLUG, "stage": 4}
    assert data["kind"] == "app"
    assert data["parked"] == PARKED_X


def test_fix_takes_parked_from_the_trunk_while_other_conflicts_remain() -> None:
    rig = Rig()
    rig.git.base_sha = BASE_SHA
    rig.git.files_at[(BRANCH, STATUS)] = status_text(PARKED_Y)
    rig.git.files_at[("HEAD", STATUS)] = status_text(PARKED_Y)
    rig.git.files_at[("main", STATUS)] = status_text(None)
    rig.git.conflicts_for["main"] = ["src/x.py", STATUS]
    result = rig.fix()
    assert result.conflicts == ("src/x.py",)
    written = rig.written(STATUS)
    assert written is not None
    assert json.loads(written)["parked"] is None


def test_fix_keeps_the_record_when_branch_and_trunk_have_the_same_parked() -> None:
    _rig, data = fix_parked(status_text(PARKED_X), status_text(PARKED_X))
    assert data["parked"] == PARKED_X


def test_fix_keeps_parked_null_when_branch_and_trunk_both_have_null() -> None:
    _rig, data = fix_parked(status_text(None), status_text(None))
    assert data["parked"] is None


def test_fix_keeps_parked_absent_or_null_when_branch_lacks_it_and_trunk_is_null() -> (
    None
):
    _rig, data = fix_parked(status_text(), status_text(None))
    assert data.get("parked") is None


def test_fix_writes_a_merged_status_that_is_not_json_exactly_as_merged() -> None:
    merged = '<<<<<<< ours\n{"parked": 1}\n=======\n{"parked": 2}\n>>>>>>> theirs\n'
    rig = Rig()
    rig.git.base_sha = BASE_SHA
    for ours in (BRANCH, "HEAD"):
        rig.git.files_at[(ours, STATUS)] = status_text(PARKED_Y)
    rig.git.files_at[("main", STATUS)] = status_text(PARKED_X)
    rig.book.merged[STATUS] = MergedFile(merged, ())
    result = rig.fix()
    assert rig.written(STATUS) == merged
    assert result.conflicts == ()


def test_fix_writes_a_merged_status_that_is_not_an_object_exactly_as_merged() -> None:
    rig = Rig()
    rig.git.base_sha = BASE_SHA
    for ours in (BRANCH, "HEAD"):
        rig.git.files_at[(ours, STATUS)] = status_text(PARKED_Y)
    rig.git.files_at[("main", STATUS)] = status_text(PARKED_X)
    rig.book.merged[STATUS] = MergedFile("[]", ())
    rig.fix()
    assert rig.written(STATUS) == "[]"
