"""The night worktree: leftover check, creation with its night branch, removal.

Steps 5, 6 and 11 of the night run (feature night-run), and the git half of closing a fix
the night session left open (step 8). The runner calls these in order; the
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
_FEATURE_PREFIX = "feature/"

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


def open_fix(
    git: Git, path: Path, night: str, active: str | None, aside: str | None
) -> tuple[bool, str | None]:
    """Step 8's check: whether the session left a fix open in the worktree, and its slug.

    A fix is open when the worktree is no longer on the night branch, or a feature is still
    set aside (`aside`, from the record). The slug comes from the branch (`feature/<slug>/...`),
    else from the worktree's active feature (`active`) when it isn't the set-aside one; None
    when neither names a feature. Raises `GitError` when git fails.
    """
    branch = git.current_branch(path)
    if branch == night and aside is None:
        return False, None
    if branch is not None and branch.startswith(_FEATURE_PREFIX):
        slug = branch[len(_FEATURE_PREFIX) :].split("/", 1)[0]
        if slug:
            return True, slug
    if active is not None and active != aside:
        return True, active
    return True, None


def leave_open_fix(git: Git, path: Path, night: str, slug: str | None) -> None:
    """Step 8's close, git half: commit the fix's leftover work, then switch to the night branch.

    Work left uncommitted off the night branch is committed `wip(night): <slug> cut off
    mid-fix` first, the way `night ask` keeps it. Raises `GitError` when git fails.
    """
    if git.current_branch(path) == night:
        return
    if not git.is_clean(path):
        git.commit_all(path, f"wip(night): {slug or 'a fix'} cut off mid-fix")
    git.switch(path, night)
