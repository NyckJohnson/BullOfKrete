"""Tests for `bull.Modules.gitrepo.git` against real git in temporary repos."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from bull.Modules.foundation.Contracts import RunResult
from bull.Modules.foundation.mocks import MockRunner
from bull.Modules.foundation.runner import LiveRunner
from bull.Modules.gitrepo.Contracts import GitError, PushedRef, Worktree
from bull.Modules.gitrepo.git import LiveGit


@pytest.fixture(autouse=True)
def isolated_git_env(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Test")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "test@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Test")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "test@example.com")
    yield


def sh(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


def write(root: Path, name: str, text: str = "x\n") -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def git() -> LiveGit:
    return LiveGit(LiveRunner())


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repo on `main` with one commit containing a.txt."""
    root = tmp_path / "repo"
    root.mkdir()
    sh(root, "init", "-b", "main")
    sh(root, "config", "user.name", "Test")
    sh(root, "config", "user.email", "test@example.com")
    write(root, "a.txt", "one\n")
    sh(root, "add", "-A")
    sh(root, "commit", "-m", "first")
    return root


# --- is_repo, toplevel, init


def test_is_repo_true_inside_a_repo(git: LiveGit, repo: Path) -> None:
    assert git.is_repo(repo) is True


def test_is_repo_true_in_a_subfolder(git: LiveGit, repo: Path) -> None:
    (repo / "sub").mkdir()
    assert git.is_repo(repo / "sub") is True


def test_is_repo_false_outside_a_repo(git: LiveGit, tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    assert git.is_repo(plain) is False


def test_toplevel_of_a_subfolder_is_the_repo_root(git: LiveGit, repo: Path) -> None:
    (repo / "sub").mkdir()
    top = git.toplevel(repo / "sub")
    assert top is not None
    assert top.resolve() == repo.resolve()


def test_toplevel_outside_a_repo_is_none(git: LiveGit, tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    assert git.toplevel(plain) is None


def test_init_creates_a_repo_on_the_given_branch(git: LiveGit, tmp_path: Path) -> None:
    target = tmp_path / "fresh"
    target.mkdir()
    git.init(target, "trunk")
    assert git.is_repo(target) is True
    assert sh(target, "symbolic-ref", "--short", "HEAD") == "trunk"


# --- current_branch, head


def test_current_branch_names_the_branch(git: LiveGit, repo: Path) -> None:
    assert git.current_branch(repo) == "main"


def test_current_branch_is_none_when_head_is_detached(git: LiveGit, repo: Path) -> None:
    sh(repo, "checkout", "--detach")
    assert git.current_branch(repo) is None


def test_head_is_the_full_sha(git: LiveGit, repo: Path) -> None:
    sha = git.head(repo)
    assert sha == sh(repo, "rev-parse", "HEAD")
    assert sha is not None and len(sha) == 40


def test_head_of_a_named_ref(git: LiveGit, repo: Path) -> None:
    first = sh(repo, "rev-parse", "HEAD")
    sh(repo, "tag", "v1")
    write(repo, "b.txt")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-m", "second")
    assert git.head(repo, "v1") == first
    assert git.head(repo) != first


def test_head_of_unknown_ref_is_none(git: LiveGit, repo: Path) -> None:
    assert git.head(repo, "no-such-ref") is None


# --- is_clean


def test_is_clean_true_for_a_fresh_commit(git: LiveGit, repo: Path) -> None:
    assert git.is_clean(repo) is True


def test_is_clean_false_with_staged_changes(git: LiveGit, repo: Path) -> None:
    write(repo, "b.txt")
    sh(repo, "add", "b.txt")
    assert git.is_clean(repo) is False


def test_is_clean_false_with_unstaged_changes(git: LiveGit, repo: Path) -> None:
    write(repo, "a.txt", "changed\n")
    assert git.is_clean(repo) is False


def test_is_clean_false_with_untracked_files(git: LiveGit, repo: Path) -> None:
    write(repo, "new.txt")
    assert git.is_clean(repo) is False


def test_is_clean_ignores_ignored_files(git: LiveGit, repo: Path) -> None:
    write(repo, ".gitignore", "*.log\n")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-m", "ignore")
    write(repo, "debug.log")
    assert git.is_clean(repo) is True


# --- branches


def test_branch_exists_true_and_false(git: LiveGit, repo: Path) -> None:
    assert git.branch_exists(repo, "main") is True
    assert git.branch_exists(repo, "nope") is False


def test_create_branch_switches_by_default(git: LiveGit, repo: Path) -> None:
    git.create_branch(repo, "feature", "main")
    assert git.branch_exists(repo, "feature") is True
    assert git.current_branch(repo) == "feature"


def test_create_branch_without_switch_stays_on_current(
    git: LiveGit, repo: Path
) -> None:
    git.create_branch(repo, "feature", "main", switch=False)
    assert git.branch_exists(repo, "feature") is True
    assert git.current_branch(repo) == "main"


def test_create_branch_starts_at_the_given_ref(git: LiveGit, repo: Path) -> None:
    first = sh(repo, "rev-parse", "HEAD")
    write(repo, "b.txt")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-m", "second")
    git.create_branch(repo, "old", first, switch=False)
    assert git.head(repo, "old") == first


def test_create_branch_with_existing_name_raises(git: LiveGit, repo: Path) -> None:
    with pytest.raises(GitError):
        git.create_branch(repo, "main", "main")


def test_switch_changes_branch(git: LiveGit, repo: Path) -> None:
    git.create_branch(repo, "other", "main", switch=False)
    git.switch(repo, "other")
    assert git.current_branch(repo) == "other"


def test_switch_to_unknown_branch_raises(git: LiveGit, repo: Path) -> None:
    with pytest.raises(GitError):
        git.switch(repo, "ghost")


# --- commit_all


def test_commit_all_stages_everything_and_returns_the_new_sha(
    git: LiveGit, repo: Path
) -> None:
    write(repo, "a.txt", "modified\n")
    write(repo, "new/deep.txt")
    sha = git.commit_all(repo, "everything")
    assert sha == sh(repo, "rev-parse", "HEAD")
    assert sh(repo, "log", "-1", "--format=%s") == "everything"
    assert sh(repo, "status", "--porcelain") == ""
    assert git.show_file(repo, "HEAD", "new/deep.txt") == "x\n"


def test_commit_all_includes_deletions(git: LiveGit, repo: Path) -> None:
    (repo / "a.txt").unlink()
    assert git.commit_all(repo, "remove") is not None
    assert git.show_file(repo, "HEAD", "a.txt") is None


def test_commit_all_with_nothing_to_commit_is_none(git: LiveGit, repo: Path) -> None:
    before = sh(repo, "rev-parse", "HEAD")
    assert git.commit_all(repo, "empty") is None
    assert sh(repo, "rev-parse", "HEAD") == before


# --- tag, tags


def test_tag_creates_a_tag_at_head(git: LiveGit, repo: Path) -> None:
    git.tag(repo, "v1")
    assert sh(repo, "rev-parse", "v1^{commit}") == sh(repo, "rev-parse", "HEAD")


def test_tag_at_a_given_ref(git: LiveGit, repo: Path) -> None:
    first = sh(repo, "rev-parse", "HEAD")
    write(repo, "b.txt")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-m", "second")
    git.tag(repo, "old", first)
    assert sh(repo, "rev-parse", "old^{commit}") == first


def test_tag_with_existing_name_raises_git_error_naming_it(
    git: LiveGit, repo: Path
) -> None:
    git.tag(repo, "dupe-tag")
    with pytest.raises(GitError) as info:
        git.tag(repo, "dupe-tag")
    assert "dupe-tag" in str(info.value)


def test_tags_are_sorted(git: LiveGit, repo: Path) -> None:
    for name in ["zeta", "alpha", "module/b", "module/a"]:
        sh(repo, "tag", name)
    assert git.tags(repo) == ["alpha", "module/a", "module/b", "zeta"]


def test_tags_filtered_by_pattern(git: LiveGit, repo: Path) -> None:
    for name in ["module/b", "zeta", "module/a"]:
        sh(repo, "tag", name)
    assert git.tags(repo, "module/*") == ["module/a", "module/b"]


def test_tags_empty_when_none_match(git: LiveGit, repo: Path) -> None:
    assert git.tags(repo) == []
    sh(repo, "tag", "v1")
    assert git.tags(repo, "zzz*") == []


# --- changed_paths, show_file, parents


def test_changed_paths_are_sorted_names_between_commits(
    git: LiveGit, repo: Path
) -> None:
    first = sh(repo, "rev-parse", "HEAD")
    write(repo, "z.txt")
    write(repo, "dir/m.txt")
    write(repo, "a.txt", "changed\n")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-m", "second")
    second = sh(repo, "rev-parse", "HEAD")
    assert git.changed_paths(repo, first, second) == ["a.txt", "dir/m.txt", "z.txt"]


def test_changed_paths_empty_for_identical_commits(git: LiveGit, repo: Path) -> None:
    assert git.changed_paths(repo, "HEAD", "HEAD") == []


def test_changed_paths_with_unknown_ref_raises(git: LiveGit, repo: Path) -> None:
    with pytest.raises(GitError):
        git.changed_paths(repo, "HEAD", "no-such-ref")


def test_show_file_returns_content_at_ref(git: LiveGit, repo: Path) -> None:
    first = sh(repo, "rev-parse", "HEAD")
    write(repo, "a.txt", "two\n")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-m", "second")
    assert git.show_file(repo, first, "a.txt") == "one\n"
    assert git.show_file(repo, "HEAD", "a.txt") == "two\n"


def test_show_file_missing_path_is_none(git: LiveGit, repo: Path) -> None:
    assert git.show_file(repo, "HEAD", "missing.txt") is None


def test_show_file_with_unknown_ref_raises_git_error(git: LiveGit, repo: Path) -> None:
    with pytest.raises(GitError):
        git.show_file(repo, "no-such-ref", "a.txt")


def test_parents_of_root_commit_is_empty(git: LiveGit, repo: Path) -> None:
    assert git.parents(repo, "HEAD") == []


def test_parents_of_a_normal_commit_is_one_sha(git: LiveGit, repo: Path) -> None:
    first = sh(repo, "rev-parse", "HEAD")
    write(repo, "b.txt")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-m", "second")
    assert git.parents(repo, "HEAD") == [first]


def test_parents_of_a_merge_commit_are_two_in_order(git: LiveGit, repo: Path) -> None:
    sh(repo, "checkout", "-b", "side")
    write(repo, "side.txt")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-m", "side")
    side = sh(repo, "rev-parse", "HEAD")
    sh(repo, "checkout", "main")
    write(repo, "main.txt")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-m", "main")
    main = sh(repo, "rev-parse", "HEAD")
    sh(repo, "merge", "--no-ff", "-m", "merge", "side")
    assert git.parents(repo, "HEAD") == [main, side]


# --- submodules, active_hooks


def test_submodules_empty_without_any(git: LiveGit, repo: Path) -> None:
    assert git.submodules(repo) == []


def test_submodules_lists_registered_paths(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    inner = tmp_path / "inner"
    inner.mkdir()
    sh(inner, "init", "-b", "main")
    sh(inner, "config", "user.name", "Test")
    sh(inner, "config", "user.email", "test@example.com")
    write(inner, "f.txt")
    sh(inner, "add", "-A")
    sh(inner, "commit", "-m", "inner")
    sh(
        repo,
        "-c",
        "protocol.file.allow=always",
        "submodule",
        "add",
        str(inner),
        "vendor/inner",
    )
    assert git.submodules(repo) == ["vendor/inner"]


def test_active_hooks_lists_only_executable_non_sample_hooks(
    git: LiveGit, repo: Path
) -> None:
    hooks = repo / ".git" / "hooks"
    hooks.mkdir(exist_ok=True)
    for name in list(hooks.iterdir()):
        name.unlink()
    (hooks / "pre-commit").write_text("#!/bin/sh\n")
    (hooks / "pre-commit").chmod(0o755)
    (hooks / "commit-msg").write_text("#!/bin/sh\n")
    (hooks / "commit-msg").chmod(0o644)
    (hooks / "pre-push.sample").write_text("#!/bin/sh\n")
    (hooks / "pre-push.sample").chmod(0o755)
    assert git.active_hooks(repo) == ["pre-commit"]


def test_active_hooks_honors_core_hooks_path(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    custom = tmp_path / "custom-hooks"
    custom.mkdir()
    (custom / "pre-commit").write_text("#!/bin/sh\n")
    (custom / "pre-commit").chmod(0o755)
    (custom / "pre-push.sample").write_text("#!/bin/sh\n")
    (custom / "pre-push.sample").chmod(0o755)
    sh(repo, "config", "core.hooksPath", str(custom))
    assert git.active_hooks(repo) == ["pre-commit"]


def test_active_hooks_empty_when_only_samples(git: LiveGit, repo: Path) -> None:
    hooks = repo / ".git" / "hooks"
    hooks.mkdir(exist_ok=True)
    for name in list(hooks.iterdir()):
        name.unlink()
    (hooks / "pre-commit.sample").write_text("#!/bin/sh\n")
    (hooks / "pre-commit.sample").chmod(0o755)
    assert git.active_hooks(repo) == []


# --- failures


def test_failing_command_raises_git_error_with_stderr_and_command(
    git: LiveGit, repo: Path
) -> None:
    with pytest.raises(GitError) as info:
        git.switch(repo, "ghost-branch")
    text = str(info.value)
    assert "ghost-branch" in text
    assert "git" in text
    assert "switch" in text or "checkout" in text


# --- scripted failures and edge cases


def failing_git(returncode: int = 128, stderr: str = "fatal: boom\n") -> LiveGit:
    runner = MockRunner()
    runner.results["git"] = RunResult(
        argv=("git", "scripted"),
        returncode=returncode,
        stdout="",
        stderr=stderr,
        seconds=0.0,
    )
    return LiveGit(runner)


def test_head_unexpected_failure_raises_git_error_with_command_and_stderr(
    tmp_path: Path,
) -> None:
    with pytest.raises(GitError) as info:
        failing_git().head(tmp_path)
    assert "git scripted" in str(info.value)
    assert "fatal: boom" in str(info.value)


def test_is_repo_false_for_a_nonexistent_path(git: LiveGit, tmp_path: Path) -> None:
    assert git.is_repo(tmp_path / "missing") is False


def test_is_repo_false_for_a_file(git: LiveGit, tmp_path: Path) -> None:
    file = tmp_path / "file.txt"
    file.write_text("x")
    assert git.is_repo(file) is False


def test_toplevel_none_for_a_nonexistent_path(git: LiveGit, tmp_path: Path) -> None:
    assert git.toplevel(tmp_path / "missing") is None


def test_current_branch_unexpected_failure_raises_git_error(tmp_path: Path) -> None:
    with pytest.raises(GitError) as info:
        failing_git().current_branch(tmp_path)
    assert "fatal: boom" in str(info.value)


def test_current_branch_exit_one_means_detached_and_is_none(tmp_path: Path) -> None:
    assert failing_git(returncode=1, stderr="").current_branch(tmp_path) is None


def test_branch_exists_unexpected_failure_raises_git_error(tmp_path: Path) -> None:
    with pytest.raises(GitError) as info:
        failing_git().branch_exists(tmp_path, "main")
    assert "fatal: boom" in str(info.value)


def test_submodules_empty_when_gitmodules_has_no_paths(
    git: LiveGit, repo: Path
) -> None:
    (repo / ".gitmodules").write_text("# nothing here\n")
    assert git.submodules(repo) == []


def test_submodules_config_failure_raises_git_error(tmp_path: Path) -> None:
    (tmp_path / ".gitmodules").write_text('[submodule "x"]\n\tpath = x\n')
    with pytest.raises(GitError) as info:
        failing_git().submodules(tmp_path)
    assert "fatal: boom" in str(info.value)


def test_active_hooks_empty_when_hooks_folder_is_missing(
    git: LiveGit, repo: Path
) -> None:
    shutil.rmtree(repo / ".git" / "hooks", ignore_errors=True)
    assert git.active_hooks(repo) == []


# --- feature merge-queue-and-night-run: merge, abort_merge, merge_text,
# --- fast_forward, is_ancestor, merge_base


def commit_on(
    root: Path, branch: str, name: str, text: str, create: bool = False
) -> str:
    if create:
        sh(root, "switch", "-c", branch)
    else:
        sh(root, "switch", branch)
    write(root, name, text)
    sh(root, "add", "-A")
    sh(root, "commit", "-m", f"{branch} {name}")
    return sh(root, "rev-parse", "HEAD")


def conflicting_branches(root: Path, *names: str) -> None:
    """Branches `side` and `main` that both change each of `names` differently."""
    for name in names:
        write(root, name, "base\n")
    sh(root, "add", "-A")
    sh(root, "commit", "-m", "base files")
    sh(root, "switch", "-c", "side")
    for name in names:
        write(root, name, "side\n")
    sh(root, "add", "-A")
    sh(root, "commit", "-m", "side change")
    sh(root, "switch", "main")
    for name in names:
        write(root, name, "main\n")
    sh(root, "add", "-A")
    sh(root, "commit", "-m", "main change")


def test_merge_clean_returns_no_conflicts_and_leaves_merge_in_progress(
    git: LiveGit, repo: Path
) -> None:
    commit_on(repo, "side", "b.txt", "b\n", create=True)
    sh(repo, "switch", "main")
    assert git.merge(repo, "side") == []
    assert (repo / "b.txt").exists()
    assert (repo / ".git" / "MERGE_HEAD").exists()


def test_merge_commit_all_concludes_as_a_merge_commit_with_two_parents(
    git: LiveGit, repo: Path
) -> None:
    main_head = sh(repo, "rev-parse", "main")
    side_head = commit_on(repo, "side", "b.txt", "b\n", create=True)
    sh(repo, "switch", "main")
    git.merge(repo, "side")
    sha = git.commit_all(repo, "merge side")
    assert sha is not None
    assert git.parents(repo, sha) == [main_head, side_head]


def test_merge_commit_all_commits_even_when_merged_tree_equals_head(
    git: LiveGit, repo: Path
) -> None:
    commit_on(repo, "side", "b.txt", "b\n", create=True)
    main_head = commit_on(repo, "main", "b.txt", "b\n")
    assert git.merge(repo, "side") == []
    assert (repo / ".git" / "MERGE_HEAD").exists()
    sha = git.commit_all(repo, "merge side")
    assert sha is not None
    assert sha != main_head
    assert len(git.parents(repo, sha)) == 2
    assert not (repo / ".git" / "MERGE_HEAD").exists()


def test_merge_returns_conflicted_paths_sorted(git: LiveGit, repo: Path) -> None:
    conflicting_branches(repo, "z.txt", "m.txt", "b.txt")
    assert git.merge(repo, "side") == ["b.txt", "m.txt", "z.txt"]


def test_merge_with_conflicts_stays_in_progress_and_commit_all_concludes_it(
    git: LiveGit, repo: Path
) -> None:
    conflicting_branches(repo, "c.txt")
    assert git.merge(repo, "side") == ["c.txt"]
    assert (repo / ".git" / "MERGE_HEAD").exists()
    write(repo, "c.txt", "resolved\n")
    sha = git.commit_all(repo, "merge side")
    assert sha is not None
    assert len(git.parents(repo, sha)) == 2
    assert not (repo / ".git" / "MERGE_HEAD").exists()


def test_merge_of_a_ref_already_contained_raises_already_merged(
    git: LiveGit, repo: Path
) -> None:
    commit_on(repo, "side", "b.txt", "b\n", create=True)
    sh(repo, "switch", "main")
    git.merge(repo, "side")
    git.commit_all(repo, "merge side")
    with pytest.raises(GitError) as info:
        git.merge(repo, "side")
    assert "already merged" in str(info.value)


def test_merge_of_head_itself_raises_already_merged(git: LiveGit, repo: Path) -> None:
    with pytest.raises(GitError) as info:
        git.merge(repo, "main")
    assert "already merged" in str(info.value)


def test_abort_merge_restores_the_branch_and_ends_the_merge(
    git: LiveGit, repo: Path
) -> None:
    conflicting_branches(repo, "c.txt")
    before = sh(repo, "rev-parse", "HEAD")
    git.merge(repo, "side")
    git.abort_merge(repo)
    assert not (repo / ".git" / "MERGE_HEAD").exists()
    assert sh(repo, "rev-parse", "HEAD") == before
    assert (repo / "c.txt").read_text() == "main\n"
    assert git.is_clean(repo) is True


def test_abort_merge_without_a_merge_in_progress_is_a_no_op(
    git: LiveGit, repo: Path
) -> None:
    before = sh(repo, "rev-parse", "HEAD")
    git.abort_merge(repo)
    assert sh(repo, "rev-parse", "HEAD") == before
    assert git.is_clean(repo) is True


def test_merge_text_clean_merges_both_sides(git: LiveGit, repo: Path) -> None:
    base = "a\nb\nc\nd\ne\n"
    ours = "A\nb\nc\nd\ne\n"
    theirs = "a\nb\nc\nd\nE\n"
    text, clean = git.merge_text(repo, base, ours, theirs)
    assert clean is True
    assert text == "A\nb\nc\nd\nE\n"


def test_merge_text_conflict_carries_markers_and_is_not_clean(
    git: LiveGit, repo: Path
) -> None:
    text, clean = git.merge_text(repo, "x\n", "ours-line\n", "theirs-line\n")
    assert clean is False
    assert "<<<<<<<" in text
    assert "=======" in text
    assert ">>>>>>>" in text
    assert "ours-line" in text
    assert "theirs-line" in text


def test_merge_text_labels_the_sides_ours_and_theirs(git: LiveGit, repo: Path) -> None:
    text, _ = git.merge_text(repo, "x\n", "o\n", "t\n")
    assert "<<<<<<< ours" in text
    assert ">>>>>>> theirs" in text


def test_merge_text_leaves_the_repo_untouched(git: LiveGit, repo: Path) -> None:
    git.merge_text(repo, "x\n", "o\n", "t\n")
    git.merge_text(repo, "x\n", "x\n", "t\n")
    assert git.is_clean(repo) is True
    assert sorted(p.name for p in repo.iterdir()) == [".git", "a.txt"]


def test_merge_text_works_outside_a_repo(git: LiveGit, tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    text, clean = git.merge_text(plain, "x\n", "x\n", "t\n")
    assert (text, clean) == ("t\n", True)


def test_fast_forward_moves_the_checked_out_branch_and_working_tree(
    git: LiveGit, repo: Path
) -> None:
    side_head = commit_on(repo, "side", "b.txt", "b\n", create=True)
    sh(repo, "switch", "main")
    git.fast_forward(repo, "main", "side")
    assert sh(repo, "rev-parse", "main") == side_head
    assert (repo / "b.txt").read_text() == "b\n"
    assert git.current_branch(repo) == "main"


def test_fast_forward_moves_a_branch_that_is_not_checked_out(
    git: LiveGit, repo: Path
) -> None:
    side_head = commit_on(repo, "side", "b.txt", "b\n", create=True)
    sh(repo, "switch", "-c", "other", "main")
    git.fast_forward(repo, "main", "side")
    assert sh(repo, "rev-parse", "main") == side_head
    assert git.current_branch(repo) == "other"
    assert not (repo / "b.txt").exists()


def test_fast_forward_accepts_a_sha_as_target(git: LiveGit, repo: Path) -> None:
    side_head = commit_on(repo, "side", "b.txt", "b\n", create=True)
    sh(repo, "switch", "main")
    git.fast_forward(repo, "main", side_head)
    assert sh(repo, "rev-parse", "main") == side_head


@pytest.mark.parametrize("checked_out", [True, False])
def test_fast_forward_refuses_a_non_ancestor_and_moves_nothing(
    git: LiveGit, repo: Path, checked_out: bool
) -> None:
    commit_on(repo, "side", "b.txt", "b\n", create=True)
    sh(repo, "switch", "main")
    main_head = commit_on(repo, "main", "c.txt", "c\n")
    if not checked_out:
        sh(repo, "switch", "side")
    with pytest.raises(GitError) as info:
        git.fast_forward(repo, "main", "side")
    assert "not a fast-forward" in str(info.value)
    assert sh(repo, "rev-parse", "main") == main_head


def test_is_ancestor_true_for_an_older_commit(git: LiveGit, repo: Path) -> None:
    first = sh(repo, "rev-parse", "HEAD")
    commit_on(repo, "main", "b.txt", "b\n")
    assert git.is_ancestor(repo, first, "main") is True
    assert git.is_ancestor(repo, "main", "main") is True


def test_is_ancestor_false_for_a_newer_or_diverged_commit(
    git: LiveGit, repo: Path
) -> None:
    first = sh(repo, "rev-parse", "HEAD")
    commit_on(repo, "main", "b.txt", "b\n")
    commit_on(repo, "side", "c.txt", "c\n", create=True)
    assert git.is_ancestor(repo, "main", first) is False
    sh(repo, "switch", "main")
    assert git.is_ancestor(repo, "side", "main") is False


def test_is_ancestor_unknown_ref_raises_git_error(git: LiveGit, repo: Path) -> None:
    with pytest.raises(GitError):
        git.is_ancestor(repo, "ghost", "main")
    with pytest.raises(GitError):
        git.is_ancestor(repo, "main", "ghost")


def test_merge_base_returns_the_common_ancestor_sha(git: LiveGit, repo: Path) -> None:
    first = sh(repo, "rev-parse", "HEAD")
    commit_on(repo, "main", "b.txt", "b\n")
    sh(repo, "switch", "-c", "side", first)
    commit_on(repo, "side", "c.txt", "c\n")
    sh(repo, "switch", "main")
    assert git.merge_base(repo, "main", "side") == first


def test_merge_base_of_unrelated_histories_is_none(git: LiveGit, repo: Path) -> None:
    sh(repo, "switch", "--orphan", "island")
    write(repo, "z.txt", "z\n")
    sh(repo, "add", "z.txt")
    sh(repo, "commit", "-m", "island")
    assert git.merge_base(repo, "main", "island") is None


# --- error behaviors (merge-queue-and-night-run)


def test_merge_failing_without_unmerged_paths_raises_git_error(
    git: LiveGit, repo: Path
) -> None:
    commit_on(repo, "side", "b.txt", "from side\n", create=True)
    sh(repo, "switch", "main")
    write(repo, "b.txt", "untracked local\n")
    with pytest.raises(GitError):
        git.merge(repo, "side")
    assert (repo / "b.txt").read_text() == "untracked local\n"
    assert not (repo / ".git" / "MERGE_HEAD").exists()


def test_merge_text_hard_failure_of_merge_file_raises_git_error(
    tmp_path: Path,
) -> None:
    with pytest.raises(GitError):
        failing_git(returncode=255).merge_text(tmp_path, "x\n", "o\n", "t\n")


def test_fast_forward_of_a_missing_branch_raises_and_moves_nothing(
    git: LiveGit, repo: Path
) -> None:
    side_head = commit_on(repo, "side", "b.txt", "b\n", create=True)
    sh(repo, "switch", "main")
    main_head = sh(repo, "rev-parse", "main")
    with pytest.raises(GitError):
        git.fast_forward(repo, "no-such-branch", side_head)
    assert sh(repo, "rev-parse", "main") == main_head
    assert git.branch_exists(repo, "no-such-branch") is False
    assert not (repo / "b.txt").exists()


def test_fast_forward_to_an_unresolvable_ref_raises_and_moves_nothing(
    git: LiveGit, repo: Path
) -> None:
    main_head = sh(repo, "rev-parse", "main")
    with pytest.raises(GitError):
        git.fast_forward(repo, "main", "no-such-ref")
    assert sh(repo, "rev-parse", "main") == main_head
    assert git.is_clean(repo) is True


def test_merge_base_with_an_unknown_ref_raises_git_error(
    git: LiveGit, repo: Path
) -> None:
    with pytest.raises(GitError):
        git.merge_base(repo, "main", "no-such-ref")


# --- stage (feature merge-queue-and-night-run, verify fix)


def test_stage_adds_a_new_file_to_the_index(git: LiveGit, repo: Path) -> None:
    write(repo, "new.txt")
    git.stage(repo, ["new.txt"])
    assert sh(repo, "diff", "--cached", "--name-only") == "new.txt"


def test_stage_adds_a_modified_file_to_the_index(git: LiveGit, repo: Path) -> None:
    write(repo, "a.txt", "changed\n")
    git.stage(repo, ["a.txt"])
    assert sh(repo, "diff", "--cached", "--name-only") == "a.txt"


def test_stage_stages_only_the_paths_given(git: LiveGit, repo: Path) -> None:
    write(repo, "a.txt", "changed\n")
    write(repo, "b.txt")
    write(repo, "c.txt")
    git.stage(repo, ["b.txt"])
    assert sh(repo, "diff", "--cached", "--name-only") == "b.txt"
    assert sh(repo, "diff", "--name-only") == "a.txt"
    assert sh(repo, "ls-files", "--others", "--exclude-standard") == "c.txt"


def test_stage_accepts_several_paths_in_subfolders(git: LiveGit, repo: Path) -> None:
    write(repo, "docs/x.md")
    write(repo, "y.txt")
    git.stage(repo, ["docs/x.md", "y.txt"])
    staged = sh(repo, "diff", "--cached", "--name-only").splitlines()
    assert sorted(staged) == ["docs/x.md", "y.txt"]


def test_stage_with_an_empty_list_changes_nothing(git: LiveGit, repo: Path) -> None:
    write(repo, "new.txt")
    write(repo, "a.txt", "changed\n")
    before = sh(repo, "status", "--porcelain")
    git.stage(repo, [])
    assert sh(repo, "status", "--porcelain") == before
    assert sh(repo, "diff", "--cached", "--name-only") == ""


def test_stage_marks_a_conflicted_path_resolved_during_a_merge(
    git: LiveGit, repo: Path
) -> None:
    conflicting_branches(repo, "c.txt", "d.txt")
    assert git.merge(repo, "side") == ["c.txt", "d.txt"]
    write(repo, "c.txt", "resolved\n")
    git.stage(repo, ["c.txt"])
    assert sh(repo, "diff", "--name-only", "--diff-filter=U") == "d.txt"
    assert (repo / ".git" / "MERGE_HEAD").exists()


def test_stage_of_every_conflicted_path_leaves_none_unmerged(
    git: LiveGit, repo: Path
) -> None:
    conflicting_branches(repo, "c.txt")
    git.merge(repo, "side")
    write(repo, "c.txt", "resolved\n")
    git.stage(repo, ["c.txt"])
    assert sh(repo, "diff", "--name-only", "--diff-filter=U") == ""


def test_stage_of_a_path_that_does_not_exist_raises_git_error(
    git: LiveGit, repo: Path
) -> None:
    with pytest.raises(GitError):
        git.stage(repo, ["missing.txt"])


# --- dirty_paths (feature tweak-flow)


def test_dirty_paths_empty_for_a_clean_repo(git: LiveGit, repo: Path) -> None:
    assert git.dirty_paths(repo) == []


def test_dirty_paths_lists_a_staged_new_file(git: LiveGit, repo: Path) -> None:
    write(repo, "new.txt")
    sh(repo, "add", "new.txt")
    assert git.dirty_paths(repo) == ["new.txt"]


def test_dirty_paths_lists_an_unstaged_modification(git: LiveGit, repo: Path) -> None:
    write(repo, "a.txt", "changed\n")
    assert git.dirty_paths(repo) == ["a.txt"]


def test_dirty_paths_lists_an_untracked_file(git: LiveGit, repo: Path) -> None:
    write(repo, "loose.txt")
    assert git.dirty_paths(repo) == ["loose.txt"]


def test_dirty_paths_excludes_ignored_files(git: LiveGit, repo: Path) -> None:
    write(repo, ".gitignore", "*.log\n")
    sh(repo, "add", ".gitignore")
    sh(repo, "commit", "-m", "ignore")
    write(repo, "debug.log")
    assert git.dirty_paths(repo) == []


def test_dirty_paths_lists_files_in_untracked_folders_individually(
    git: LiveGit, repo: Path
) -> None:
    write(repo, "newdir/deep/one.txt")
    write(repo, "newdir/two.txt")
    assert git.dirty_paths(repo) == ["newdir/deep/one.txt", "newdir/two.txt"]


def test_dirty_paths_is_sorted(git: LiveGit, repo: Path) -> None:
    write(repo, "z.txt")
    write(repo, "m/x.txt")
    write(repo, "a.txt", "changed\n")
    assert git.dirty_paths(repo) == ["a.txt", "m/x.txt", "z.txt"]


def test_dirty_paths_lists_a_file_both_staged_and_modified_once(
    git: LiveGit, repo: Path
) -> None:
    write(repo, "a.txt", "staged\n")
    sh(repo, "add", "a.txt")
    write(repo, "a.txt", "modified again\n")
    assert git.dirty_paths(repo) == ["a.txt"]


def test_dirty_paths_lists_both_paths_of_a_rename(git: LiveGit, repo: Path) -> None:
    sh(repo, "mv", "a.txt", "renamed.txt")
    assert git.dirty_paths(repo) == ["a.txt", "renamed.txt"]


def test_dirty_paths_lists_a_deleted_file(git: LiveGit, repo: Path) -> None:
    (repo / "a.txt").unlink()
    assert git.dirty_paths(repo) == ["a.txt"]


def test_dirty_paths_keeps_unusual_file_names_intact(git: LiveGit, repo: Path) -> None:
    write(repo, "my dir/café file.txt")
    assert git.dirty_paths(repo) == ["my dir/café file.txt"]


def test_dirty_paths_is_empty_exactly_when_is_clean(git: LiveGit, repo: Path) -> None:
    assert (git.dirty_paths(repo) == []) is git.is_clean(repo)
    write(repo, "x.txt")
    assert (git.dirty_paths(repo) == []) is git.is_clean(repo)


def test_dirty_paths_failure_raises_git_error_with_command_and_stderr(
    tmp_path: Path,
) -> None:
    with pytest.raises(GitError) as info:
        failing_git().dirty_paths(tmp_path)
    assert "git scripted" in str(info.value)
    assert "fatal: boom" in str(info.value)


def test_dirty_paths_outside_a_repo_raises_git_error(
    git: LiveGit, tmp_path: Path
) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(GitError):
        git.dirty_paths(plain)


# --- feature park-and-unpark: operation_in_progress


def _conflict_branches(repo: Path) -> None:
    """main and `other` both change a.txt differently."""
    sh(repo, "switch", "-c", "other")
    write(repo, "a.txt", "other\n")
    sh(repo, "commit", "-am", "other change")
    sh(repo, "switch", "main")
    write(repo, "a.txt", "main\n")
    sh(repo, "commit", "-am", "main change")


def test_operation_in_progress_none_in_a_plain_repo(git: LiveGit, repo: Path) -> None:
    assert git.operation_in_progress(repo) is None


def test_operation_in_progress_none_with_uncommitted_changes(
    git: LiveGit, repo: Path
) -> None:
    write(repo, "a.txt", "edited\n")
    write(repo, "new.txt")
    assert git.operation_in_progress(repo) is None


def test_operation_in_progress_reports_a_conflicted_merge(
    git: LiveGit, repo: Path
) -> None:
    _conflict_branches(repo)
    subprocess.run(
        ["git", "merge", "other"], cwd=repo, capture_output=True, check=False
    )
    assert git.operation_in_progress(repo) == "merge"


def test_operation_in_progress_none_after_the_merge_is_aborted(
    git: LiveGit, repo: Path
) -> None:
    _conflict_branches(repo)
    subprocess.run(
        ["git", "merge", "other"], cwd=repo, capture_output=True, check=False
    )
    sh(repo, "merge", "--abort")
    assert git.operation_in_progress(repo) is None


def test_operation_in_progress_reports_a_stopped_rebase(
    git: LiveGit, repo: Path
) -> None:
    _conflict_branches(repo)
    subprocess.run(
        ["git", "rebase", "other"], cwd=repo, capture_output=True, check=False
    )
    assert git.operation_in_progress(repo) == "rebase"


def test_operation_in_progress_reports_a_stopped_cherry_pick(
    git: LiveGit, repo: Path
) -> None:
    _conflict_branches(repo)
    subprocess.run(
        ["git", "cherry-pick", "other"], cwd=repo, capture_output=True, check=False
    )
    assert git.operation_in_progress(repo) == "cherry-pick"


def test_operation_in_progress_reports_a_stopped_revert(
    git: LiveGit, repo: Path
) -> None:
    write(repo, "a.txt", "two\n")
    sh(repo, "commit", "-am", "two")
    first_change = sh(repo, "rev-parse", "HEAD")
    write(repo, "a.txt", "three\n")
    sh(repo, "commit", "-am", "three")
    subprocess.run(
        ["git", "revert", first_change], cwd=repo, capture_output=True, check=False
    )
    assert git.operation_in_progress(repo) == "revert"


def test_operation_in_progress_works_from_a_worktree(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    sh(repo, "branch", "other")
    work = tmp_path / "wt"
    sh(repo, "worktree", "add", str(work), "other")
    assert git.operation_in_progress(work) is None


def test_operation_in_progress_reports_a_merge_in_a_worktree_only(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    work = tmp_path / "wt-merge"
    sh(repo, "worktree", "add", "-b", "side", str(work))
    write(work, "a.txt", "side\n")
    sh(work, "commit", "-am", "side change")
    write(repo, "a.txt", "main\n")
    sh(repo, "commit", "-am", "main change")
    subprocess.run(["git", "merge", "main"], cwd=work, capture_output=True, check=False)
    assert git.operation_in_progress(work) == "merge"
    assert git.operation_in_progress(repo) is None


def test_operation_in_progress_outside_a_repo_raises_git_error(
    git: LiveGit, tmp_path: Path
) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(GitError):
        git.operation_in_progress(plain)


def test_operation_in_progress_rejects_an_unexpected_line_count(
    git: LiveGit, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(LiveGit, "_run", lambda self, cwd, *args: ".git/MERGE_HEAD\n")
    with pytest.raises(GitError, match="unexpected output"):
        git.operation_in_progress(repo)


# --- feature park-and-unpark: stash_push


def test_stash_push_stashes_staged_unstaged_and_untracked_changes(
    git: LiveGit, repo: Path
) -> None:
    write(repo, "b.txt", "bee\n")
    sh(repo, "add", "b.txt")
    sh(repo, "commit", "-m", "b")
    write(repo, "a.txt", "staged\n")
    sh(repo, "add", "a.txt")
    write(repo, "b.txt", "unstaged\n")
    write(repo, "new/c.txt", "untracked\n")
    assert git.stash_push(repo, "bull park x") is True
    assert git.is_clean(repo) is True
    assert (repo / "a.txt").read_text() == "one\n"
    assert (repo / "b.txt").read_text() == "bee\n"
    assert not (repo / "new" / "c.txt").exists()
    assert sh(repo, "stash", "list").count("\n") == 0
    assert "bull park x" in sh(repo, "stash", "list")


def test_stash_push_untracked_only_still_makes_a_stash(
    git: LiveGit, repo: Path
) -> None:
    write(repo, "only.txt")
    assert git.stash_push(repo, "bull park y") is True
    assert not (repo / "only.txt").exists()
    assert "bull park y" in sh(repo, "stash", "list")


def test_stash_push_on_a_clean_tree_returns_false_and_makes_no_stash(
    git: LiveGit, repo: Path
) -> None:
    assert git.stash_push(repo, "bull park x") is False
    assert sh(repo, "stash", "list") == ""


def test_stash_push_leaves_ignored_files_in_place(git: LiveGit, repo: Path) -> None:
    write(repo, ".gitignore", "*.log\n")
    sh(repo, "add", ".gitignore")
    sh(repo, "commit", "-m", "ignore")
    write(repo, "debug.log", "noise\n")
    assert git.stash_push(repo, "bull park x") is False
    assert (repo / "debug.log").read_text() == "noise\n"
    write(repo, "a.txt", "edited\n")
    assert git.stash_push(repo, "bull park x") is True
    assert (repo / "debug.log").read_text() == "noise\n"


def test_stash_push_outside_a_repo_raises_git_error(
    git: LiveGit, tmp_path: Path
) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(GitError):
        git.stash_push(plain, "bull park x")


# --- feature park-and-unpark: find_stash


def test_find_stash_returns_none_with_no_stashes(git: LiveGit, repo: Path) -> None:
    assert git.find_stash(repo, "bull park x") is None


def test_find_stash_finds_the_entry_by_its_message(git: LiveGit, repo: Path) -> None:
    write(repo, "a.txt", "edited\n")
    git.stash_push(repo, "bull park x")
    assert git.find_stash(repo, "bull park x") == "stash@{0}"


def test_find_stash_returns_the_ref_of_an_older_entry(git: LiveGit, repo: Path) -> None:
    write(repo, "a.txt", "edited\n")
    git.stash_push(repo, "bull park x")
    write(repo, "a.txt", "again\n")
    git.stash_push(repo, "bull park y")
    assert git.find_stash(repo, "bull park y") == "stash@{0}"
    assert git.find_stash(repo, "bull park x") == "stash@{1}"


def test_find_stash_returns_the_newest_of_equal_messages(
    git: LiveGit, repo: Path
) -> None:
    write(repo, "a.txt", "old\n")
    git.stash_push(repo, "bull park x")
    write(repo, "a.txt", "new\n")
    git.stash_push(repo, "bull park x")
    assert git.find_stash(repo, "bull park x") == "stash@{0}"


@pytest.mark.parametrize(
    "wanted", ["bull park", "bull park x-2", "park x", "bull park xy", "BULL PARK X"]
)
def test_find_stash_ignores_near_miss_messages(
    git: LiveGit, repo: Path, wanted: str
) -> None:
    write(repo, "a.txt", "edited\n")
    git.stash_push(repo, "bull park x")
    assert git.find_stash(repo, wanted) is None


def test_find_stash_does_not_match_a_longer_stored_message(
    git: LiveGit, repo: Path
) -> None:
    write(repo, "a.txt", "edited\n")
    git.stash_push(repo, "bull park x-2")
    assert git.find_stash(repo, "bull park x") is None


def test_find_stash_ignores_a_stash_made_by_hand(git: LiveGit, repo: Path) -> None:
    write(repo, "a.txt", "edited\n")
    sh(repo, "stash", "push")
    assert git.find_stash(repo, "bull park x") is None


# --- feature park-and-unpark: stash_pop


def test_stash_pop_restores_changes_and_removes_the_entry(
    git: LiveGit, repo: Path
) -> None:
    write(repo, "a.txt", "edited\n")
    write(repo, "new.txt", "fresh\n")
    git.stash_push(repo, "bull park x")
    ref = git.find_stash(repo, "bull park x")
    assert ref is not None
    git.stash_pop(repo, ref)
    assert (repo / "a.txt").read_text() == "edited\n"
    assert (repo / "new.txt").read_text() == "fresh\n"
    assert sh(repo, "stash", "list") == ""


def test_stash_pop_restores_the_staged_state(git: LiveGit, repo: Path) -> None:
    write(repo, "a.txt", "staged\n")
    sh(repo, "add", "a.txt")
    write(repo, "b.txt", "unstaged new\n")
    git.stash_push(repo, "bull park x")
    ref = git.find_stash(repo, "bull park x")
    assert ref is not None
    git.stash_pop(repo, ref)
    assert sh(repo, "diff", "--cached", "--name-only") == "a.txt"
    assert "b.txt" in sh(repo, "status", "--porcelain").splitlines()[-1]


def test_stash_pop_pops_only_the_named_entry(git: LiveGit, repo: Path) -> None:
    write(repo, "a.txt", "first\n")
    git.stash_push(repo, "bull park x")
    write(repo, "a.txt", "second\n")
    git.stash_push(repo, "bull park y")
    ref = git.find_stash(repo, "bull park x")
    assert ref is not None
    git.stash_pop(repo, ref)
    assert (repo / "a.txt").read_text() == "first\n"
    assert git.find_stash(repo, "bull park y") is not None
    assert git.find_stash(repo, "bull park x") is None


def test_stash_pop_conflict_raises_git_error_and_keeps_the_entry(
    git: LiveGit, repo: Path
) -> None:
    write(repo, "a.txt", "parked\n")
    git.stash_push(repo, "bull park x")
    write(repo, "a.txt", "changed meanwhile\n")
    sh(repo, "commit", "-am", "meanwhile")
    ref = git.find_stash(repo, "bull park x")
    assert ref is not None
    with pytest.raises(GitError):
        git.stash_pop(repo, ref)
    assert git.find_stash(repo, "bull park x") is not None


def test_stash_pop_with_an_untracked_file_in_the_way_keeps_the_entry(
    git: LiveGit, repo: Path
) -> None:
    write(repo, "new.txt", "parked\n")
    git.stash_push(repo, "bull park x")
    write(repo, "new.txt", "in the way\n")
    ref = git.find_stash(repo, "bull park x")
    assert ref is not None
    with pytest.raises(GitError):
        git.stash_pop(repo, ref)
    assert git.find_stash(repo, "bull park x") is not None
    assert (repo / "new.txt").read_text() == "in the way\n"


def test_stash_pop_unknown_ref_raises_git_error(git: LiveGit, repo: Path) -> None:
    with pytest.raises(GitError):
        git.stash_pop(repo, "stash@{3}")


def test_stash_pop_unknown_ref_keeps_existing_entries(git: LiveGit, repo: Path) -> None:
    write(repo, "a.txt", "edited\n")
    git.stash_push(repo, "bull park x")
    with pytest.raises(GitError):
        git.stash_pop(repo, "stash@{5}")
    assert git.find_stash(repo, "bull park x") == "stash@{0}"


# --- feature night-run: common_dir, worktrees, worktree_add, worktree_remove


def test_common_dir_from_the_main_folder_is_the_absolute_git_folder(
    git: LiveGit, repo: Path
) -> None:
    found = git.common_dir(repo)
    assert found.is_absolute()
    assert found.resolve() == (repo / ".git").resolve()


def test_common_dir_from_a_worktree_is_the_main_git_folder(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    work = tmp_path / "wt-common"
    sh(repo, "worktree", "add", "--detach", str(work))
    found = git.common_dir(work)
    assert found.is_absolute()
    assert found.resolve() == (repo / ".git").resolve()


def test_common_dir_outside_a_repo_raises_git_error(
    git: LiveGit, tmp_path: Path
) -> None:
    plain = tmp_path / "plain-common"
    plain.mkdir()
    with pytest.raises(GitError):
        git.common_dir(plain)


@pytest.mark.parametrize("printed", ["", "\n", "  \n"])
def test_common_dir_rejects_empty_output_from_git(
    git: LiveGit, repo: Path, monkeypatch: pytest.MonkeyPatch, printed: str
) -> None:
    monkeypatch.setattr(LiveGit, "_run", lambda self, cwd, *args: printed)
    with pytest.raises(GitError, match="unexpected output"):
        git.common_dir(repo)


def test_worktrees_of_a_plain_repo_lists_only_the_main_folder(
    git: LiveGit, repo: Path
) -> None:
    listed = git.worktrees(repo)
    assert listed == [Worktree(listed[0].path, sh(repo, "rev-parse", "HEAD"), "main")]
    assert listed[0].path.resolve() == repo.resolve()


def test_worktrees_lists_the_main_folder_first_then_linked_ones(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    work = tmp_path / "wt-list"
    sh(repo, "worktree", "add", "-b", "feature/x", str(work))
    listed = git.worktrees(work)
    assert [w.path.resolve() for w in listed] == [repo.resolve(), work.resolve()]
    assert listed[1].branch == "feature/x"
    assert listed[1].head == sh(work, "rev-parse", "HEAD")


def test_worktrees_reports_a_detached_worktree_with_branch_none(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    work = tmp_path / "wt-detached"
    sh(repo, "worktree", "add", "--detach", str(work))
    listed = git.worktrees(repo)
    assert listed[1].branch is None
    assert listed[1].head == sh(repo, "rev-parse", "HEAD")


def test_worktree_add_creates_a_detached_worktree_at_start(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    work = tmp_path / "night" / "wt-add"
    git.worktree_add(repo, work, "main")
    assert (work / "a.txt").read_text() == "one\n"
    assert sh(work, "rev-parse", "--abbrev-ref", "HEAD") == "HEAD"
    assert sh(work, "rev-parse", "HEAD") == sh(repo, "rev-parse", "main")
    assert git.worktrees(repo)[1].branch is None


def test_worktree_add_at_a_branch_leaves_it_free_to_check_out_elsewhere(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    work = tmp_path / "wt-add-free"
    git.worktree_add(repo, work, "main")
    assert git.current_branch(repo) == "main"
    assert git.current_branch(work) is None


def test_worktree_add_at_an_existing_path_raises_before_anything_runs(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    taken = tmp_path / "taken"
    taken.mkdir()
    with pytest.raises(GitError):
        git.worktree_add(repo, taken, "main")
    assert len(git.worktrees(repo)) == 1
    assert list(taken.iterdir()) == []


def test_worktree_add_existing_path_never_calls_git() -> None:
    import tempfile

    runner = MockRunner()
    with tempfile.TemporaryDirectory() as d, pytest.raises(GitError):
        LiveGit(runner).worktree_add(Path(d), Path(d), "main")
    assert runner.calls == []


def test_worktree_add_with_an_unknown_start_raises_git_error(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    with pytest.raises(GitError):
        git.worktree_add(repo, tmp_path / "wt-bad", "no-such-ref")
    assert len(git.worktrees(repo)) == 1


def test_worktree_remove_removes_the_folder_and_the_listing(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    work = tmp_path / "wt-rm"
    git.worktree_add(repo, work, "main")
    git.worktree_remove(repo, work)
    assert not work.exists()
    assert len(git.worktrees(repo)) == 1
    assert sh(repo, "worktree", "list", "--porcelain").count("worktree ") == 1


def test_worktree_remove_prunes_a_worktree_whose_folder_is_gone(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    work = tmp_path / "wt-rm-gone"
    git.worktree_add(repo, work, "main")
    shutil.rmtree(work)
    git.worktree_remove(repo, work)
    assert len(git.worktrees(repo)) == 1
    assert not (repo / ".git" / "worktrees").exists() or not list(
        (repo / ".git" / "worktrees").iterdir()
    )


def test_worktree_remove_of_an_unknown_path_is_a_no_op(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    git.worktree_remove(repo, tmp_path / "never-added")
    assert len(git.worktrees(repo)) == 1


def test_worktree_remove_with_changes_raises_and_removes_nothing(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    work = tmp_path / "wt-rm-dirty"
    git.worktree_add(repo, work, "main")
    write(work, "a.txt", "edited\n")
    with pytest.raises(GitError):
        git.worktree_remove(repo, work)
    assert (work / "a.txt").read_text() == "edited\n"
    assert len(git.worktrees(repo)) == 2


def test_worktree_remove_with_untracked_files_raises_and_removes_nothing(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    work = tmp_path / "wt-rm-untracked"
    git.worktree_add(repo, work, "main")
    write(work, "new.txt", "n\n")
    with pytest.raises(GitError):
        git.worktree_remove(repo, work)
    assert (work / "new.txt").exists()
    assert len(git.worktrees(repo)) == 2


# --- feature night-run: fast_forward into a branch checked out in a worktree


def _side_ahead(repo: Path) -> str:
    sh(repo, "switch", "-c", "side")
    write(repo, "b.txt", "two\n")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-m", "second")
    tip = sh(repo, "rev-parse", "HEAD")
    sh(repo, "switch", "main")
    return tip


def test_fast_forward_into_a_branch_checked_out_in_another_worktree(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    tip = _side_ahead(repo)
    work = tmp_path / "wt-ff"
    sh(repo, "branch", "target", "main")
    sh(repo, "worktree", "add", str(work), "target")
    git.fast_forward(repo, "target", "side")
    assert sh(repo, "rev-parse", "target") == tip
    assert (work / "b.txt").read_text() == "two\n"
    assert sh(repo, "rev-parse", "main") != tip


def test_fast_forward_into_a_worktree_branch_works_from_the_worktree_folder(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    tip = _side_ahead(repo)
    work = tmp_path / "wt-ff-from"
    sh(repo, "branch", "target", "main")
    sh(repo, "worktree", "add", str(work), "target")
    git.fast_forward(work, "main", "side")
    assert sh(repo, "rev-parse", "main") == tip
    assert (repo / "b.txt").read_text() == "two\n"
    assert sh(work, "rev-parse", "HEAD") != tip


def test_fast_forward_into_a_dirty_worktree_raises_naming_branch_and_path(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    _side_ahead(repo)
    work = tmp_path / "wt-ff-dirty"
    sh(repo, "branch", "target", "main")
    sh(repo, "worktree", "add", str(work), "target")
    before = sh(repo, "rev-parse", "target")
    write(work, "a.txt", "dirty\n")
    with pytest.raises(GitError) as caught:
        git.fast_forward(repo, "target", "side")
    assert "target is checked out with changes in" in caught.value.message
    assert str(work.resolve()) in caught.value.message or str(work) in (
        caught.value.message
    )
    assert sh(repo, "rev-parse", "target") == before
    assert (work / "a.txt").read_text() == "dirty\n"
    assert not (work / "b.txt").exists()


def test_fast_forward_into_a_worktree_with_untracked_files_raises_and_moves_nothing(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    _side_ahead(repo)
    work = tmp_path / "wt-ff-untracked"
    sh(repo, "branch", "target", "main")
    sh(repo, "worktree", "add", str(work), "target")
    before = sh(repo, "rev-parse", "target")
    write(work, "scratch.txt", "s\n")
    with pytest.raises(GitError, match="target is checked out with changes in"):
        git.fast_forward(repo, "target", "side")
    assert sh(repo, "rev-parse", "target") == before


def test_fast_forward_ignores_a_dirty_main_folder_when_the_branch_is_elsewhere(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    tip = _side_ahead(repo)
    work = tmp_path / "wt-ff-night"
    sh(repo, "branch", "target", "main")
    sh(repo, "worktree", "add", str(work), "target")
    write(repo, "a.txt", "dirty main\n")
    git.fast_forward(repo, "target", "side")
    assert sh(repo, "rev-parse", "target") == tip
    assert (repo / "a.txt").read_text() == "dirty main\n"


def test_fast_forward_of_a_branch_free_in_every_worktree_moves_the_ref(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    tip = _side_ahead(repo)
    work = tmp_path / "wt-ff-detached"
    sh(repo, "worktree", "add", "--detach", str(work))
    sh(repo, "branch", "free", "main")
    git.fast_forward(repo, "free", "side")
    assert sh(repo, "rev-parse", "free") == tip


# --- feature push-after-merge: remotes, push_remote, push


def _bare(tmp_path: Path, name: str = "remote.git") -> Path:
    bare = tmp_path / name
    bare.mkdir()
    sh(bare, "init", "--bare", "-b", "main")
    return bare


def _scripted(stdout: str = "", returncode: int = 0, stderr: str = "") -> MockRunner:
    runner = MockRunner()
    runner.results["git"] = RunResult(
        argv=("git", "push"),
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
        seconds=0.0,
    )
    return runner


class _SshRunner(MockRunner):
    """Scripts the push result and the `core.sshCommand` lookup."""

    def __init__(self, ssh_rc: int = 1, ssh_out: str = "", ssh_err: str = "") -> None:
        super().__init__()
        self.ssh = (ssh_rc, ssh_out, ssh_err)
        self.results["git"] = RunResult(
            argv=("git", "push"),
            returncode=0,
            stdout="*\trefs/heads/main:refs/heads/main\t[new branch]\n",
            stderr="",
            seconds=0.0,
        )

    def run(self, argv, cwd, env=None, timeout=None):  # type: ignore[no-untyped-def]
        if "config" in argv:
            rc, out, err = self.ssh
            return RunResult(
                argv=tuple(argv), returncode=rc, stdout=out, stderr=err, seconds=0.0
            )
        return super().run(argv, cwd, env, timeout)


def _push_call(runner: MockRunner) -> tuple[tuple[str, ...], Path, object, object]:
    calls = [c for c in runner.calls if c[0] == "run" and "push" in c[1][0]]
    assert len(calls) == 1
    return calls[0][1]  # type: ignore[return-value]


def test_remotes_is_empty_without_remotes(git: LiveGit, repo: Path) -> None:
    assert git.remotes(repo) == []


def test_remotes_are_sorted(git: LiveGit, repo: Path, tmp_path: Path) -> None:
    for name in ("zeta", "origin", "alpha"):
        sh(repo, "remote", "add", name, str(tmp_path / name))
    assert git.remotes(repo) == ["alpha", "origin", "zeta"]


def test_push_remote_uses_the_configured_branch_remote(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    sh(repo, "remote", "add", "origin", str(tmp_path / "o"))
    sh(repo, "remote", "add", "upstream", str(tmp_path / "u"))
    sh(repo, "config", "branch.main.remote", "upstream")
    assert git.push_remote(repo, "main") == "upstream"


def test_push_remote_dot_means_no_remote_and_no_origin_gives_none(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    sh(repo, "remote", "add", "backup", str(tmp_path / "b"))
    sh(repo, "config", "branch.main.remote", ".")
    assert git.push_remote(repo, "main") is None


def test_push_remote_dot_falls_back_to_origin(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    sh(repo, "remote", "add", "origin", str(tmp_path / "o"))
    sh(repo, "config", "branch.main.remote", ".")
    assert git.push_remote(repo, "main") == "origin"


def test_push_remote_unlisted_configured_remote_is_used_as_it_is(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    sh(repo, "remote", "add", "origin", str(tmp_path / "o"))
    sh(repo, "config", "branch.main.remote", "ghost")
    assert git.push_remote(repo, "main") == "ghost"


@pytest.mark.parametrize("value", ["/some/path.git", "https://example.com/r.git"])
def test_push_remote_configured_url_is_used_as_it_is(
    git: LiveGit, repo: Path, value: str
) -> None:
    sh(repo, "config", "branch.main.remote", value)
    assert git.push_remote(repo, "main") == value


def test_push_remote_is_origin_when_the_branch_has_no_setting(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    sh(repo, "remote", "add", "origin", str(tmp_path / "o"))
    sh(repo, "remote", "add", "other", str(tmp_path / "x"))
    assert git.push_remote(repo, "main") == "origin"


def test_push_remote_is_none_without_origin_and_without_setting(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    sh(repo, "remote", "add", "other", str(tmp_path / "x"))
    assert git.push_remote(repo, "main") is None


def test_push_remote_is_none_without_any_remote(git: LiveGit, repo: Path) -> None:
    assert git.push_remote(repo, "main") is None


def test_push_a_new_branch_and_tag_report_new(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    bare = _bare(tmp_path)
    sh(repo, "remote", "add", "origin", str(bare))
    sh(repo, "tag", "feature/x/accepted")
    refs = ["refs/heads/main", "refs/tags/feature/x/accepted"]
    result = git.push(repo, "origin", refs, 60.0)
    assert result == [
        PushedRef("refs/heads/main", "new", ""),
        PushedRef("refs/tags/feature/x/accepted", "new", ""),
    ]
    assert sh(bare, "rev-parse", "main") == sh(repo, "rev-parse", "main")
    assert sh(bare, "tag", "-l") == "feature/x/accepted"


def test_push_a_fast_forward_reports_updated(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    bare = _bare(tmp_path)
    sh(repo, "remote", "add", "origin", str(bare))
    git.push(repo, "origin", ["refs/heads/main"], 60.0)
    write(repo, "b.txt")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-m", "second")
    result = git.push(repo, "origin", ["refs/heads/main"], 60.0)
    assert result == [PushedRef("refs/heads/main", "updated", "")]
    assert sh(bare, "rev-parse", "main") == sh(repo, "rev-parse", "main")


def test_push_of_what_the_remote_has_reports_up_to_date(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    sh(repo, "remote", "add", "origin", str(_bare(tmp_path)))
    git.push(repo, "origin", ["refs/heads/main"], 60.0)
    again = git.push(repo, "origin", ["refs/heads/main"], 60.0)
    assert again == [PushedRef("refs/heads/main", "up-to-date", "")]


def test_push_rejection_is_returned_with_a_reason_and_remote_is_untouched(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    bare = _bare(tmp_path)
    sh(repo, "remote", "add", "origin", str(bare))
    git.push(repo, "origin", ["refs/heads/main"], 60.0)
    other = tmp_path / "other"
    sh(tmp_path, "clone", str(bare), str(other))
    sh(other, "config", "user.name", "T")
    sh(other, "config", "user.email", "t@example.com")
    write(other, "c.txt")
    sh(other, "add", "-A")
    sh(other, "commit", "-m", "elsewhere")
    sh(other, "push", "origin", "main")
    remote_tip = sh(bare, "rev-parse", "main")
    write(repo, "b.txt")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-m", "diverge")
    result = git.push(repo, "origin", ["refs/heads/main"], 60.0)
    assert len(result) == 1
    assert result[0].ref == "refs/heads/main"
    assert result[0].status == "rejected"
    assert result[0].detail != ""
    assert sh(bare, "rev-parse", "main") == remote_tip


def test_push_never_moves_an_existing_tag_on_the_remote(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    bare = _bare(tmp_path)
    sh(repo, "remote", "add", "origin", str(bare))
    sh(repo, "tag", "t1")
    git.push(repo, "origin", ["refs/tags/t1"], 60.0)
    remote_tag = sh(bare, "rev-parse", "t1")
    write(repo, "b.txt")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-m", "second")
    sh(repo, "tag", "-f", "t1")
    result = git.push(repo, "origin", ["refs/tags/t1"], 60.0)
    assert [r.status for r in result] == ["rejected"]
    assert sh(bare, "rev-parse", "t1") == remote_tag


def test_push_to_an_unknown_remote_raises_git_error(git: LiveGit, repo: Path) -> None:
    with pytest.raises(GitError):
        git.push(repo, "nowhere", ["refs/heads/main"], 60.0)


def test_push_to_an_unreachable_remote_raises_git_error(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    sh(repo, "remote", "add", "origin", str(tmp_path / "does-not-exist.git"))
    with pytest.raises(GitError):
        git.push(repo, "origin", ["refs/heads/main"], 60.0)


def test_push_with_no_refs_returns_empty_and_runs_nothing() -> None:
    runner = MockRunner()
    assert LiveGit(runner).push(Path("/x"), "origin", [], 5.0) == []
    assert runner.calls == []


def test_push_builds_porcelain_command_with_one_plain_refspec_per_ref() -> None:
    runner = _scripted("To x\n*\trefs/heads/main:refs/heads/main\t[new branch]\nDone\n")
    refs = ["refs/heads/main", "refs/tags/feature/a/accepted"]
    LiveGit(runner).push(Path("/x"), "origin", refs, 12.0)
    argv, cwd, _env, _timeout = _push_call(runner)
    assert argv[0] == "git"
    assert "--porcelain" in argv
    assert "--atomic" in argv
    idx = argv.index("origin")
    assert argv[idx + 1 :] == (
        "refs/heads/main:refs/heads/main",
        "refs/tags/feature/a/accepted:refs/tags/feature/a/accepted",
    )
    assert cwd == Path("/x")
    assert not any(a == "--force" or a == "-f" or a.startswith("+") for a in argv)


def test_push_passes_the_timeout_to_the_runner() -> None:
    runner = _scripted("*\trefs/heads/main:refs/heads/main\t[new branch]\n")
    LiveGit(runner).push(Path("/x"), "origin", ["refs/heads/main"], 17.0)
    assert _push_call(runner)[3] == 17.0


def test_push_disables_terminal_prompts_and_sets_batch_mode_ssh(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GIT_SSH_COMMAND", raising=False)
    monkeypatch.delenv("GIT_SSH", raising=False)
    runner = _SshRunner()
    LiveGit(runner).push(Path("/x"), "origin", ["refs/heads/main"], 5.0)
    env = _push_call(runner)[2]
    assert isinstance(env, dict)
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["GIT_SSH_COMMAND"] == "ssh -o BatchMode=yes"


def test_push_keeps_an_ssh_command_already_set_in_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GIT_SSH_COMMAND", "ssh -i /my/key")
    monkeypatch.delenv("GIT_SSH", raising=False)
    runner = _SshRunner()
    LiveGit(runner).push(Path("/x"), "origin", ["refs/heads/main"], 5.0)
    env = _push_call(runner)[2]
    assert isinstance(env, dict)
    assert env["GIT_SSH_COMMAND"] == "ssh -i /my/key"
    assert env["GIT_TERMINAL_PROMPT"] == "0"


def test_push_does_not_set_batch_mode_when_git_ssh_is_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GIT_SSH_COMMAND", raising=False)
    monkeypatch.setenv("GIT_SSH", "/usr/bin/my-ssh")
    runner = _SshRunner()
    LiveGit(runner).push(Path("/x"), "origin", ["refs/heads/main"], 5.0)
    env = _push_call(runner)[2]
    assert isinstance(env, dict)
    assert "GIT_SSH_COMMAND" not in env or env["GIT_SSH_COMMAND"] != (
        "ssh -o BatchMode=yes"
    )
    assert env["GIT_TERMINAL_PROMPT"] == "0"


def test_push_does_not_set_batch_mode_when_core_ssh_command_is_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GIT_SSH_COMMAND", raising=False)
    monkeypatch.delenv("GIT_SSH", raising=False)
    runner = _SshRunner(ssh_rc=0, ssh_out="ssh -i /cfg/key\n")
    LiveGit(runner).push(Path("/x"), "origin", ["refs/heads/main"], 5.0)
    env = _push_call(runner)[2]
    assert isinstance(env, dict)
    assert "GIT_SSH_COMMAND" not in env or env["GIT_SSH_COMMAND"] != (
        "ssh -o BatchMode=yes"
    )
    assert env["GIT_TERMINAL_PROMPT"] == "0"


def test_push_core_ssh_command_lookup_failure_raises_git_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GIT_SSH_COMMAND", raising=False)
    monkeypatch.delenv("GIT_SSH", raising=False)
    runner = _SshRunner(ssh_rc=128, ssh_err="fatal: bad config line 7\n")
    with pytest.raises(GitError) as info:
        LiveGit(runner).push(Path("/x"), "origin", ["refs/heads/main"], 5.0)
    assert "bad config line 7" in str(info.value)


def test_push_rejected_branch_creates_no_tag_on_the_remote(
    git: LiveGit, repo: Path, tmp_path: Path
) -> None:
    bare = _bare(tmp_path)
    sh(repo, "remote", "add", "origin", str(bare))
    git.push(repo, "origin", ["refs/heads/main"], 60.0)
    other = tmp_path / "other"
    sh(tmp_path, "clone", str(bare), str(other))
    sh(other, "config", "user.name", "T")
    sh(other, "config", "user.email", "t@example.com")
    write(other, "c.txt")
    sh(other, "add", "-A")
    sh(other, "commit", "-m", "elsewhere")
    sh(other, "push", "origin", "main")
    write(repo, "b.txt")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-m", "diverge")
    sh(repo, "tag", "newtag")
    result = git.push(repo, "origin", ["refs/heads/main", "refs/tags/newtag"], 60.0)
    assert {r.ref: r.status for r in result} == {
        "refs/heads/main": "rejected",
        "refs/tags/newtag": "rejected",
    }
    tag = next(r for r in result if r.ref == "refs/tags/newtag")
    assert "atomic push failed" in tag.detail
    assert sh(bare, "tag", "--list", "newtag") == ""


def test_push_maps_every_porcelain_flag_in_gits_order() -> None:
    out = (
        "To /r\n"
        "*\trefs/heads/a:refs/heads/a\t[new branch]\n"
        " \trefs/heads/b:refs/heads/b\t1111111..2222222\n"
        "+\trefs/heads/c:refs/heads/c\t1111111...2222222 (forced update)\n"
        "=\trefs/heads/d:refs/heads/d\t[up to date]\n"
        "!\trefs/heads/e:refs/heads/e\t[rejected] (non-fast-forward)\n"
        "Done\n"
    )
    runner = _scripted(out, returncode=1)
    refs = [f"refs/heads/{n}" for n in "abcde"]
    result = LiveGit(runner).push(Path("/x"), "origin", refs, 5.0)
    assert [(r.ref, r.status) for r in result] == [
        ("refs/heads/a", "new"),
        ("refs/heads/b", "updated"),
        ("refs/heads/c", "updated"),
        ("refs/heads/d", "up-to-date"),
        ("refs/heads/e", "rejected"),
    ]
    assert "non-fast-forward" in result[4].detail
    assert result[0].detail == ""


def test_push_failing_without_ref_lines_raises_with_stderr() -> None:
    runner = _scripted(
        returncode=128, stderr="fatal: Authentication failed for 'origin'\n"
    )
    with pytest.raises(GitError) as info:
        LiveGit(runner).push(Path("/x"), "origin", ["refs/heads/main"], 5.0)
    assert "Authentication failed" in str(info.value)


def test_push_timeout_raises_git_error_naming_remote_and_seconds() -> None:
    runner = _scripted(returncode=124, stderr="timed out after 5s")
    with pytest.raises(GitError) as info:
        LiveGit(runner).push(Path("/x"), "origin", ["refs/heads/main"], 5.0)
    assert "push to origin timed out after 5" in str(info.value)


def test_push_remote_config_failure_raises_git_error_with_stderr() -> None:
    class ConfigFails(MockRunner):
        def run(self, argv, cwd, env=None, timeout=None):  # type: ignore[no-untyped-def]
            if "config" in argv:
                return RunResult(
                    argv=tuple(argv),
                    returncode=128,
                    stdout="",
                    stderr="fatal: bad config line 3\n",
                    seconds=0.0,
                )
            return super().run(argv, cwd, env, timeout)

    with pytest.raises(GitError) as info:
        LiveGit(ConfigFails()).push_remote(Path("/x"), "main")
    assert "bad config line 3" in str(info.value)


def test_push_rejected_without_reason_uses_the_summary_as_detail() -> None:
    runner = _scripted("!\trefs/heads/e:refs/heads/e\t[rejected]\nDone\n", returncode=1)
    result = LiveGit(runner).push(Path("/x"), "origin", ["refs/heads/e"], 5.0)
    assert result == [PushedRef("refs/heads/e", "rejected", "[rejected]")]


def test_push_rejected_with_empty_summary_has_detail_rejected() -> None:
    runner = _scripted("!\trefs/heads/e:refs/heads/e\t\nDone\n", returncode=1)
    result = LiveGit(runner).push(Path("/x"), "origin", ["refs/heads/e"], 5.0)
    assert result == [PushedRef("refs/heads/e", "rejected", "rejected")]
