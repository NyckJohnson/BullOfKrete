"""Tests for `bull.Modules.features.park`: park and unpark the active feature.

Construction (spec): `LiveFeatureParker(app, git, files, refs, store)`. Refusals are
`BullError`s raised before any change.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest

from bull.Modules.features.Contracts import ParkResult
from bull.Modules.features.park import LiveFeatureParker
from bull.Modules.foundation.Contracts import BullError
from bull.Modules.foundation.mocks import MockFiles, sample_layout
from bull.Modules.gitrepo.Contracts import GitError
from bull.Modules.gitrepo.mocks import MockGit
from bull.Modules.status.Contracts import (
    ActiveFeature,
    Parked,
    Status,
    StatusError,
    Track,
    Tweak,
    TweakRound,
)
from bull.Modules.status.mocks import MockRefs, MockStatusStore, sample_status

LAYOUT = sample_layout()
ROOT = LAYOUT.root
STATUS_PATH = ".bull/status.json"
SLUG = "dark-mode"
BRANCH = "feature/dark-mode/module/Counter"
LABEL = "bull park dark-mode"
CHECKPOINTS = ("outline-approved", "setup", "skeleton")
FEATURE = ActiveFeature(SLUG, Track(5, CHECKPOINTS), ("Counter",), True)


class Rig:
    def __init__(self) -> None:
        self.log: list[str] = []
        rig = self

        class LogGit(MockGit):
            def stash_push(self, root: Any, message: str) -> bool:
                rig.log.append("stash_push")
                return super().stash_push(root, message)

            def switch(self, root: Any, name: str) -> None:
                rig.log.append(f"switch {name}")
                super().switch(root, name)

            def commit_all(self, root: Any, message: str) -> str | None:
                rig.log.append(f"commit {message}")
                return super().commit_all(root, message)

            def stash_pop(self, root: Any, ref: str) -> None:
                rig.log.append(f"stash_pop {ref}")
                super().stash_pop(root, ref)

        class LogStore(MockStatusStore):
            def park_feature(self, feature: Any, branch: str, stash: Any) -> Status:
                rig.log.append("park_feature")
                return super().park_feature(feature, branch, stash)

            def unpark_feature(self) -> Status:
                rig.log.append("unpark_feature")
                return super().unpark_feature()

        self.git = LogGit()
        self.store = LogStore(sample_status())
        self.files = MockFiles()
        self.refs = MockRefs()
        self.parker = LiveFeatureParker(
            LAYOUT, self.git, self.files, self.refs, self.store
        )

    def writes(self) -> list[tuple[str, tuple[object, ...]]]:
        return [c for c in self.store.calls if c[0] != "load"]

    def names(self) -> list[str]:
        return [c[0] for c in self.git.calls]


def _park_rig() -> Rig:
    rig = Rig()
    rig.git.branch = BRANCH
    rig.git.branches.add(BRANCH)
    rig.store.status = replace(sample_status(), feature=FEATURE)
    rig.git.files_at[("main", STATUS_PATH)] = json.dumps(
        {"feature": {"slug": SLUG}, "parked": None}
    )
    return rig


def _unpark_rig(stash: str | None = LABEL) -> Rig:
    rig = Rig()
    rig.git.branches.add(BRANCH)
    rig.store.status = replace(sample_status(), parked=Parked(FEATURE, BRANCH, stash))
    return rig


def _assert_untouched(rig: Rig) -> None:
    assert rig.log == []
    assert rig.writes() == []


# ---- park refusals -------------------------------------------------------------------


def test_park_refuses_when_no_feature_is_active() -> None:
    rig = _park_rig()
    rig.store.status = sample_status()
    with pytest.raises(BullError, match="no feature is active"):
        rig.parker.park()
    _assert_untouched(rig)


def test_park_no_feature_message_names_the_parked_feature() -> None:
    rig = _park_rig()
    rig.store.status = replace(sample_status(), parked=Parked(FEATURE, BRANCH, LABEL))
    with pytest.raises(
        BullError, match=r"no feature is active \(dark-mode is parked\)"
    ):
        rig.parker.park()
    _assert_untouched(rig)


def test_park_no_feature_message_is_plain_when_nothing_is_parked() -> None:
    rig = _park_rig()
    rig.store.status = sample_status()
    with pytest.raises(BullError) as e:
        rig.parker.park()
    assert "no feature is active" in e.value.message
    assert "parked" not in e.value.message
    _assert_untouched(rig)


def test_park_refuses_on_a_detached_head() -> None:
    rig = _park_rig()
    rig.git.branch = None
    with pytest.raises(BullError, match="check out a branch first"):
        rig.parker.park()
    _assert_untouched(rig)


@pytest.mark.parametrize("operation", ["merge", "rebase"])
def test_park_refuses_while_an_operation_is_in_progress(operation: str) -> None:
    rig = _park_rig()
    rig.git.operation = operation
    with pytest.raises(BullError) as e:
        rig.parker.park()
    assert f"a {operation} is in progress" in e.value.message
    assert "finish or abort it first" in e.value.message + e.value.fix
    _assert_untouched(rig)


def test_park_refuses_while_tweak_rounds_are_open() -> None:
    rig = _park_rig()
    tweak = Tweak("a" * 40, "app", (TweakRound("a" * 40, "bold"),))
    rig.store.status = replace(rig.store.status, tweak=tweak)
    with pytest.raises(BullError, match="accept or discard the tweak first"):
        rig.parker.park()
    _assert_untouched(rig)


def test_park_refuses_on_a_dirty_trunk() -> None:
    rig = _park_rig()
    rig.git.branch = "main"
    rig.git.clean = False
    with pytest.raises(BullError, match="commit first"):
        rig.parker.park()
    _assert_untouched(rig)


def test_park_refuses_when_the_trunk_already_has_a_parked_feature() -> None:
    rig = _park_rig()
    rig.git.files_at[("main", STATUS_PATH)] = json.dumps(
        {"feature": {"slug": SLUG}, "parked": {"slug": "big-font", "branch": "x"}}
    )
    with pytest.raises(BullError, match="big-font is already parked"):
        rig.parker.park()
    _assert_untouched(rig)
    assert ("show_file", (ROOT, "main", STATUS_PATH)) in rig.git.calls


@pytest.mark.parametrize(
    "trunk_text",
    [
        json.dumps({"feature": None, "parked": None}),
        json.dumps({"feature": {"slug": "other"}, "parked": None}),
        "not json",
        None,
    ],
    ids=["no feature", "other feature", "unreadable", "missing file"],
)
def test_park_refuses_when_the_trunk_status_does_not_show_the_slug_active(
    trunk_text: str | None,
) -> None:
    rig = _park_rig()
    if trunk_text is None:
        del rig.git.files_at[("main", STATUS_PATH)]
    else:
        rig.git.files_at[("main", STATUS_PATH)] = trunk_text
    with pytest.raises(BullError, match=f"doesn't show {SLUG} active"):
        rig.parker.park()
    _assert_untouched(rig)


# ---- park success --------------------------------------------------------------------


def test_park_stashes_switches_records_and_commits_in_order() -> None:
    rig = _park_rig()
    result = rig.parker.park()
    assert result == ParkResult(SLUG, BRANCH, 5, LABEL)
    assert rig.log == [
        "stash_push",
        "switch main",
        "park_feature",
        f"commit chore: park feature {SLUG}",
    ]
    assert ("stash_push", (ROOT, LABEL)) in rig.git.calls
    assert rig.writes() == [("park_feature", (FEATURE, BRANCH, LABEL))]
    assert rig.git.branch == "main"
    assert "merge" not in rig.names()


def test_park_records_no_stash_when_nothing_was_stashed() -> None:
    rig = _park_rig()
    rig.git.stash_made = False
    result = rig.parker.park()
    assert result == ParkResult(SLUG, BRANCH, 5, None)
    assert rig.writes() == [("park_feature", (FEATURE, BRANCH, None))]


def test_park_does_not_switch_when_already_on_the_trunk() -> None:
    rig = _park_rig()
    rig.git.branch = "main"
    result = rig.parker.park()
    assert result.branch == "main"
    assert not [x for x in rig.log if x.startswith("switch")]
    assert rig.log[0] == "stash_push"
    assert rig.log[-1] == f"commit chore: park feature {SLUG}"


def test_park_takes_the_feature_from_the_current_branch_status() -> None:
    rig = _park_rig()
    other = ActiveFeature(SLUG, Track(6, (*CHECKPOINTS, "ui-approved")), ())
    rig.store.status = replace(rig.store.status, feature=other)
    result = rig.parker.park()
    assert result.stage == 6
    assert rig.writes() == [("park_feature", (other, BRANCH, LABEL))]


def test_park_leaves_the_feature_branch_alone() -> None:
    rig = _park_rig()
    rig.parker.park()
    assert BRANCH in rig.git.branches
    names = rig.names()
    assert "create_branch" not in names
    assert "fast_forward" not in names


def test_park_error_after_the_stash_names_the_stash() -> None:
    rig = _park_rig()
    rig.store.error = StatusError("a tweak is open", "do the fix")
    with pytest.raises(BullError) as e:
        rig.parker.park()
    assert f"your uncommitted work is in the stash `{LABEL}`" in e.value.message
    assert "a tweak is open" in e.value.message
    assert e.value.fix == "do the fix"


def test_park_commit_error_after_the_stash_names_the_stash() -> None:
    rig = _park_rig()

    def boom(root: Any, message: str) -> str | None:
        raise GitError("commit failed", "the commit fix")

    rig.git.commit_all = boom  # type: ignore[method-assign]
    with pytest.raises(BullError) as e:
        rig.parker.park()
    assert e.value.fix == "the commit fix"
    assert f"your uncommitted work is in the stash `{LABEL}`" in e.value.message


def test_park_non_bull_error_after_the_stash_names_the_stash() -> None:
    rig = _park_rig()

    def boom(feature: Any, branch: str, stash: Any) -> Status:
        raise OSError("disk full")

    rig.store.park_feature = boom  # type: ignore[method-assign]
    with pytest.raises(BullError) as e:
        rig.parker.park()
    assert f"your uncommitted work is in the stash `{LABEL}`" in e.value.message
    assert "disk full" in e.value.message


def test_park_error_with_nothing_stashed_is_reraised_unchanged() -> None:
    rig = _park_rig()
    rig.git.stash_made = False
    error = StatusError("a tweak is open", "do the fix")
    rig.store.error = error
    with pytest.raises(BullError) as e:
        rig.parker.park()
    assert e.value is error
    assert "stash" not in e.value.message


# ---- unpark refusals -----------------------------------------------------------------


def test_unpark_refuses_off_the_trunk() -> None:
    rig = _unpark_rig()
    rig.git.branch = BRANCH
    with pytest.raises(BullError, match="switch to main"):
        rig.parker.unpark()
    _assert_untouched(rig)


def _trunk_status(rig: Rig, text: str) -> None:
    rig.git.files_at[("main", STATUS_PATH)] = text


def _trunk_active(slug: str = "big-font") -> str:
    return json.dumps({"feature": {"slug": slug}, "parked": {"slug": SLUG}})


def test_unpark_off_the_trunk_with_a_feature_active_on_the_trunk_says_accept() -> None:
    rig = _unpark_rig()
    rig.git.branch = BRANCH
    _trunk_status(rig, _trunk_active())
    with pytest.raises(BullError) as e:
        rig.parker.unpark()
    assert "accept or abandon big-font first" in e.value.message
    assert "switch to" not in e.value.message
    assert ("show_file", (ROOT, "main", STATUS_PATH)) in rig.git.calls
    _assert_untouched(rig)


def test_unpark_off_the_trunk_with_no_feature_on_the_trunk_says_switch() -> None:
    rig = _unpark_rig()
    rig.git.branch = BRANCH
    _trunk_status(rig, json.dumps({"feature": None, "parked": {"slug": SLUG}}))
    with pytest.raises(BullError, match="switch to main"):
        rig.parker.unpark()
    _assert_untouched(rig)


def test_unpark_off_the_trunk_with_unreadable_trunk_status_says_switch() -> None:
    rig = _unpark_rig()
    rig.git.branch = BRANCH
    _trunk_status(rig, "not json")
    with pytest.raises(BullError, match="switch to main"):
        rig.parker.unpark()
    _assert_untouched(rig)


def test_unpark_dirty_trunk_with_a_feature_active_says_accept_first() -> None:
    rig = _unpark_rig()
    rig.git.clean = False
    _trunk_status(rig, _trunk_active())
    with pytest.raises(BullError, match="accept or abandon big-font first"):
        rig.parker.unpark()
    _assert_untouched(rig)


def test_unpark_refuses_a_dirty_tree() -> None:
    rig = _unpark_rig()
    rig.git.clean = False
    with pytest.raises(BullError, match="commit first"):
        rig.parker.unpark()
    _assert_untouched(rig)


def test_unpark_refuses_when_nothing_is_parked() -> None:
    rig = _unpark_rig()
    rig.store.status = sample_status()
    with pytest.raises(BullError, match="no feature is parked"):
        rig.parker.unpark()
    _assert_untouched(rig)


def test_unpark_refuses_while_a_feature_is_active() -> None:
    rig = _unpark_rig()
    active = ActiveFeature("big-font", Track(2, ("outline-approved",)), ())
    rig.store.status = replace(rig.store.status, feature=active)
    with pytest.raises(BullError, match="accept or abandon big-font first"):
        rig.parker.unpark()
    _assert_untouched(rig)


def test_unpark_refuses_when_the_recorded_branch_is_missing() -> None:
    rig = _unpark_rig()
    rig.git.branches.discard(BRANCH)
    with pytest.raises(BullError, match=f"branch {BRANCH} is missing"):
        rig.parker.unpark()
    _assert_untouched(rig)


def test_unpark_refuses_when_the_stash_is_missing_and_names_no_stash() -> None:
    rig = _unpark_rig()
    rig.git.stashes = ["WIP on main: 3f9c2a1 docs"]
    with pytest.raises(BullError) as e:
        rig.parker.unpark()
    assert f"the stash `{LABEL}` is missing" in e.value.message
    assert "--no-stash" in e.value.fix
    _assert_untouched(rig)


def test_unpark_without_stash_neither_looks_up_nor_pops_the_stash() -> None:
    rig = _unpark_rig()
    rig.git.stashes = []
    result = rig.parker.unpark(without_stash=True)
    assert result == ParkResult(SLUG, BRANCH, 5, None)
    assert "find_stash" not in rig.names()
    assert "stash_pop" not in rig.names()
    assert rig.git.branch == BRANCH


def test_unpark_of_a_feature_with_nothing_stashed_pops_nothing() -> None:
    rig = _unpark_rig(stash=None)
    result = rig.parker.unpark()
    assert result == ParkResult(SLUG, BRANCH, 5, None)
    assert "stash_pop" not in rig.names()
    assert rig.git.branch == BRANCH


# ---- unpark success ------------------------------------------------------------------


def test_unpark_moves_the_track_commits_switches_and_pops_in_order() -> None:
    rig = _unpark_rig()
    result = rig.parker.unpark()
    assert result == ParkResult(SLUG, BRANCH, 5, LABEL)
    assert rig.log == [
        "unpark_feature",
        f"commit chore: unpark feature {SLUG}",
        f"switch {BRANCH}",
        "stash_pop stash@{0}",
    ]
    assert rig.store.status.feature == FEATURE
    assert rig.store.status.parked is None


def test_unpark_pops_the_stash_found_by_its_label() -> None:
    rig = _unpark_rig()
    rig.git.stashes = ["WIP on main: 3f9c2a1 docs", LABEL]
    rig.parker.unpark()
    assert ("find_stash", (ROOT, LABEL)) in rig.git.calls
    assert rig.log[-1] == "stash_pop stash@{1}"


def test_unpark_never_merges_the_trunk_in() -> None:
    rig = _unpark_rig()
    rig.parker.unpark()
    names = rig.names()
    assert "merge" not in names
    assert "merge_text" not in names


def test_unpark_pop_failure_keeps_the_stash_and_the_unpark() -> None:
    rig = _unpark_rig()
    rig.git.stash_pop_error = GitError("conflict in board.fx")
    with pytest.raises(BullError) as e:
        rig.parker.unpark()
    assert f"the stash `{LABEL}` didn't apply" in e.value.message
    assert "conflict in board.fx" in e.value.message
    assert "git stash apply" in e.value.fix
    assert "git stash drop" in e.value.fix
    assert rig.log == [
        "unpark_feature",
        f"commit chore: unpark feature {SLUG}",
        f"switch {BRANCH}",
        "stash_pop stash@{0}",
    ]
    assert rig.git.branch == BRANCH
    assert LABEL in rig.git.stashes
