"""Tests for the gitrepo contract (`GitError` and the `Git` protocol)."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.gitrepo.Contracts import Git, GitError, PushedRef, Worktree

PROTOCOL_METHODS = [
    "is_repo",
    "toplevel",
    "init",
    "current_branch",
    "head",
    "is_clean",
    "branch_exists",
    "create_branch",
    "switch",
    "commit_all",
    "tag",
    "tags",
    "changed_paths",
    "show_file",
    "parents",
    "submodules",
    "active_hooks",
    "merge",
    "abort_merge",
    "merge_text",
    "fast_forward",
    "is_ancestor",
    "merge_base",
    "stage",
    "dirty_paths",
    "operation_in_progress",
    "stash_push",
    "find_stash",
    "stash_pop",
    "common_dir",
    "worktrees",
    "worktree_add",
    "worktree_remove",
    "remotes",
    "push_remote",
    "push",
]


def test_git_error_is_a_bull_error() -> None:
    assert issubclass(GitError, BullError)


def test_git_error_carries_message_and_fix() -> None:
    error = GitError("git tag x failed", "pick another name")
    assert error.message == "git tag x failed"
    assert error.fix == "pick another name"
    assert str(error) == "git tag x failed"


def test_git_error_can_be_caught_as_bull_error() -> None:
    try:
        raise GitError("boom")
    except BullError as e:
        assert e.message == "boom"
        assert e.fix == ""


def test_git_protocol_declares_every_operation() -> None:
    for name in PROTOCOL_METHODS:
        assert callable(getattr(Git, name)), name


def test_worktree_has_path_head_and_branch_fields() -> None:
    names = [f.name for f in dataclasses.fields(Worktree)]
    assert names == ["path", "head", "branch"]


def test_worktree_holds_its_values_and_allows_a_detached_branch() -> None:
    w = Worktree(Path("/x/wt"), "abc", None)
    assert (w.path, w.head, w.branch) == (Path("/x/wt"), "abc", None)
    assert Worktree(Path("/x"), None, "main").head is None


def test_worktree_is_frozen() -> None:
    w = Worktree(Path("/x/wt"), "abc", "main")
    with pytest.raises(dataclasses.FrozenInstanceError):
        w.branch = "other"  # type: ignore[misc]


def test_pushed_ref_has_ref_status_and_detail_fields() -> None:
    assert [f.name for f in dataclasses.fields(PushedRef)] == [
        "ref",
        "status",
        "detail",
    ]


def test_pushed_ref_holds_its_values() -> None:
    p = PushedRef("refs/heads/main", "rejected", "non-fast-forward")
    assert (p.ref, p.status, p.detail) == (
        "refs/heads/main",
        "rejected",
        "non-fast-forward",
    )


def test_pushed_ref_is_frozen() -> None:
    p = PushedRef("refs/heads/main", "new", "")
    with pytest.raises(dataclasses.FrozenInstanceError):
        p.status = "updated"  # type: ignore[misc]
