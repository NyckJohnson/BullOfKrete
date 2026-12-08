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
from bull.Modules.status.Contracts import Refs, StatusStore, Track

ACCEPTED_CHECKPOINT = "app-accepted"

# The feature track's bounds, as the status spec defines them (its contract exposes no
# constants): stages 0 to 6 exist, but a feature is started at stage 1.
_FIRST_FEATURE_STAGE = 1
_LAST_STAGE = 6
_FEATURE_ACCEPTED = "accepted"
_FEATURE_CHECKPOINTS = frozenset(
    {
        "outline-approved",
        "setup",
        "skeleton",
        "ui-approved",
        ACCEPTED_CHECKPOINT,
        _FEATURE_ACCEPTED,
    }
)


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


def _check_trunk_ready(
    app: AppLayout,
    git: Git,
    refs: Refs,
    store: StatusStore,
    *,
    runs_on: str = "the merge queue works on",
) -> str:
    """Refuse unless on a clean, accepted trunk with no adoption and no active feature.

    `runs_on` is the phrase naming the command in the off-the-trunk refusal
    ("You are on <branch>; <runs_on> <trunk>."). Returns the trunk's name.
    Raises `BullError` otherwise; nothing is written.
    """
    root = app.root
    trunk = refs.trunk()
    current = git.current_branch(root)
    if current != trunk:
        raise BullError(
            f"You are on {current or 'a detached HEAD'}; {runs_on} {trunk}.",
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
    return trunk


def _merge_trunk_into(
    branch: str,
    *,
    app: AppLayout,
    git: Git,
    files: Files,
    bookkeeping: Bookkeeping,
    trunk: str,
) -> tuple[str, ...]:
    """Merge `trunk` into the checked-out `branch`, as `bull queue fix` and resume do.

    bull writes the bookkeeping files itself (`branch` as ours, `trunk` as theirs). With no
    conflicts left, the merge is committed `Merge <trunk> into <branch>`. Otherwise it stays in
    progress, the bookkeeping files that merged cleanly are staged, and the remaining conflicts
    (other paths, then bookkeeping sections) are returned. A `BullError` from the bookkeeping
    step aborts the merge before it propagates.
    """
    root = app.root
    git_conflicts = git.merge(root, trunk)
    try:
        merged = _merge_bookkeeping_files(app, git, bookkeeping, branch, trunk)
    except BullError:
        git.abort_merge(root)  # nothing written yet: leave no half-done merge behind
        raise
    status_path = relative(app, app.status_file)
    for path, file in merged.items():
        if path == status_path:
            data = _with_trunk_parked(app, git, trunk, file.text)
            if data is not None:
                files.write_json(root / path, data)
                continue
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
    return conflicts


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
    trunk = _check_trunk_ready(app, git, refs, store)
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

    conflicts = _merge_trunk_into(
        branch, app=app, git=git, files=files, bookkeeping=bookkeeping, trunk=trunk
    )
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
        """Make set-aside feature `slug` active again at the stage it stopped.

        On the trunk: the item becomes `active` and the feature is resumed with the track read
        from the branch's own `.bull/status.json`, committed `chore: resume feature <slug>`.
        Then switches to `feature/<slug>/main` and merges the trunk in as `bull queue fix`
        does; remaining conflicts are returned with the merge left in progress.

        Raises `BullError` (before any change) off the trunk, on a dirty tree, before the app
        is accepted, during an adoption, while a feature is active, for an unknown slug or one
        not `abandoned` on the trunk, when the branch is missing, when the branch's own
        backlog item is not `active`, or when its status does not hold active feature `slug`
        with a valid track (stage 1 to 6, feature checkpoints only, not `accepted`).
        A `BullError` from the bookkeeping merge aborts the merge before it propagates.
        """
        app, git = self._app, self._git
        root = app.root
        trunk = _check_trunk_ready(
            app, git, self._refs, self._store, runs_on="`bull feature resume` runs on"
        )
        item = next((i for i in self._backlog.items() if i.slug == slug), None)
        if item is None:
            raise BullError(f"There is no feature {slug}.", "see `bull feature list`")
        if item.state is ItemState.QUEUED:
            raise BullError(
                f"{slug} was never started.",
                f"start it with `bull feature start {slug}`",
            )
        if item.state is not ItemState.ABANDONED:
            raise BullError(
                f"{slug} is {item.state.value}, not set aside.",
                "only an abandoned feature can be resumed",
            )
        branch = f"feature/{slug}/main"
        if not git.branch_exists(root, branch):
            raise BullError(f"branch {branch} is missing.", "see `git branch --list`")
        branch_state = _branch_item_state(app, git, branch, slug)
        if branch_state == ItemState.ACCEPTED.value:
            raise BullError(
                f"{slug} was accepted: use `bull queue fix {slug}`.",
                f"run `bull queue fix {slug}`",
            )
        if branch_state != ItemState.ACTIVE.value:
            raise BullError(
                f"{branch} does not have {slug} active in its backlog.",
                "check the branch's `.bull/backlog.json`",
            )
        track = _branch_track(app, git, branch, slug)

        self._backlog.set_state(slug, ItemState.ACTIVE)
        self._store.resume_feature(slug, track)
        git.commit_all(root, f"chore: resume feature {slug}")

        git.switch(root, branch)
        conflicts = _merge_trunk_into(
            branch,
            app=app,
            git=git,
            files=self._files,
            bookkeeping=self._bookkeeping,
            trunk=trunk,
        )
        return ResumeResult(slug, branch, track.stage, conflicts)


def _with_trunk_parked(
    app: AppLayout, git: Git, trunk: str, merged_text: str
) -> dict[str, object] | None:
    """The merged status with `parked` taken from `trunk`, or None to keep `merged_text`.

    Parking follows the trunk: the branch's own `parked` is stale once the trunk has parked or
    unparked since. A missing trunk file, an unreadable one or a missing field counts as null.
    Returns None (keep the merged text as it is) when the merged text is not a JSON object, or
    when its `parked` already equals the trunk's, so nothing is reformatted for no reason.
    """
    try:
        data = json.loads(merged_text)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    trunk_data = _load_json_at(app, git, trunk, app.status_file)
    parked = trunk_data.get("parked") if isinstance(trunk_data, dict) else None
    if "parked" in data and data["parked"] == parked:
        return None
    if "parked" not in data and parked is None:
        return None
    data["parked"] = parked
    return data


def _load_json_at(app: AppLayout, git: Git, ref: str, path: Path) -> object:
    """The JSON value of `path` at `ref`, or None when it is missing or unreadable."""
    text = git.show_file(app.root, ref, relative(app, path))
    if text is None:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def _branch_item_state(app: AppLayout, git: Git, branch: str, slug: str) -> str | None:
    """The state of `slug` in `branch`'s own backlog, or None if it cannot be read."""
    data = _load_json_at(app, git, branch, app.backlog_file)
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return None
    for entry in items:
        if isinstance(entry, dict) and entry.get("slug") == slug:
            state = entry.get("state")
            return state if isinstance(state, str) else None
    return None


def _branch_track(app: AppLayout, git: Git, branch: str, slug: str) -> Track:
    """The track of active feature `slug` in `branch`'s own `.bull/status.json`.

    Raises `BullError` when the file is missing or unreadable, holds no active feature `slug`
    with a well-formed stage and checkpoints, has the feature `accepted`, a stage outside 1 to
    6, or a checkpoint that is not a feature checkpoint.
    """
    data = _load_json_at(app, git, branch, app.status_file)
    feature = data.get("feature") if isinstance(data, dict) else None
    if not isinstance(feature, dict) or feature.get("slug") != slug:
        raise BullError(
            f"{branch}'s .bull/status.json does not hold active feature {slug}.",
            "check the branch's `.bull/status.json`",
        )
    stage = feature.get("stage")
    checkpoints = feature.get("checkpoints", [])
    if (
        not isinstance(stage, int)
        or isinstance(stage, bool)
        or not isinstance(checkpoints, list)
        or not all(isinstance(c, str) for c in checkpoints)
    ):
        raise BullError(
            f"{branch}'s .bull/status.json has an unreadable feature track.",
            "check the branch's `.bull/status.json`",
        )
    if _FEATURE_ACCEPTED in checkpoints:
        raise BullError(
            f"{branch}'s .bull/status.json has {slug} accepted.",
            f"run `bull queue fix {slug}`",
        )
    if not _FIRST_FEATURE_STAGE <= stage <= _LAST_STAGE:
        raise BullError(
            f"{branch}'s .bull/status.json has feature stage {stage}, "
            f"not {_FIRST_FEATURE_STAGE} to {_LAST_STAGE}.",
            "check the feature branch's `.bull/status.json`",
        )
    unknown = [c for c in checkpoints if c not in _FEATURE_CHECKPOINTS]
    if unknown:
        raise BullError(
            f"{branch}'s .bull/status.json has unknown feature checkpoints: "
            f"{', '.join(unknown)}.",
            "check the feature branch's `.bull/status.json`",
        )
    return Track(stage, tuple(checkpoints))
