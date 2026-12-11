"""Mocks of the gitrepo contract, for tests and previews."""

from __future__ import annotations

import fnmatch
from collections.abc import Sequence
from pathlib import Path

from bull.Modules.gitrepo.Contracts import Git, GitError, PushedRef, Worktree

SAMPLE_SHA = "3f9c2a1e8b7d6c5f4a3b2c1d0e9f8a7b6c5d4e3f"


def _is_sha(ref: str) -> bool:
    return len(ref) == 40 and all(c in "0123456789abcdef" for c in ref)


class MockGit(Git):
    """A repo on `main` with one commit; branches, tags and file contents are editable.

    Like the live git, it raises `GitError` on a duplicate tag or branch name and on
    switching to an unknown branch. A tag resolves through `head` to its ref's sha.
    """

    def __init__(self) -> None:
        self.branch: str | None = "main"
        self.branches: set[str] = {"main"}
        self.heads: dict[str, str] = {"HEAD": SAMPLE_SHA, "main": SAMPLE_SHA}
        self.clean = True
        self.tag_names: list[str] = ["outline-approved", "setup"]
        self.files_at: dict[tuple[str, str], str] = {}
        self.changed: list[str] = ["docs/api/Counter.md"]
        self.commits = 0
        # feature merge-queue-and-night-run: what the merge methods answer.
        self.merge_conflicts: list[str] = []
        self.merge_error: GitError | None = None
        self.merged_text: tuple[str, bool] | None = None
        self.fast_forward_error: GitError | None = None
        self.ancestor = True
        self.base_sha: str | None = SAMPLE_SHA
        # feature tweak-flow: what `dirty_paths` answers.
        self.dirty: list[str] = [
            "src/app/Modules/display/Views/board.fx",
            "src/app/Modules/display/Views/legend.fx",
        ]
        # feature park-and-unpark: what the stash methods answer.
        self.operation: str | None = None
        self.stashes: list[str] = ["bull park dark-mode", "WIP on main: 3f9c2a1 docs"]
        self.stash_made = True
        self.stash_pop_error: GitError | None = None
        # feature night-run: what the worktree methods answer.
        self.git_dir = Path("/Users/sam/apps/pomodoro/.git")
        self.worktree_list: list[Worktree] = [
            Worktree(Path("/Users/sam/apps/pomodoro"), SAMPLE_SHA, "main"),
            Worktree(
                Path("/Users/sam/.local/share/bull/night/pomodoro-5e1a9c"),
                SAMPLE_SHA,
                "night/2026-12-08",
            ),
        ]
        self.worktree_error: GitError | None = None
        # feature push-after-merge: what the push methods answer.
        self.remote_names: list[str] = ["origin", "upstream"]
        self.upstream: dict[str, str] = {}
        self.pushed: list[PushedRef] | None = None
        self.push_error: GitError | None = None
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def is_repo(self, path: Path) -> bool:
        self.calls.append(("is_repo", (path,)))
        return True

    def toplevel(self, path: Path) -> Path | None:
        self.calls.append(("toplevel", (path,)))
        return path

    def init(self, path: Path, branch: str) -> None:
        self.calls.append(("init", (path, branch)))
        self.branch = branch
        self.branches = {branch}

    def current_branch(self, root: Path) -> str | None:
        self.calls.append(("current_branch", (root,)))
        return self.branch

    def head(self, root: Path, ref: str = "HEAD") -> str | None:
        self.calls.append(("head", (root, ref)))
        return self.heads.get(ref)

    def is_clean(self, root: Path) -> bool:
        self.calls.append(("is_clean", (root,)))
        return self.clean

    def branch_exists(self, root: Path, name: str) -> bool:
        self.calls.append(("branch_exists", (root, name)))
        return name in self.branches

    def create_branch(
        self, root: Path, name: str, start: str, switch: bool = True
    ) -> None:
        self.calls.append(("create_branch", (root, name, start, switch)))
        if name in self.branches:
            raise GitError(f"`git switch -c {name} {start}` failed: '{name}' exists")
        self.branches.add(name)
        self.heads[name] = self.heads.get(start, SAMPLE_SHA)
        if switch:
            self.branch = name

    def switch(self, root: Path, name: str) -> None:
        self.calls.append(("switch", (root, name)))
        if name not in self.branches:
            raise GitError(f"`git switch {name}` failed: invalid reference: {name}")
        self.branch = name

    def commit_all(self, root: Path, message: str) -> str | None:
        self.calls.append(("commit_all", (root, message)))
        self.commits += 1
        sha = f"{self.commits:040x}"
        self.heads["HEAD"] = sha
        if self.branch is not None:
            self.heads[self.branch] = sha
        return sha

    def tag(self, root: Path, name: str, ref: str = "HEAD") -> None:
        self.calls.append(("tag", (root, name, ref)))
        if name in self.tag_names:
            raise GitError(
                f"`git tag {name} {ref}` failed: tag '{name}' already exists"
            )
        self.tag_names.append(name)
        sha = self.heads.get(ref) or (ref if _is_sha(ref) else None)
        if sha is not None:
            self.heads[name] = sha

    def tags(self, root: Path, pattern: str = "*") -> list[str]:
        self.calls.append(("tags", (root, pattern)))
        return sorted(t for t in self.tag_names if fnmatch.fnmatch(t, pattern))

    def changed_paths(self, root: Path, a: str, b: str) -> list[str]:
        self.calls.append(("changed_paths", (root, a, b)))
        return sorted(self.changed)

    def show_file(self, root: Path, ref: str, path: str) -> str | None:
        self.calls.append(("show_file", (root, ref, path)))
        return self.files_at.get((ref, path))

    def parents(self, root: Path, ref: str) -> list[str]:
        self.calls.append(("parents", (root, ref)))
        return [SAMPLE_SHA]

    def submodules(self, root: Path) -> list[str]:
        self.calls.append(("submodules", (root,)))
        return []

    def active_hooks(self, root: Path) -> list[str]:
        self.calls.append(("active_hooks", (root,)))
        return []

    # feature merge-queue-and-night-run:
    def merge(self, root: Path, ref: str) -> list[str]:
        self.calls.append(("merge", (root, ref)))
        if self.merge_error is not None:
            raise self.merge_error
        return sorted(self.merge_conflicts)

    def abort_merge(self, root: Path) -> None:
        self.calls.append(("abort_merge", (root,)))

    def merge_text(
        self, root: Path, base: str, ours: str, theirs: str
    ) -> tuple[str, bool]:
        self.calls.append(("merge_text", (root, base, ours, theirs)))
        if self.merged_text is not None:
            return self.merged_text
        return (theirs if ours == base else ours), True

    def fast_forward(self, root: Path, branch: str, to: str) -> None:
        self.calls.append(("fast_forward", (root, branch, to)))
        if self.fast_forward_error is not None:
            raise self.fast_forward_error
        sha = self.heads.get(to) or (to if _is_sha(to) else SAMPLE_SHA)
        self.heads[branch] = sha
        if self.branch == branch:
            self.heads["HEAD"] = sha

    def is_ancestor(self, root: Path, a: str, b: str) -> bool:
        self.calls.append(("is_ancestor", (root, a, b)))
        return self.ancestor

    def merge_base(self, root: Path, a: str, b: str) -> str | None:
        self.calls.append(("merge_base", (root, a, b)))
        return self.base_sha

    def stage(self, root: Path, paths: Sequence[str]) -> None:
        self.calls.append(("stage", (root, list(paths))))

    # feature tweak-flow:
    def dirty_paths(self, root: Path) -> list[str]:
        self.calls.append(("dirty_paths", (root,)))
        return sorted(self.dirty)

    # feature park-and-unpark:
    def operation_in_progress(self, root: Path) -> str | None:
        self.calls.append(("operation_in_progress", (root,)))
        return self.operation

    def stash_push(self, root: Path, message: str) -> bool:
        self.calls.append(("stash_push", (root, message)))
        if self.stash_made:
            self.stashes.insert(0, message)
        return self.stash_made

    def find_stash(self, root: Path, message: str) -> str | None:
        self.calls.append(("find_stash", (root, message)))
        if message in self.stashes:
            return f"stash@{{{self.stashes.index(message)}}}"
        return None

    def stash_pop(self, root: Path, ref: str) -> None:
        self.calls.append(("stash_pop", (root, ref)))
        if self.stash_pop_error is not None:
            raise self.stash_pop_error

    # feature night-run:
    def common_dir(self, root: Path) -> Path:
        self.calls.append(("common_dir", (root,)))
        return self.git_dir

    def worktrees(self, root: Path) -> list[Worktree]:
        self.calls.append(("worktrees", (root,)))
        return list(self.worktree_list)

    def worktree_add(self, root: Path, path: Path, start: str) -> None:
        self.calls.append(("worktree_add", (root, path, start)))
        if self.worktree_error is not None:
            raise self.worktree_error
        sha = self.heads.get(start) or (start if _is_sha(start) else SAMPLE_SHA)
        self.worktree_list.append(Worktree(path, sha, None))

    def worktree_remove(self, root: Path, path: Path) -> None:
        self.calls.append(("worktree_remove", (root, path)))
        if self.worktree_error is not None:
            raise self.worktree_error
        self.worktree_list = [w for w in self.worktree_list if w.path != path]

    # feature push-after-merge:
    def remotes(self, root: Path) -> list[str]:
        self.calls.append(("remotes", (root,)))
        return sorted(self.remote_names)

    def push_remote(self, root: Path, branch: str) -> str | None:
        self.calls.append(("push_remote", (root, branch)))
        # A configured remote (name or URL) is used as it is; "." means none.
        remote = self.upstream.get(branch)
        if remote and remote != ".":
            return remote
        return "origin" if "origin" in self.remote_names else None

    def push(
        self, root: Path, remote: str, refs: Sequence[str], timeout: float
    ) -> list[PushedRef]:
        """Every ref comes back `updated` unless `pushed` or `push_error` is set."""
        self.calls.append(("push", (root, remote, list(refs), timeout)))
        if self.push_error is not None:
            raise self.push_error
        if not refs:
            return []
        if self.pushed is not None:
            return list(self.pushed)
        return [PushedRef(ref, "updated", "") for ref in refs]
