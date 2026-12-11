"""Tests for `bull.Modules.gitrepo.mocks` (the fake Git other modules' tests use)."""

from __future__ import annotations

from pathlib import Path

import pytest

from bull.Modules.gitrepo.Contracts import Git, GitError, PushedRef, Worktree
from bull.Modules.gitrepo.mocks import SAMPLE_SHA, MockGit

ROOT = Path("/tmp/apps/tally")


def test_mock_git_satisfies_the_protocol() -> None:
    git: Git = MockGit()
    assert git.is_repo(ROOT) is True


def test_mock_starts_on_main_with_a_sample_head_and_is_clean() -> None:
    git = MockGit()
    assert git.current_branch(ROOT) == "main"
    assert git.head(ROOT) == SAMPLE_SHA
    assert git.is_clean(ROOT) is True
    assert git.branch_exists(ROOT, "main") is True


def test_mock_head_of_unknown_ref_is_none() -> None:
    assert MockGit().head(ROOT, "nope") is None


def test_mock_is_clean_follows_the_clean_attribute() -> None:
    git = MockGit()
    git.clean = False
    assert git.is_clean(ROOT) is False


def test_mock_toplevel_returns_the_path() -> None:
    assert MockGit().toplevel(ROOT) == ROOT


def test_mock_init_sets_branch() -> None:
    git = MockGit()
    git.init(ROOT, "trunk")
    assert git.current_branch(ROOT) == "trunk"
    assert git.branch_exists(ROOT, "trunk") is True


def test_mock_create_branch_switches_by_default() -> None:
    git = MockGit()
    git.create_branch(ROOT, "feature", "main")
    assert git.branch_exists(ROOT, "feature") is True
    assert git.current_branch(ROOT) == "feature"
    assert git.head(ROOT, "feature") == SAMPLE_SHA


def test_mock_create_branch_without_switch_stays_put() -> None:
    git = MockGit()
    git.create_branch(ROOT, "feature", "main", switch=False)
    assert git.branch_exists(ROOT, "feature") is True
    assert git.current_branch(ROOT) == "main"


def test_mock_switch_changes_current_branch() -> None:
    git = MockGit()
    git.create_branch(ROOT, "other", "main", switch=False)
    git.switch(ROOT, "other")
    assert git.current_branch(ROOT) == "other"


def test_mock_commit_all_returns_distinct_shas_and_moves_head() -> None:
    git = MockGit()
    first = git.commit_all(ROOT, "one")
    second = git.commit_all(ROOT, "two")
    assert first is not None and second is not None
    assert first != second
    assert git.head(ROOT) == second
    assert len(second) == 40


def test_mock_tag_is_recorded_and_tags_are_sorted_and_filtered() -> None:
    git = MockGit()
    git.tag(ROOT, "module/a")
    git.tag(ROOT, "module/b")
    assert git.tags(ROOT, "module/*") == ["module/a", "module/b"]
    assert git.tags(ROOT) == sorted(git.tags(ROOT))
    assert "setup" in git.tags(ROOT)


def test_mock_changed_paths_returns_sorted_configured_paths() -> None:
    git = MockGit()
    git.changed = ["b.txt", "a.txt"]
    assert git.changed_paths(ROOT, "x", "y") == ["a.txt", "b.txt"]


def test_mock_show_file_returns_configured_content_or_none() -> None:
    git = MockGit()
    git.files_at[("HEAD", "a.txt")] = "hello"
    assert git.show_file(ROOT, "HEAD", "a.txt") == "hello"
    assert git.show_file(ROOT, "HEAD", "missing.txt") is None


def test_mock_parents_submodules_and_hooks_have_benign_defaults() -> None:
    git = MockGit()
    assert git.parents(ROOT, "HEAD") == [SAMPLE_SHA]
    assert git.submodules(ROOT) == []
    assert git.active_hooks(ROOT) == []


def test_mock_records_calls_in_order() -> None:
    git = MockGit()
    git.is_clean(ROOT)
    git.commit_all(ROOT, "msg")
    assert [name for name, _ in git.calls] == ["is_clean", "commit_all"]
    assert git.calls[1][1] == (ROOT, "msg")


def test_mock_tag_on_existing_name_raises_git_error_naming_it() -> None:
    git = MockGit()
    git.tag(ROOT, "dupe-tag")
    with pytest.raises(GitError) as info:
        git.tag(ROOT, "dupe-tag")
    assert "dupe-tag" in str(info.value)


def test_mock_switch_to_unknown_branch_raises_git_error() -> None:
    git = MockGit()
    with pytest.raises(GitError):
        git.switch(ROOT, "ghost")
    assert git.current_branch(ROOT) == "main"


def test_mock_create_branch_with_existing_name_raises_git_error() -> None:
    git = MockGit()
    with pytest.raises(GitError):
        git.create_branch(ROOT, "main", "main")


def test_mock_tag_resolves_to_the_sha_of_its_ref() -> None:
    git = MockGit()
    sha = git.commit_all(ROOT, "one")
    git.commit_all(ROOT, "two")
    git.tag(ROOT, "v1", sha or "")
    assert git.head(ROOT, "v1") == sha
    git.tag(ROOT, "v2")
    assert git.head(ROOT, "v2") == git.head(ROOT)


# --- feature merge-queue-and-night-run


def test_mock_merge_returns_sorted_conflicts_and_records_the_call() -> None:
    git = MockGit()
    assert git.merge(ROOT, "feature/x/main") == []
    git.merge_conflicts = ["b.txt", "a.txt"]
    assert git.merge(ROOT, "feature/x/main") == ["a.txt", "b.txt"]
    assert ("merge", (ROOT, "feature/x/main")) in git.calls


def test_mock_merge_raises_the_configured_error() -> None:
    git = MockGit()
    git.merge_error = GitError("already merged")
    with pytest.raises(GitError):
        git.merge(ROOT, "side")


def test_mock_abort_merge_is_recorded() -> None:
    git = MockGit()
    git.abort_merge(ROOT)
    assert ("abort_merge", (ROOT,)) in git.calls


def test_mock_merge_text_uses_the_configured_answer() -> None:
    git = MockGit()
    git.merged_text = ("<<<<<<<\n", False)
    assert git.merge_text(ROOT, "b", "o", "t") == ("<<<<<<<\n", False)


def test_mock_merge_text_defaults_to_the_changed_side_and_is_clean() -> None:
    git = MockGit()
    assert git.merge_text(ROOT, "b", "b", "t") == ("t", True)
    assert git.merge_text(ROOT, "b", "o", "b") == ("o", True)


def test_mock_fast_forward_moves_the_branch_head() -> None:
    git = MockGit()
    git.create_branch(ROOT, "side", "main", switch=False)
    sha = git.commit_all(ROOT, "work")
    git.heads["side"] = sha or ""
    git.fast_forward(ROOT, "main", "side")
    assert git.head(ROOT, "main") == sha
    assert ("fast_forward", (ROOT, "main", "side")) in git.calls


def test_mock_fast_forward_raises_the_configured_error() -> None:
    git = MockGit()
    git.fast_forward_error = GitError("not a fast-forward")
    with pytest.raises(GitError):
        git.fast_forward(ROOT, "main", "side")
    assert git.head(ROOT, "main") == SAMPLE_SHA


def test_mock_is_ancestor_follows_the_ancestor_attribute() -> None:
    git = MockGit()
    assert git.is_ancestor(ROOT, "a", "b") is True
    git.ancestor = False
    assert git.is_ancestor(ROOT, "a", "b") is False


def test_mock_merge_base_follows_base_sha() -> None:
    git = MockGit()
    assert git.merge_base(ROOT, "a", "b") == SAMPLE_SHA
    git.base_sha = None
    assert git.merge_base(ROOT, "a", "b") is None


def test_mock_stage_records_the_call() -> None:
    git = MockGit()
    git.stage(ROOT, ["docs/a.md", "b.txt"])
    assert [name for name, _ in git.calls] == ["stage"]
    args = git.calls[0][1]
    assert args[0] == ROOT
    assert list(args[1]) == ["docs/a.md", "b.txt"]  # type: ignore[call-overload]


def test_mock_stage_with_an_empty_list_does_not_raise() -> None:
    MockGit().stage(ROOT, [])


def test_mock_dirty_paths_returns_the_sorted_dirty_list() -> None:
    git = MockGit()
    git.dirty = ["b/two.txt", "a/one.txt"]
    assert git.dirty_paths(ROOT) == ["a/one.txt", "b/two.txt"]


def test_mock_dirty_paths_can_be_empty() -> None:
    git = MockGit()
    git.dirty = []
    assert git.dirty_paths(ROOT) == []


def test_mock_dirty_paths_has_a_default_answer_and_records_the_call() -> None:
    git = MockGit()
    paths = git.dirty_paths(ROOT)
    assert paths == sorted(paths)
    assert [name for name, _ in git.calls] == ["dirty_paths"]
    assert git.calls[0][1] == (ROOT,)


# --- feature park-and-unpark


def test_mock_operation_in_progress_follows_the_operation_field() -> None:
    git = MockGit()
    assert git.operation_in_progress(ROOT) is None
    git.operation = "rebase"
    assert git.operation_in_progress(ROOT) == "rebase"
    assert [name for name, _ in git.calls] == [
        "operation_in_progress",
        "operation_in_progress",
    ]
    assert git.calls[0][1] == (ROOT,)


def test_mock_stash_push_records_the_call_and_adds_the_entry_when_made() -> None:
    git = MockGit()
    git.stashes = []
    assert git.stash_push(ROOT, "bull park x") is True
    assert git.stashes == ["bull park x"]
    assert git.calls == [("stash_push", (ROOT, "bull park x"))]


def test_mock_stash_push_returns_false_and_adds_nothing_when_not_made() -> None:
    git = MockGit()
    git.stashes = []
    git.stash_made = False
    assert git.stash_push(ROOT, "bull park x") is False
    assert git.stashes == []


def test_mock_find_stash_returns_the_ref_of_an_exact_message() -> None:
    git = MockGit()
    git.stashes = ["other", "bull park x"]
    assert git.find_stash(ROOT, "bull park x") == "stash@{1}"
    assert git.calls == [("find_stash", (ROOT, "bull park x"))]


def test_mock_find_stash_returns_none_when_absent() -> None:
    git = MockGit()
    git.stashes = ["bull park x"]
    assert git.find_stash(ROOT, "bull park") is None


def test_mock_stash_pop_records_the_call() -> None:
    git = MockGit()
    git.stash_pop(ROOT, "stash@{0}")
    assert git.calls == [("stash_pop", (ROOT, "stash@{0}"))]


def test_mock_stash_pop_raises_the_configured_error() -> None:
    git = MockGit()
    git.stash_pop_error = GitError("does not apply")
    with pytest.raises(GitError, match="does not apply"):
        git.stash_pop(ROOT, "stash@{0}")


# --- feature night-run


def test_mock_common_dir_answers_git_dir_and_records_the_call() -> None:
    git = MockGit()
    assert git.common_dir(ROOT) == git.git_dir
    assert git.calls == [("common_dir", (ROOT,))]


def test_mock_worktrees_lists_the_main_folder_first() -> None:
    git = MockGit()
    listed = git.worktrees(ROOT)
    assert listed == git.worktree_list
    assert listed[0].branch == "main"
    assert git.calls == [("worktrees", (ROOT,))]


def test_mock_worktrees_returns_a_copy() -> None:
    git = MockGit()
    git.worktrees(ROOT).clear()
    assert len(git.worktrees(ROOT)) == 2


def test_mock_worktree_add_adds_a_detached_worktree_at_start() -> None:
    git = MockGit()
    path = Path("/tmp/night/new")
    git.worktree_add(ROOT, path, "main")
    assert git.calls == [("worktree_add", (ROOT, path, "main"))]
    assert git.worktrees(ROOT)[-1] == Worktree(path, SAMPLE_SHA, None)


def test_mock_worktree_remove_drops_the_worktree() -> None:
    git = MockGit()
    path = git.worktree_list[1].path
    git.worktree_remove(ROOT, path)
    assert [w.path for w in git.worktrees(ROOT)] == [git.worktree_list[0].path]
    assert git.calls[0] == ("worktree_remove", (ROOT, path))


def test_mock_worktree_remove_of_an_unknown_path_changes_nothing() -> None:
    git = MockGit()
    git.worktree_remove(ROOT, Path("/nowhere"))
    assert len(git.worktree_list) == 2


def test_mock_worktree_methods_raise_the_configured_error() -> None:
    git = MockGit()
    git.worktree_error = GitError("has changes")
    with pytest.raises(GitError, match="has changes"):
        git.worktree_add(ROOT, Path("/x"), "main")
    with pytest.raises(GitError, match="has changes"):
        git.worktree_remove(ROOT, git.worktree_list[1].path)
    assert len(git.worktree_list) == 2


# --- feature push-after-merge


def test_mock_remotes_are_sorted_and_recorded() -> None:
    git = MockGit()
    git.remote_names = ["upstream", "backup", "origin"]
    assert git.remotes(ROOT) == ["backup", "origin", "upstream"]
    assert git.calls == [("remotes", (ROOT,))]


def test_mock_push_remote_prefers_the_branchs_configured_remote() -> None:
    git = MockGit()
    git.upstream["main"] = "upstream"
    assert git.push_remote(ROOT, "main") == "upstream"
    assert git.calls == [("push_remote", (ROOT, "main"))]


def test_mock_push_remote_falls_back_to_origin() -> None:
    git = MockGit()
    assert git.push_remote(ROOT, "main") == "origin"


def test_mock_push_remote_uses_a_configured_remote_that_is_not_listed() -> None:
    git = MockGit()
    git.upstream["main"] = "gone"
    assert git.push_remote(ROOT, "main") == "gone"


def test_mock_push_remote_uses_a_configured_url_as_it_is() -> None:
    git = MockGit()
    git.upstream["main"] = "https://example.com/r.git"
    assert git.push_remote(ROOT, "main") == "https://example.com/r.git"


def test_mock_push_remote_dot_falls_back_to_origin() -> None:
    git = MockGit()
    git.upstream["main"] = "."
    assert git.push_remote(ROOT, "main") == "origin"
    git.remote_names = []
    assert git.push_remote(ROOT, "main") is None


def test_mock_push_remote_is_none_without_origin_or_upstream() -> None:
    git = MockGit()
    git.remote_names = ["backup"]
    assert git.push_remote(ROOT, "main") is None
    git.remote_names = []
    assert git.push_remote(ROOT, "main") is None


def test_mock_push_reports_every_ref_updated_by_default() -> None:
    git = MockGit()
    refs = ["refs/heads/main", "refs/tags/feature/x/accepted"]
    assert git.push(ROOT, "origin", refs, 30.0) == [
        PushedRef("refs/heads/main", "updated", ""),
        PushedRef("refs/tags/feature/x/accepted", "updated", ""),
    ]
    assert git.calls == [("push", (ROOT, "origin", refs, 30.0))]


def test_mock_push_returns_the_configured_results() -> None:
    git = MockGit()
    git.pushed = [PushedRef("refs/heads/main", "rejected", "non-fast-forward")]
    assert git.push(ROOT, "origin", ["refs/heads/main"], 5.0) == git.pushed


def test_mock_push_with_no_refs_is_empty() -> None:
    git = MockGit()
    git.pushed = [PushedRef("refs/heads/main", "new", "")]
    assert git.push(ROOT, "origin", [], 5.0) == []


def test_mock_push_raises_the_configured_error() -> None:
    git = MockGit()
    git.push_error = GitError("push to origin timed out after 5s")
    with pytest.raises(GitError, match="timed out"):
        git.push(ROOT, "origin", ["refs/heads/main"], 5.0)
