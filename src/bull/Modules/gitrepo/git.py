"""Git operations through the runner."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Sequence
from pathlib import Path

from bull.Modules.foundation.Contracts import Runner, RunResult
from bull.Modules.gitrepo.Contracts import Git, GitError, PushedRef, Worktree

_STDERR_LINES = 5
_MAX_CONFLICT_EXIT = 127
# The runner's exit code for a run that hit its timeout (the `timeout(1)` convention).
_TIMEOUT_RETURNCODE = 124
# `git push --porcelain` flags → PushedRef status (`+` is a forced update; bull never
# asks for one, but a remote may report it).
_PUSH_STATUS = {
    "*": "new",
    " ": "updated",
    "+": "updated",
    "=": "up-to-date",
    "!": "rejected",
}


def _failure(result: RunResult) -> GitError:
    """Build the GitError for a failed command: the command and git's first stderr lines."""
    command = " ".join(result.argv)
    lines = [line for line in result.stderr.strip().splitlines() if line.strip()]
    detail = "\n".join(lines[:_STDERR_LINES]) or f"exit code {result.returncode}"
    return GitError(f"`{command}` failed: {detail}")


def _raise_on_timeout(result: RunResult, remote: str, timeout: float) -> None:
    """Raise the push's timeout `GitError` when the runner stopped `result` at its timeout."""
    if result.returncode == _TIMEOUT_RETURNCODE and "timed out after" in result.stderr:
        raise GitError(f"push to {remote} timed out after {timeout:g}s")


def _parse_porcelain(out: str) -> list[PushedRef]:
    """The ref lines of `git push --porcelain` output, in git's order.

    A ref line is `<flag>\t<from>:<to>\t<summary>`; a rejection's summary reads
    `[rejected] (<reason>)`, and the reason becomes the `detail`. Other lines
    ("To <url>", "Done") are skipped.
    """
    pushed: list[PushedRef] = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 3 or parts[0] not in _PUSH_STATUS or ":" not in parts[1]:
            continue
        status = _PUSH_STATUS[parts[0]]
        ref = parts[1].partition(":")[0]
        detail = ""
        if status == "rejected":
            summary = parts[2].strip()
            opening, closing = summary.find("("), summary.rfind(")")
            if 0 <= opening < closing:
                detail = summary[opening + 1 : closing]
            else:
                detail = summary or "rejected"
        pushed.append(PushedRef(ref, status, detail))
    return pushed


class LiveGit(Git):
    """`Git` backed by the `git` executable, run through a foundation `Runner`.

    Every call runs `git` with an argument list in the given folder; nothing goes
    through a shell. Expected negatives (unknown ref, missing file, nothing to commit,
    not a repo) return None, False or [] as the contract says; any other failure
    raises `GitError` naming the command and git's stderr.
    """

    def __init__(self, runner: Runner) -> None:
        self._runner = runner

    # --- helpers

    def _try(self, cwd: Path, *args: str) -> RunResult:
        """Run `git <args>` in `cwd` and return the result, whatever its exit code."""
        return self._runner.run(["git", *args], cwd=cwd)

    def _run(self, cwd: Path, *args: str) -> str:
        """Run `git <args>` in `cwd`; return stdout, or raise `GitError` on failure."""
        result = self._try(cwd, *args)
        if result.returncode != 0:
            raise _failure(result)
        return result.stdout

    def _resolve(self, root: Path, ref: str) -> str | None:
        """Full commit sha of `ref`, or None when it doesn't name a commit."""
        result = self._try(
            root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"
        )
        if result.returncode == 0:
            return result.stdout.strip() or None
        if result.returncode == 1:
            return None
        raise _failure(result)

    # --- repository

    def is_repo(self, path: Path) -> bool:
        if not path.is_dir():
            return False
        result = self._try(path, "rev-parse", "--is-inside-work-tree")
        return result.returncode == 0 and result.stdout.strip() == "true"

    def toplevel(self, path: Path) -> Path | None:
        if not path.is_dir():
            return None
        result = self._try(path, "rev-parse", "--show-toplevel")
        if result.returncode != 0:
            return None
        top = result.stdout.strip()
        return Path(top) if top else None

    def init(self, path: Path, branch: str) -> None:
        self._run(path, "init", "--quiet")
        # symbolic-ref instead of `init -b` so older gits name the branch too.
        self._run(path, "symbolic-ref", "HEAD", f"refs/heads/{branch}")

    def current_branch(self, root: Path) -> str | None:
        result = self._try(root, "symbolic-ref", "--short", "--quiet", "HEAD")
        if result.returncode == 0:
            return result.stdout.strip() or None
        if result.returncode == 1:  # detached HEAD
            return None
        raise _failure(result)

    def head(self, root: Path, ref: str = "HEAD") -> str | None:
        return self._resolve(root, ref)

    def is_clean(self, root: Path) -> bool:
        out = self._run(root, "status", "--porcelain", "--untracked-files=normal")
        return out.strip() == ""

    # --- branches

    def branch_exists(self, root: Path, name: str) -> bool:
        result = self._try(
            root, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}"
        )
        if result.returncode == 0:
            return True
        if result.returncode == 1:
            return False
        raise _failure(result)

    def create_branch(
        self, root: Path, name: str, start: str, switch: bool = True
    ) -> None:
        if switch:
            self._run(root, "switch", "--quiet", "--no-guess", "-c", name, start)
        else:
            self._run(root, "branch", name, start)

    def switch(self, root: Path, name: str) -> None:
        self._run(root, "switch", "--quiet", "--no-guess", name)

    # --- commits and tags

    def commit_all(self, root: Path, message: str) -> str | None:
        self._run(root, "add", "-A")
        staged = self._run(root, "status", "--porcelain", "--untracked-files=no")
        # A merge in progress always concludes as a merge commit, even when the merged
        # tree equals HEAD (git commits it without `--allow-empty` while MERGE_HEAD exists).
        if staged.strip() == "" and self._resolve(root, "MERGE_HEAD") is None:
            return None
        self._run(root, "commit", "--quiet", "-m", message)
        return self._resolve(root, "HEAD")

    def tag(self, root: Path, name: str, ref: str = "HEAD") -> None:
        self._run(root, "tag", name, ref)

    def tags(self, root: Path, pattern: str = "*") -> list[str]:
        out = self._run(root, "tag", "--list", pattern)
        return sorted(line for line in out.splitlines() if line)

    def changed_paths(self, root: Path, a: str, b: str) -> list[str]:
        out = self._run(
            root,
            "diff",
            "--name-only",
            "--no-renames",
            "--no-ext-diff",
            "-z",
            a,
            b,
            "--",
        )
        return sorted(path for path in out.split("\0") if path)

    def show_file(self, root: Path, ref: str, path: str) -> str | None:
        result = self._try(root, "cat-file", "blob", f"{ref}:{path}")
        if result.returncode == 0:
            return result.stdout
        # A bad ref is an error; a good ref without the file is the expected "missing".
        if self._resolve(root, ref) is None:
            raise _failure(result)
        return None

    def parents(self, root: Path, ref: str) -> list[str]:
        out = self._run(root, "rev-list", "--parents", "--max-count=1", ref, "--")
        shas = out.split()
        return shas[1:]

    # --- repo setup

    def submodules(self, root: Path) -> list[str]:
        if not (root / ".gitmodules").is_file():
            return []
        result = self._try(
            root,
            "config",
            "--file",
            ".gitmodules",
            "--get-regexp",
            r"^submodule\..*\.path$",
        )
        if result.returncode == 1:  # no matching keys
            return []
        if result.returncode != 0:
            raise _failure(result)
        paths = []
        for line in result.stdout.splitlines():
            _, _, value = line.partition(" ")
            if value:
                paths.append(value)
        return sorted(paths)

    def active_hooks(self, root: Path) -> list[str]:
        # --git-path honours core.hooksPath; the answer may be relative to `root`.
        hooks = root / self._run(root, "rev-parse", "--git-path", "hooks").strip()
        if not hooks.is_dir():
            return []
        return sorted(
            entry.name
            for entry in hooks.iterdir()
            if entry.is_file()
            and not entry.name.endswith(".sample")
            and os.access(entry, os.X_OK)
        )

    # --- merging (feature merge-queue-and-night-run)

    def merge(self, root: Path, ref: str) -> list[str]:
        if self.is_ancestor(root, ref, "HEAD"):
            raise GitError(f"`git merge {ref}` refused: {ref} is already merged")
        result = self._try(root, "merge", "--no-ff", "--no-commit", "--quiet", ref)
        conflicted = self._unmerged(root)
        if result.returncode != 0 and not conflicted:
            raise _failure(result)
        return conflicted

    def _unmerged(self, root: Path) -> list[str]:
        """Paths git left unmerged in the index, sorted."""
        out = self._run(root, "diff", "--name-only", "--diff-filter=U", "-z")
        return sorted({path for path in out.split("\0") if path})

    def abort_merge(self, root: Path) -> None:
        if self._resolve(root, "MERGE_HEAD") is None:
            return
        self._run(root, "merge", "--abort")

    def merge_text(
        self, root: Path, base: str, ours: str, theirs: str
    ) -> tuple[str, bool]:
        # The three texts go to temporary files outside the repo, so it stays untouched.
        with tempfile.TemporaryDirectory(prefix="bull-merge-") as folder:
            paths = {}
            for name, text in (("ours", ours), ("base", base), ("theirs", theirs)):
                path = Path(folder) / name
                path.write_text(text, encoding="utf-8")
                paths[name] = str(path)
            result = self._try(
                root,
                "merge-file",
                "-p",
                "-L",
                "ours",
                "-L",
                "base",
                "-L",
                "theirs",
                paths["ours"],
                paths["base"],
                paths["theirs"],
            )
        # merge-file exits with the number of conflicts (capped at 127); higher is an error.
        if result.returncode == 0:
            return result.stdout, True
        if 0 < result.returncode <= _MAX_CONFLICT_EXIT:
            return result.stdout, False
        raise _failure(result)

    def fast_forward(self, root: Path, branch: str, to: str) -> None:
        old = self._resolve(root, f"refs/heads/{branch}")
        if old is None:
            raise GitError(f"`git fast-forward {branch}` failed: no branch {branch}")
        new = self._resolve(root, to)
        if new is None:
            raise GitError(f"`git fast-forward {branch} {to}` failed: unknown ref {to}")
        if not self.is_ancestor(root, old, new):
            raise GitError(
                f"`git fast-forward {branch} {to}` refused: not a fast-forward"
            )
        if self.current_branch(root) == branch:
            self._run(root, "merge", "--ff-only", "--quiet", new)
            return
        elsewhere = self._checked_out_elsewhere(root, branch)
        if elsewhere is not None:
            # The branch is checked out in another worktree: merge there, so its
            # files follow; a folder with changes is left alone.
            if not self.is_clean(elsewhere):
                raise GitError(
                    f"`git fast-forward {branch} {to}` refused: "
                    f"{branch} is checked out with changes in {elsewhere}"
                )
            self._run(elsewhere, "merge", "--ff-only", "--quiet", new)
        else:
            # The old value makes update-ref a compare-and-swap: never a forced move.
            self._run(
                root,
                "update-ref",
                "-m",
                f"bull: fast-forward to {to}",
                f"refs/heads/{branch}",
                new,
                old,
            )

    def _checked_out_elsewhere(self, root: Path, branch: str) -> Path | None:
        """The folder of another worktree that has `branch` checked out, or None."""
        for worktree in self.worktrees(root):
            if worktree.branch == branch:
                return worktree.path
        return None

    def is_ancestor(self, root: Path, a: str, b: str) -> bool:
        result = self._try(root, "merge-base", "--is-ancestor", a, b)
        if result.returncode == 0:
            return True
        if result.returncode == 1:
            return False
        raise _failure(result)

    def merge_base(self, root: Path, a: str, b: str) -> str | None:
        result = self._try(root, "merge-base", a, b)
        if result.returncode == 0:
            return result.stdout.strip() or None
        if result.returncode == 1:  # no common ancestor
            return None
        raise _failure(result)

    def stage(self, root: Path, paths: Sequence[str]) -> None:
        if not paths:
            return
        self._run(root, "add", "--", *paths)

    def dirty_paths(self, root: Path) -> list[str]:
        out = self._run(root, "status", "--porcelain=v1", "-z", "--untracked-files=all")
        # Each entry is "XY <path>\0"; a rename or copy (X or Y is R/C) is followed by
        # its original path as one more NUL-terminated field. Porcelain paths are
        # relative to the repository root and use "/" separators.
        fields = out.split("\0")
        paths: set[str] = set()
        index = 0
        while index < len(fields):
            entry = fields[index]
            index += 1
            if len(entry) < 4:  # the empty field after the final NUL
                continue
            status, path = entry[:2], entry[3:]
            paths.add(path)
            if "R" in status or "C" in status:
                if index < len(fields) and fields[index]:
                    paths.add(fields[index])
                index += 1
        return sorted(paths)

    # --- parking (feature park-and-unpark)

    def operation_in_progress(self, root: Path) -> str | None:
        # --git-path resolves each marker in this worktree's own git folder; the
        # answers may be relative to `root`. A rebase is checked first: it is the
        # outermost operation when it stops on a commit.
        markers = (
            ("rebase", "rebase-merge"),
            ("rebase", "rebase-apply"),
            ("merge", "MERGE_HEAD"),
            ("cherry-pick", "CHERRY_PICK_HEAD"),
            ("revert", "REVERT_HEAD"),
        )
        args: list[str] = []
        for _, name in markers:
            args += ["--git-path", name]
        out = self._run(root, "rev-parse", *args)
        paths = out.splitlines()
        if len(paths) != len(markers):
            raise GitError(
                f"`git rev-parse --git-path` gave unexpected output: {out!r}"
            )
        for (operation, _), path in zip(markers, paths, strict=True):
            if (root / path).exists():
                return operation
        return None

    def stash_push(self, root: Path, message: str) -> bool:
        if self.is_clean(root):
            return False
        self._run(
            root, "stash", "push", "--include-untracked", "--quiet", "-m", message
        )
        return True

    def find_stash(self, root: Path, message: str) -> str | None:
        # One entry per line: "<ref>\0<reflog subject>"; the subject is
        # "On <branch>: <message>" (branch names never contain ":").
        out = self._run(root, "stash", "list", "--format=%gd%x00%gs")
        for line in out.splitlines():  # newest first
            ref, _, subject = line.partition("\0")
            _, sep, stored = subject.partition(": ")
            if sep and stored == message:
                return ref
        return None

    def stash_pop(self, root: Path, ref: str) -> None:
        # git keeps the entry whenever the pop fails, so a failure loses nothing.
        self._run(root, "stash", "pop", "--quiet", "--index", ref)

    # --- worktrees (feature night-run)

    def common_dir(self, root: Path) -> Path:
        # git answers relative to `root` from the main folder, absolute from a worktree.
        out = self._run(root, "rev-parse", "--git-common-dir").strip()
        if not out:
            raise GitError(
                "`git rev-parse --git-common-dir` gave unexpected output: ''"
            )
        return Path(os.path.abspath(root / out))

    def worktrees(self, root: Path) -> list[Worktree]:
        # Porcelain: one block per worktree, separated by blank lines, main folder
        # first: "worktree <path>", "HEAD <sha>", then "branch refs/heads/<name>",
        # "detached" or "bare", plus optional "locked"/"prunable" lines.
        out = self._run(root, "worktree", "list", "--porcelain")
        found: list[Worktree] = []
        for block in out.split("\n\n"):
            path: str | None = None
            head: str | None = None
            branch: str | None = None
            for line in block.splitlines():
                key, _, value = line.partition(" ")
                if key == "worktree":
                    path = value
                elif key == "HEAD":
                    head = value or None
                elif key == "branch":
                    branch = value.removeprefix("refs/heads/") or None
            if path is not None:
                found.append(Worktree(Path(path), head, branch))
        return found

    def worktree_add(self, root: Path, path: Path, start: str) -> None:
        if path.exists():
            raise GitError(f"`git worktree add {path}` refused: {path} already exists")
        self._run(root, "worktree", "add", "--quiet", "--detach", str(path), start)

    def worktree_remove(self, root: Path, path: Path) -> None:
        target = path.resolve()
        listed = [w for w in self.worktrees(root) if w.path.resolve() == target]
        if not listed:
            return
        # Never --force: git refuses a worktree with changes, and nothing is removed.
        self._run(root, "worktree", "remove", str(listed[0].path))
        self._run(root, "worktree", "prune")

    # --- pushing (feature push-after-merge)

    def remotes(self, root: Path) -> list[str]:
        out = self._run(root, "remote")
        return sorted(line.strip() for line in out.splitlines() if line.strip())

    def push_remote(self, root: Path, branch: str) -> str | None:
        result = self._try(root, "config", "--get", f"branch.{branch}.remote")
        if result.returncode not in (0, 1):  # 1: the key is not set
            raise _failure(result)
        configured = result.stdout.strip() if result.returncode == 0 else ""
        # Used as it is (a remote name or a URL, listed or not): git reports an
        # unknown one when the push runs. "." means the branch tracks a local
        # branch: no remote of its own.
        if configured and configured != ".":
            return configured
        return "origin" if "origin" in self.remotes(root) else None

    def _push_env(self, root: Path, remote: str, timeout: float) -> dict[str, str]:
        """The environment for a push that never waits for a password or a passphrase.

        `GIT_TERMINAL_PROMPT=0` always. `GIT_SSH_COMMAND="ssh -o BatchMode=yes"`
        only when no ssh is chosen already: `GIT_SSH_COMMAND` (passed on as it
        is), `GIT_SSH` or the repo's `core.sshCommand`. The config lookup is part
        of the push: it shares its timeout, exit 1 means unset, and any other
        failure is a `GitError`.
        """
        env = {"GIT_TERMINAL_PROMPT": "0"}
        chosen = os.environ.get("GIT_SSH_COMMAND")
        if chosen:
            env["GIT_SSH_COMMAND"] = chosen
            return env
        if os.environ.get("GIT_SSH"):
            return env
        result = self._runner.run(
            ["git", "config", "--get", "core.sshCommand"], cwd=root, timeout=timeout
        )
        _raise_on_timeout(result, remote, timeout)
        if result.returncode not in (0, 1):  # 1: the key is not set
            raise _failure(result)
        if result.returncode == 1 or not result.stdout.strip():
            env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"
        return env

    def push(
        self, root: Path, remote: str, refs: Sequence[str], timeout: float
    ) -> list[PushedRef]:
        if not refs:
            return []
        # Plain `<ref>:<ref>` refspecs and no --force: the remote only ever
        # fast-forwards or gains new refs; anything else comes back rejected.
        refspecs = [f"{ref}:{ref}" for ref in refs]
        env = self._push_env(root, remote, timeout)
        # --atomic: the remote takes every ref or none, so a rejected branch
        # never leaves its tags pushed on their own.
        result = self._runner.run(
            ["git", "push", "--porcelain", "--atomic", remote, *refspecs],
            cwd=root,
            env=env,
            timeout=timeout,
        )
        _raise_on_timeout(result, remote, timeout)
        pushed = _parse_porcelain(result.stdout)
        if result.returncode != 0 and not pushed:
            raise _failure(result)
        return pushed
