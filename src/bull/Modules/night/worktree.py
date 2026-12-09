"""The night worktree: leftover check, creation with its night branch, removal.

Steps 5, 6 and 11 of the night run (feature night-run). The runner calls these in order; the
worktree lives in `<user data dir>/night/<folder>-<hash>`, outside the app folder, and its
night branch is never deleted.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date
from pathlib import Path

from bull.Modules.foundation.Contracts import Layouts
from bull.Modules.gitrepo.Contracts import Git, GitError

_ODD = re.compile(r"[^A-Za-z0-9_-]")
_HASH_DIGITS = 6

LEFTOVER_REASON = "a night worktree from an earlier night has uncommitted work"


def worktree_path(layouts: Layouts, app: Path) -> Path:
    """The app's night worktree folder: `<user data dir>/night/<folder>-<hash>`.

    The name follows appinit's tmux session name: the folder name with every character outside
    `A-Z a-z 0-9 _ -` replaced by `-`, then the first 6 hex digits of the SHA-256 of the app's
    absolute path, so two folders of the same name get different worktrees.
    """
    folder = _ODD.sub("-", app.name)
    digest = hashlib.sha256(str(app).encode()).hexdigest()[:_HASH_DIGITS]
    return layouts.user_data_dir() / "night" / f"{folder}-{digest}"


def clear_leftover(git: Git, app: Path, path: Path) -> bool:
    """Step 5: remove a clean leftover worktree at `path`; False when one with changes stays.

    A leftover is a worktree of the app's repo registered at `path` (a night that was cut off).
    Raises `GitError` when git fails.
    """
    if not any(_same(w.path, path) for w in git.worktrees(app)):
        return True
    if not git.is_clean(path):
        return False
    git.worktree_remove(app, path)
    return True


def add_worktree(git: Git, app: Path, path: Path, trunk: str) -> None:
    """Step 6, first half: add the worktree at `path`, at the trunk. Raises `GitError`."""
    git.worktree_add(app, path, trunk)


def start_night_branch(git: Git, path: Path, trunk: str, day: date) -> str:
    """Step 6, second half: in the worktree, create the night branch and switch to it.

    The branch is `night/<YYYY-MM-DD>`, made from the trunk, or `-2`, `-3`, … when that name is
    taken; returns it. Raises `GitError` when git fails.
    """
    base = f"night/{day.isoformat()}"
    name = base
    n = 1
    while git.branch_exists(path, name):
        n += 1
        name = f"{base}-{n}"
    git.create_branch(path, name, trunk, switch=True)
    return name


def close_worktree(git: Git, app: Path, path: Path) -> tuple[Path | None, str | None]:
    """Step 11: remove the worktree when it is clean; returns (the kept path, the failure).

    A worktree with changes is kept (its path, no failure). A removal that fails keeps it too,
    with git's message as the failure. Never forces a removal; the night and queue branches
    stay. Raises `GitError` when git cannot tell whether the worktree is clean.
    """
    if not git.is_clean(path):
        return path, None
    try:
        git.worktree_remove(app, path)
    except GitError as e:
        return path, e.message
    return None, None


def _same(a: Path, b: Path) -> bool:
    return a == b or a.resolve() == b.resolve()
