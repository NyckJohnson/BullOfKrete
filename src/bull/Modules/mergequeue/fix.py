"""`bull queue fix`: reopening a queued feature so it can be fixed and accepted again.

Also holds `merge_bookkeeping`, the bookkeeping-file step of a merge that both `bull queue run`
and `bull queue fix` take while git's merge is in progress.
"""

from __future__ import annotations

import json
from pathlib import Path

from bull.Modules.features.Contracts import (
    Backlog,
    FeatureCycle,
    FeatureResumer,
    ItemState,
    ResumeResult,
)
from bull.Modules.foundation.Contracts import AppLayout, BullError, Files
from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.mergequeue.Contracts import Bookkeeping, FixResult, MergedFile
from bull.Modules.status.Contracts import Refs, StatusStore

ACCEPTED_CHECKPOINT = "app-accepted"


def relative(app: AppLayout, path: Path) -> str:
    """`path` (under the app root) as the repo-relative POSIX path git uses."""
    return path.relative_to(app.root).as_posix()


def merge_bookkeeping(
    app: AppLayout,
    git: Git,
    bookkeeping: Bookkeeping,
    ours: str,
    theirs: str,
) -> tuple[dict[str, str], tuple[str, ...]]:
    """Merge every bookkeeping path of `ours` and `theirs`; return the texts and conflicts.

    The base version comes from their merge base. The memo is merged first, and every other
    path is given the merged memo. Nothing is written: the caller decides.
    """
    merged = _merge_bookkeeping_files(app, git, bookkeeping, ours, theirs)
    texts = {path: m.text for path, m in merged.items()}
    conflicts = tuple(c for m in merged.values() for c in m.conflicts)
    return texts, conflicts


def _merge_bookkeeping_files(
    app: AppLayout,
    git: Git,
    bookkeeping: Bookkeeping,
    ours: str,
    theirs: str,
) -> dict[str, MergedFile]:
    """`merge_bookkeeping`, keeping each path's own merge result (memo first)."""
    root = app.root
    memo_path = relative(app, app.memo_file)
    paths = bookkeeping.paths()
    ordered = sorted(paths, key=lambda p: p != memo_path)  # stable: the memo first
    base_ref = git.merge_base(root, ours, theirs)
    results: dict[str, MergedFile] = {}
    memo: str | None = None
    for path in ordered:
        base = git.show_file(root, base_ref, path) if base_ref is not None else None
        merged = bookkeeping.merge(
            path,
            base,
            git.show_file(root, ours, path),
            git.show_file(root, theirs, path),
            None if path == memo_path else memo,
        )
        if path == memo_path:
            memo = merged.text
        results[path] = merged
    return results


def queued_slugs(cycle: FeatureCycle) -> list[str]:
    """The slugs in the merge queue, in queue order."""
    return [item.slug for item in cycle.merge_queue()]


def _removed_but_accepted(
    slug: str, *, app: AppLayout, git: Git, backlog: Backlog, branch: str
) -> bool:
    """Whether `slug` was taken out of the queue by `bull queue remove`.

    That is: abandoned in the trunk's backlog, while `branch` exists and its own backlog still
    has the item `accepted`. A missing or unreadable branch backlog counts as no.
    """
    item = next((i for i in backlog.items() if i.slug == slug), None)
    if item is None or item.state is not ItemState.ABANDONED:
        return False
    if not git.branch_exists(app.root, branch):
        return False
    text = git.show_file(app.root, branch, relative(app, app.backlog_file))
    if text is None:
        return False
    try:
        data = json.loads(text)
    except ValueError:
        return False
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return False
    return any(
        isinstance(entry, dict)
        and entry.get("slug") == slug
        and entry.get("state") == ItemState.ACCEPTED.value
        for entry in items
    )


def fix_queued(
    slug: str,
    *,
    app: AppLayout,
    git: Git,
    files: Files,
    refs: Refs,
    store: StatusStore,
    backlog: Backlog,
    cycle: FeatureCycle,
    bookkeeping: Bookkeeping,
) -> FixResult:
    """Reopen queued feature `slug` (called by `LiveMergeQueue.fix`).

    On the trunk and on the feature branch: the item becomes `active` and the feature is
    resumed at stage 6, committed. Then the trunk is merged into the feature branch, with the
    bookkeeping files written by bull. Other conflicts leave the merge in progress, with the
    bookkeeping files that merged cleanly staged, and are returned in `FixResult.conflicts`. A `BullError` from the bookkeeping step aborts the
    merge before it propagates.

    Raises `BullError` (before any write) off the trunk, on a dirty tree, before the app is
    accepted, during an adoption, while a feature is active, for a slug not in the merge queue
    or when its branch is missing. A slug `bull queue remove` took out (abandoned on the trunk,
    still `accepted` in its branch's own backlog) counts as queued.
    """
    root = app.root
    trunk = refs.trunk()
    current = git.current_branch(root)
    if current != trunk:
        raise BullError(
            f"You are on {current or 'a detached HEAD'}; the merge queue works on {trunk}.",
            f"switch to {trunk} first (`git switch {trunk}`)",
        )
    if not git.is_clean(root):
        raise BullError("The tree has uncommitted changes.", "commit first")
    status = store.load()
    if ACCEPTED_CHECKPOINT not in status.app.checkpoints:
        raise BullError(
            "The app is not accepted yet.",
            "finish the first build (`bull status next`)",
        )
    if status.adoption is not None:
        raise BullError("An adoption is in progress.", "finish the adoption first")
    if status.feature is not None:
        active = status.feature.slug
        raise BullError(
            f"Feature {active} is active.", f"finish or accept {active} first"
        )
    branch = f"feature/{slug}/main"
    if slug not in queued_slugs(cycle) and not _removed_but_accepted(
        slug, app=app, git=git, backlog=backlog, branch=branch
    ):
        raise BullError(f"{slug} is not in the merge queue.", "see `bull queue`")
    if not git.branch_exists(root, branch):
        raise BullError(f"branch {branch} is missing.", "see `git branch --list`")

    message = f"chore: fix queued feature {slug}"
    backlog.set_state(slug, ItemState.ACTIVE)
    store.resume_feature(slug)
    git.commit_all(root, message)

    git.switch(root, branch)
    backlog.set_state(slug, ItemState.ACTIVE)
    store.resume_feature(slug)
    git.commit_all(root, message)

    git_conflicts = git.merge(root, trunk)
    try:
        merged = _merge_bookkeeping_files(app, git, bookkeeping, branch, trunk)
    except BullError:
        git.abort_merge(root)  # nothing written yet: leave no half-done merge behind
        raise
    for path, file in merged.items():
        files.write_atomic(root / path, file.text)
    others = [p for p in git_conflicts if p not in merged]
    conflicts = (*others, *(c for f in merged.values() for c in f.conflicts))
    if not conflicts:
        git.commit_all(root, f"Merge {trunk} into {branch}")
    else:
        # The merge stays in progress: mark the files bull resolved as resolved, so only
        # what is truly left shows as conflicted.
        resolved = [path for path, f in merged.items() if not f.conflicts]
        if resolved:
            git.stage(root, resolved)
    return FixResult(slug, branch, conflicts)


class LiveFeatureResumer(FeatureResumer):
    """Resumes a set-aside feature (feature reopen-finished-units)."""

    def __init__(
        self,
        app: AppLayout,
        git: Git,
        files: Files,
        refs: Refs,
        store: StatusStore,
        backlog: Backlog,
        bookkeeping: Bookkeeping,
    ) -> None:
        self._app = app
        self._git = git
        self._files = files
        self._refs = refs
        self._store = store
        self._backlog = backlog
        self._bookkeeping = bookkeeping

    def resume(self, slug: str) -> ResumeResult:
        raise NotImplementedError(
            f"{type(self).__name__}.resume (feature reopen-finished-units)"
        )
