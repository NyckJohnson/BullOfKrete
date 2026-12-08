"""Tests for `LiveFeatureResumer` in `bull.Modules.mergequeue.fix` (feature reopen-finished-units).

Shapes chosen here: the branch's own `.bull/status.json` and `.bull/backlog.json` are read with
`git.show_file(branch, path)`; the status file holds `{"feature": {"slug", "stage",
"checkpoints", "applied_contracts"}}`. Refusals are `BullError`s raised before any change.
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from bull.Modules.features.Contracts import ItemState, ResumeResult
from bull.Modules.features.mocks import MockBacklog, sample_item
from bull.Modules.foundation.Contracts import BullError
from bull.Modules.foundation.mocks import MockFiles, sample_layout
from bull.Modules.mergequeue.Contracts import MergedFile
from bull.Modules.mergequeue.fix import LiveFeatureResumer
from bull.Modules.mergequeue.mocks import MockBookkeeping
from bull.Modules.status.Contracts import ActiveFeature, Track
from bull.Modules.status.mocks import MockRefs, MockStatusStore, sample_status

from .test_queue import SpyGit

STATUS = ".bull/status.json"
BACKLOG = ".bull/backlog.json"
MEMO = "docs/outline.md"
SLUG = "dark-mode"
BRANCH = f"feature/{SLUG}/main"
MESSAGE = f"chore: resume feature {SLUG}"
CHECKPOINTS = ("outline-approved", "setup", "skeleton", "ui-approved")


def branch_status(
    slug: str = SLUG, stage: int = 6, checkpoints: tuple[str, ...] = CHECKPOINTS
) -> str:
    feature = {
        "slug": slug,
        "stage": stage,
        "checkpoints": list(checkpoints),
        "applied_contracts": [],
    }
    return json.dumps({"format": 1, "kind": "app", "feature": feature})


def branch_backlog(state: str = "active") -> str:
    item = {"slug": SLUG, "state": state, "title": SLUG}
    return json.dumps({"format": 1, "items": [item]})


class Rig:
    def __init__(
        self,
        *,
        stage: int = 6,
        checkpoints: tuple[str, ...] = CHECKPOINTS,
        state: ItemState = ItemState.ABANDONED,
    ) -> None:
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
        self.backlog.backlog = [replace(sample_item(SLUG, SLUG), state=state)]
        self.book = MockBookkeeping()
        self.git.branches.add(BRANCH)
        self.git.files_at[(BRANCH, STATUS)] = branch_status(SLUG, stage, checkpoints)
        self.git.files_at[(BRANCH, BACKLOG)] = branch_backlog()
        self.log: list[tuple[str, str | None]] = []
        original = self.git.commit_all

        def spy(root, message):  # type: ignore[no-untyped-def]  # test spy
            self.log.append((message, self.git.branch))
            return original(root, message)

        self.git.commit_all = spy  # type: ignore[method-assign]  # spy on the mock
        self.resumer = LiveFeatureResumer(
            self.app,
            self.git,
            self.files,
            self.refs,
            self.store,
            self.backlog,
            self.book,
        )

    def resume(self, slug: str = SLUG) -> ResumeResult:
        return self.resumer.resume(slug)

    def calls(self, name: str) -> list[tuple[object, ...]]:
        return [args for n, args in self.git.calls if n == name]

    def wrote_anything(self) -> bool:
        git_writes = {"commit_all", "create_branch", "switch", "merge", "tag"}
        git_wrote = any(n in git_writes for n, _ in self.git.calls)
        backlog_wrote = any(n == "set_state" for n, _ in self.backlog.calls)
        store_wrote = any(n == "resume_feature" for n, _ in self.store.calls)
        return git_wrote or backlog_wrote or store_wrote or bool(self.files.texts)


def refusal(e: pytest.ExceptionInfo[BullError]) -> str:
    return f"{e.value.message} {e.value.fix}"


# --- refusals ------------------------------------------------------------------------------


def test_refuses_off_the_trunk() -> None:
    rig = Rig()
    rig.git.branch = "feature/x/main"
    with pytest.raises(BullError) as e:
        rig.resume()
    assert "switch to main" in refusal(e)
    assert not rig.wrote_anything()


def test_off_the_trunk_refusal_names_resume_not_the_merge_queue() -> None:
    rig = Rig()
    rig.git.branch = "feature/x/main"
    with pytest.raises(BullError) as e:
        rig.resume()
    text = refusal(e)
    assert "feature/x/main" in text
    assert "bull feature resume" in text
    assert "main" in text
    assert "merge queue" not in text
    assert not rig.wrote_anything()


def test_refuses_a_dirty_tree() -> None:
    rig = Rig()
    rig.git.clean = False
    with pytest.raises(BullError) as e:
        rig.resume()
    assert "commit first" in refusal(e)
    assert not rig.wrote_anything()


def test_refuses_before_the_app_is_accepted() -> None:
    rig = Rig()
    rig.store.status = replace(
        rig.store.status, app=Track(5, ("outline-approved", "setup"))
    )
    with pytest.raises(BullError):
        rig.resume()
    assert not rig.wrote_anything()


def test_refuses_during_an_adoption() -> None:
    rig = Rig()
    rig.store.status = replace(rig.store.status, adoption=Track(3, ()))
    with pytest.raises(BullError):
        rig.resume()
    assert not rig.wrote_anything()


def test_refuses_while_another_feature_is_active() -> None:
    rig = Rig()
    feature = ActiveFeature("other", Track(3, ()), ())
    rig.store.status = replace(rig.store.status, feature=feature)
    with pytest.raises(BullError) as e:
        rig.resume()
    assert "finish or accept other first" in refusal(e)
    assert not rig.wrote_anything()


def test_refuses_an_unknown_slug() -> None:
    rig = Rig()
    with pytest.raises(BullError) as e:
        rig.resume("ghost")
    assert "no feature ghost" in refusal(e)
    assert not rig.wrote_anything()


def test_refuses_a_queued_item_and_points_to_feature_start() -> None:
    rig = Rig(state=ItemState.QUEUED)
    with pytest.raises(BullError) as e:
        rig.resume()
    assert f"start it with `bull feature start {SLUG}`" in refusal(e)
    assert not rig.wrote_anything()


@pytest.mark.parametrize(
    "state",
    [
        ItemState.ACTIVE,
        ItemState.ACCEPTED,
        ItemState.DROPPED,
        ItemState.MERGED,
    ],
)
def test_refuses_an_item_that_is_not_set_aside(state: ItemState) -> None:
    rig = Rig(state=state)
    with pytest.raises(BullError) as e:
        rig.resume()
    assert f"{SLUG} is {state.value}, not set aside" in refusal(e)
    assert not rig.wrote_anything()


def test_refuses_a_missing_feature_branch() -> None:
    rig = Rig()
    rig.git.branches.discard(BRANCH)
    with pytest.raises(BullError) as e:
        rig.resume()
    assert f"branch {BRANCH} is missing" in refusal(e)
    assert not rig.wrote_anything()


def test_refuses_when_the_branch_has_the_item_accepted() -> None:
    rig = Rig()
    rig.git.files_at[(BRANCH, BACKLOG)] = branch_backlog("accepted")
    with pytest.raises(BullError) as e:
        rig.resume()
    assert f"{SLUG} was accepted: use `bull queue fix {SLUG}`" in refusal(e)
    assert not rig.wrote_anything()


@pytest.mark.parametrize("state", ["queued", "abandoned", "dropped", "merged"])
def test_refuses_when_the_branch_has_the_item_not_active(state: str) -> None:
    rig = Rig()
    rig.git.files_at[(BRANCH, BACKLOG)] = branch_backlog(state)
    with pytest.raises(BullError):
        rig.resume()
    assert not rig.wrote_anything()


def test_refuses_when_the_branch_status_holds_another_feature() -> None:
    rig = Rig()
    rig.git.files_at[(BRANCH, STATUS)] = branch_status("other")
    with pytest.raises(BullError):
        rig.resume()
    assert not rig.wrote_anything()


def test_refuses_when_the_branch_status_holds_no_active_feature() -> None:
    rig = Rig()
    rig.git.files_at[(BRANCH, STATUS)] = json.dumps(
        {"format": 1, "kind": "app", "feature": None}
    )
    with pytest.raises(BullError):
        rig.resume()
    assert not rig.wrote_anything()


def test_refuses_when_the_branch_has_no_status_file() -> None:
    rig = Rig()
    del rig.git.files_at[(BRANCH, STATUS)]
    with pytest.raises(BullError):
        rig.resume()
    assert not rig.wrote_anything()


# --- success -------------------------------------------------------------------------------


def test_marks_the_trunk_item_active() -> None:
    rig = Rig()
    rig.resume()
    assert ("set_state", (SLUG, ItemState.ACTIVE, None)) in rig.backlog.calls
    assert rig.backlog.backlog[0].state is ItemState.ACTIVE


def test_resumes_the_feature_at_the_branchs_stage_and_checkpoints() -> None:
    rig = Rig()
    rig.resume()
    assert ("resume_feature", (SLUG, Track(6, CHECKPOINTS))) in rig.store.calls
    assert [n for n, _ in rig.store.calls].count("resume_feature") == 1


def test_commits_the_resume_on_the_trunk() -> None:
    rig = Rig()
    rig.resume()
    assert rig.log[0] == (MESSAGE, "main")


def test_switches_to_the_feature_branch_and_merges_the_trunk_in() -> None:
    rig = Rig()
    rig.resume()
    assert rig.calls("switch") == [(rig.app.root, BRANCH)]
    assert rig.calls("merge") == [(rig.app.root, "main")]
    assert rig.git.branch == BRANCH


def test_the_steps_run_in_order_and_nothing_is_committed_on_the_branch_but_the_merge() -> (
    None
):
    rig = Rig()
    rig.resume()
    names = [n for n, _ in rig.git.calls if n in {"commit_all", "switch", "merge"}]
    assert names == ["commit_all", "switch", "merge", "commit_all"]
    assert rig.log == [(MESSAGE, "main"), (f"Merge main into {BRANCH}", BRANCH)]


def test_returns_the_branch_stage_and_no_conflicts() -> None:
    rig = Rig()
    assert rig.resume() == ResumeResult(SLUG, BRANCH, 6, ())


def test_a_feature_set_aside_at_stage_2_resumes_at_stage_2_with_no_checkpoints() -> (
    None
):
    rig = Rig(stage=2, checkpoints=())
    result = rig.resume()
    assert result == ResumeResult(SLUG, BRANCH, 2, ())
    assert ("resume_feature", (SLUG, Track(2, ()))) in rig.store.calls


def test_merges_the_bookkeeping_files_with_the_branch_as_ours_and_the_trunk_as_theirs() -> (
    None
):
    rig = Rig()
    rig.git.base_sha = "b" * 40
    for path in (STATUS, BACKLOG, MEMO):
        rig.git.files_at[("b" * 40, path)] = f"BASE {path}"
        if path == MEMO:
            rig.git.files_at[(BRANCH, path)] = f"OURS {path}"
        rig.git.files_at[("main", path)] = f"THEIRS {path}"
    rig.resume()
    merges = {args[0]: args for name, args in rig.book.calls if name == "merge"}
    assert set(merges) == {STATUS, BACKLOG, MEMO}
    for path, (_p, base, ours, theirs, _memo) in merges.items():
        assert (base, ours, theirs) == (
            f"BASE {path}",
            rig.git.files_at[(BRANCH, path)],
            f"THEIRS {path}",
        )


def test_writes_the_merged_bookkeeping_files_before_the_merge_commit() -> None:
    rig = Rig()
    rig.book.merged[MEMO] = MergedFile("MERGED MEMO\n", ())
    seen: list[str | None] = []
    original = rig.git.commit_all

    def spy(root, message):  # type: ignore[no-untyped-def]  # test spy
        seen.append(rig.files.texts.get(rig.app.root / MEMO))
        return original(root, message)

    rig.git.commit_all = spy  # type: ignore[method-assign]  # spy on the spy
    rig.resume()
    assert seen[-1] == "MERGED MEMO\n"


def test_git_conflicts_on_bookkeeping_paths_alone_are_not_conflicts() -> None:
    rig = Rig()
    rig.git.conflicts_for["main"] = [STATUS, BACKLOG, MEMO]
    result = rig.resume()
    assert result.conflicts == ()
    assert rig.log[-1] == (f"Merge main into {BRANCH}", BRANCH)


# --- conflicts -----------------------------------------------------------------------------


def test_other_conflicts_leave_the_merge_in_progress_and_are_listed() -> None:
    rig = Rig()
    rig.git.conflicts_for["main"] = ["src/x.py", "src/y.py"]
    result = rig.resume()
    assert result.slug == SLUG
    assert result.branch == BRANCH
    assert result.stage == 6
    assert set(result.conflicts) == {"src/x.py", "src/y.py"}
    assert not rig.calls("abort_merge")
    assert [m for m, _ in rig.log] == [MESSAGE]


def test_a_bookkeeping_conflict_is_listed_and_the_merge_left_in_progress() -> None:
    rig = Rig()
    conflict = f"{MEMO} § Behavior"
    rig.book.merged[MEMO] = MergedFile("<<<<", (conflict,))
    result = rig.resume()
    assert conflict in result.conflicts
    assert not rig.calls("abort_merge")
    assert all(not m.startswith("Merge") for m, _ in rig.log)


def test_a_bookkeeping_merge_error_aborts_the_merge_and_reraises() -> None:
    rig = Rig()
    rig.book.error = BullError("bookkeeping exploded")
    with pytest.raises(BullError, match="bookkeeping exploded"):
        rig.resume()
    assert rig.calls("abort_merge")


# --- damaged branch files ------------------------------------------------------------------


def test_refuses_when_the_branch_status_is_invalid_json() -> None:
    rig = Rig()
    rig.git.files_at[(BRANCH, STATUS)] = "{not json"
    with pytest.raises(BullError):
        rig.resume()
    assert not rig.wrote_anything()


def test_refuses_when_the_branch_backlog_is_invalid_json() -> None:
    rig = Rig()
    rig.git.files_at[(BRANCH, BACKLOG)] = "{not json"
    with pytest.raises(BullError):
        rig.resume()
    assert not rig.wrote_anything()


def test_refuses_when_the_branch_backlog_items_is_not_a_list() -> None:
    rig = Rig()
    rig.git.files_at[(BRANCH, BACKLOG)] = json.dumps({"format": 1, "items": {}})
    with pytest.raises(BullError):
        rig.resume()
    assert not rig.wrote_anything()


def test_refuses_when_a_branch_backlog_item_state_is_not_a_string() -> None:
    rig = Rig()
    item = {"slug": SLUG, "state": 5, "title": SLUG}
    rig.git.files_at[(BRANCH, BACKLOG)] = json.dumps({"format": 1, "items": [item]})
    with pytest.raises(BullError):
        rig.resume()
    assert not rig.wrote_anything()


@pytest.mark.parametrize(
    "track",
    [
        {"stage": "6", "checkpoints": []},
        {"stage": True, "checkpoints": []},
        {"stage": 6, "checkpoints": "setup"},
        {"stage": 6, "checkpoints": ["setup", 3]},
    ],
)
def test_refuses_a_malformed_feature_track_on_the_branch(
    track: dict[str, object],
) -> None:
    rig = Rig()
    feature = {"slug": SLUG, "applied_contracts": [], **track}
    rig.git.files_at[(BRANCH, STATUS)] = json.dumps(
        {"format": 1, "kind": "app", "feature": feature}
    )
    with pytest.raises(BullError) as e:
        rig.resume()
    assert "unreadable feature track" in refusal(e)
    assert not rig.wrote_anything()


def test_refuses_when_the_branch_backlog_has_no_item_for_the_slug() -> None:
    rig = Rig()
    item = {"slug": "other", "state": "active", "title": "other"}
    rig.git.files_at[(BRANCH, BACKLOG)] = json.dumps({"format": 1, "items": [item]})
    with pytest.raises(BullError):
        rig.resume()
    assert not rig.wrote_anything()


# --- out-of-range or accepted feature track on the branch ----------------------------------


@pytest.mark.parametrize(
    ("stage", "checkpoints", "fragments"),
    [
        (0, CHECKPOINTS, ("0", ".bull/status.json")),
        (7, CHECKPOINTS, ("7", ".bull/status.json")),
        (
            6,
            (*CHECKPOINTS, "not-a-checkpoint"),
            ("not-a-checkpoint", ".bull/status.json"),
        ),
        (6, (*CHECKPOINTS, "accepted"), ("bull queue fix",)),
    ],
    ids=["stage-0", "stage-7", "unknown-checkpoint", "accepted-checkpoint"],
)
def test_refuses_an_invalid_or_accepted_feature_track_before_any_change(
    stage: int, checkpoints: tuple[str, ...], fragments: tuple[str, ...]
) -> None:
    rig = Rig(stage=stage, checkpoints=checkpoints)
    with pytest.raises(BullError) as e:
        rig.resume()
    for fragment in fragments:
        assert fragment in refusal(e)
    assert rig.backlog.backlog[0].state is ItemState.ABANDONED
    assert not [c for c in rig.backlog.calls if c[0] == "set_state"]
    assert not [c for c in rig.store.calls if c[0] == "resume_feature"]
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


def resume_parked(branch_parked: object, trunk_text: str | None) -> dict[str, object]:
    rig = Rig()
    rig.git.base_sha = "b" * 40
    feature = json.loads(branch_status())["feature"]
    rig.git.files_at[(BRANCH, STATUS)] = json.dumps(
        {"format": 1, "kind": "app", "feature": feature, "parked": branch_parked}
    )
    if trunk_text is not None:
        rig.git.files_at[("main", STATUS)] = trunk_text
    rig.resume()
    written = rig.files.texts.get(rig.app.root / STATUS)
    assert written is not None
    return json.loads(written)  # type: ignore[no-any-return]  # test helper


def trunk_status(*parked: object) -> str:
    data: dict[str, object] = {"format": 1, "kind": "app", "feature": None}
    if parked:
        data["parked"] = parked[0]
    return json.dumps(data)


def test_resume_clears_the_branchs_stale_parked_when_the_trunk_has_none() -> None:
    data = resume_parked(PARKED_Y, trunk_status(None))
    assert data["parked"] is None


def test_resume_takes_the_trunks_parked_record_over_the_branchs() -> None:
    data = resume_parked(PARKED_Y, trunk_status(PARKED_X))
    assert data["parked"] == PARKED_X


def test_resume_takes_the_trunks_parked_record_when_the_branch_has_none() -> None:
    data = resume_parked(None, trunk_status(PARKED_X))
    assert data["parked"] == PARKED_X


def test_resume_reads_a_trunk_status_without_a_parked_field_as_null() -> None:
    data = resume_parked(PARKED_Y, trunk_status())
    assert data["parked"] is None


def test_resume_reads_a_missing_trunk_status_file_as_no_parked_feature() -> None:
    data = resume_parked(PARKED_Y, None)
    assert data["parked"] is None


def test_resume_keeps_the_other_status_fields_from_the_branch() -> None:
    data = resume_parked(PARKED_Y, trunk_status(PARKED_X))
    assert data["feature"] == json.loads(branch_status())["feature"]
    assert data["parked"] == PARKED_X


def test_resume_keeps_the_record_when_branch_and_trunk_have_the_same_parked() -> None:
    data = resume_parked(PARKED_X, trunk_status(PARKED_X))
    assert data["parked"] == PARKED_X


def test_resume_writes_a_merged_status_that_is_not_json_exactly_as_merged() -> None:
    merged = "<<<<<<< ours\nnot json\n=======\nalso not\n>>>>>>> theirs\n"
    rig = Rig()
    rig.git.base_sha = "b" * 40
    rig.git.files_at[("main", STATUS)] = trunk_status(PARKED_X)
    rig.book.merged[STATUS] = MergedFile(merged, ())
    rig.resume()
    assert rig.files.texts.get(rig.app.root / STATUS) == merged
