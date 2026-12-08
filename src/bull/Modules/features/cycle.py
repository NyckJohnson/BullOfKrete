"""The feature cycle: start, plan, accept, abandon and the merge queue."""

from __future__ import annotations

import json
from dataclasses import replace

from bull.Modules.features.backlog import parse_backlog, read_backlog, write_backlog
from bull.Modules.features.Contracts import (
    BacklogItem,
    FeatureCycle,
    FeaturePlan,
    ItemState,
)
from bull.Modules.foundation.Contracts import (
    AppLayout,
    BullError,
    FileFormatError,
    Files,
)
from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.memo.Contracts import MemoReader
from bull.Modules.status.Contracts import ActiveFeature, Refs, StatusStore

_ACCEPTED_APP = "app-accepted"
_ACCEPTED_FEATURE = "accepted"
_FINAL_STAGE = 6


def _feature_branch(slug: str) -> str:
    return f"feature/{slug}/main"


class LiveFeatureCycle(FeatureCycle):
    """Moves one backlog item through the feature cycle.

    The cycle writes `backlog.json` itself (through the shared helpers in `backlog.py`),
    because the `Backlog` protocol cannot change an item's state. Every refusal is a
    `BullError` raised before anything is changed.
    """

    def __init__(
        self,
        app: AppLayout,
        files: Files,
        git: Git,
        memo: MemoReader,
        store: StatusStore,
        refs: Refs,
    ) -> None:
        self._app = app
        self._files = files
        self._git = git
        self._memo = memo
        self._store = store
        self._refs = refs

    # --- helpers ---------------------------------------------------------------------

    def _active_feature(self) -> ActiveFeature:
        feature = self._store.load().feature
        if feature is None:
            raise BullError("No feature is active.", "Run `bull feature start`.")
        return feature

    def _require_branch(self, branch: str, fix: str) -> None:
        current = self._git.current_branch(self._app.root)
        if current != branch:
            raise BullError(f"Not on `{branch}` (on `{current or 'no branch'}`).", fix)

    def _set_state(
        self,
        items: list[BacklogItem],
        slug: str,
        state: ItemState,
        base: str | None = None,
    ) -> tuple[list[BacklogItem], BacklogItem]:
        """`items` with `slug` set to `state` (and its `from` to `base`, when given),
        and the changed item.

        Raises `BullError` when `slug` isn't in the backlog.
        """
        for n, item in enumerate(items):
            if item.slug == slug:
                changed = replace(
                    item, state=state, base=item.base if base is None else base
                )
                return [*items[:n], changed, *items[n + 1 :]], changed
        raise BullError(
            f"Feature {slug!r} is not in the backlog.", "Run `bull feature list`."
        )

    # --- start -----------------------------------------------------------------------

    def start(
        self, slug: str | None = None, base: str | None = None, tweak: bool = False
    ) -> BacklogItem:
        """Starts `slug` (default: the first queued item that is not a tweak) on the trunk.

        With `tweak`, `slug` must be a queued tweak item, `base` must be absent, and the
        feature is recorded as a stand-alone tweak; a tweak item started without
        `tweak` is refused. With `base`, the item records it as its `from`, and the
        feature branch is created from `feature/<base>/main`, where the same item and
        status changes are committed.
        Raises `BullError` (before any write) when the app, branch, tree or backlog
        don't allow a start, or `base` is not in the merge queue.
        """
        root = self._app.root
        status = self._store.load()
        # Adoption first: an adoption in progress has no `app-accepted` yet, so checking
        # acceptance first would hide the adoption refusal.
        if status.adoption is not None:
            raise BullError(
                "An adoption is in progress; a feature can start after the adoption finishes.",
                "Finish or abandon the adoption first.",
            )
        if _ACCEPTED_APP not in status.app.checkpoints:
            raise BullError(
                "Features start only after the app is accepted.",
                "Finish the app's stage 6 first.",
            )
        if status.feature is not None:
            raise BullError(
                f"Feature {status.feature.slug!r} is already active.",
                "Accept or abandon it first.",
            )
        trunk = self._refs.trunk()
        self._require_branch(trunk, f"Run `git switch {trunk}`.")
        if not self._git.is_clean(root):
            raise BullError(
                "The working tree has uncommitted changes.", "Commit or stash them."
            )

        items = read_backlog(self._app, self._files)
        queued = [i for i in items if i.state is ItemState.QUEUED]
        if slug is None:
            # Tweak items start only through `bull tweak start`.
            plain = [i for i in queued if not i.tweak]
            if not plain:
                raise BullError(
                    "No feature is queued.", 'Run `bull feature add "<Title>: <desc>"`.'
                )
            slug = plain[0].slug
        chosen = next((i for i in queued if i.slug == slug), None)
        if chosen is None:
            raise BullError(f"No queued feature {slug!r}.", "Run `bull feature list`.")
        if tweak and not chosen.tweak:
            raise BullError(f"{slug} is not a tweak.", "Run `bull feature start`.")
        if not tweak and chosen.tweak:
            raise BullError(
                f"{slug} is a tweak: start it with `bull tweak start`.",
                "Run `bull tweak start`.",
            )
        if tweak and base is not None:
            raise BullError(
                "A tweak starts from the trunk, not from a queued feature.",
                "Run `bull tweak start` without a base.",
            )
        branch = _feature_branch(slug)
        if self._git.branch_exists(root, branch):
            raise BullError(
                f"Branch `{branch}` already exists.", "Delete or rename that branch."
            )
        if base is not None:
            self._require_queued_base(base)

        items, item = self._set_state(items, slug, ItemState.ACTIVE, base)
        # Record the feature first: if the store refuses, the backlog is left untouched.
        if tweak:
            self._store.start_feature(slug, True)
        else:
            self._store.start_feature(slug)
        write_backlog(self._app, self._files, items)
        # Commit on the trunk first so the feature branch starts with the item active.
        self._git.commit_all(root, f"chore: start feature {slug}")
        if base is None:
            self._git.create_branch(root, branch, trunk, True)
            return item

        # The queued branch's own backlog and status don't know about this start yet.
        self._git.create_branch(root, branch, _feature_branch(base), True)
        self._record_item(item)
        current = self._store.load().feature
        if current is None or current.slug != slug:
            self._store.start_feature(slug)
        self._git.commit_all(root, f"chore: start feature {slug} from {base}")
        return item

    def _require_queued_base(self, base: str) -> None:
        """Raises `BullError` unless `base` is in the merge queue with its branch."""
        in_queue = any(i.slug == base for i in self.merge_queue())
        if not in_queue or not self._git.branch_exists(
            self._app.root, _feature_branch(base)
        ):
            raise BullError(
                f"{base} is not in the merge queue.",
                "Run `bull queue` to see the queued features.",
            )

    def _record_item(self, item: BacklogItem, after_accepted: bool = False) -> None:
        """Writes `item` into the current branch's backlog, replacing the item with the
        same slug or appending it when this branch's backlog doesn't have it.

        With `after_accepted`, the item is moved to just after the last other
        `accepted` item (first when there is none), so the merge queue keeps
        acceptance order; but when a queued item (accepted, without a
        `feature/<slug>/accepted` tag) is built on it, directly or through other
        queued items, and comes earlier, the item goes just before the first such
        dependent, so it merges before the features built on it.
        """
        items = read_backlog(self._app, self._files)
        index = next((n for n, i in enumerate(items) if i.slug == item.slug), None)
        if index is None:
            items.append(item)
        else:
            items[index] = item
        if after_accepted:
            others = [i for i in items if i.slug != item.slug]
            last = max(
                (n for n, i in enumerate(others) if i.state is ItemState.ACCEPTED),
                default=-1,
            )
            position = last + 1
            dependents = self._queued_dependents(others, item.slug)
            first = next(
                (n for n, i in enumerate(others) if i.slug in dependents), None
            )
            if first is not None and first < position:
                position = first
            items = [*others[:position], item, *others[position:]]
        write_backlog(self._app, self._files, items)

    def _queued_dependents(self, items: list[BacklogItem], slug: str) -> set[str]:
        """The slugs of the queued items in `items` (accepted, without a
        `feature/<slug>/accepted` tag) built on `slug`, directly or through other
        queued items."""
        tagged = set(self._git.tags(self._app.root, "feature/*/accepted"))
        queued = [
            i
            for i in items
            if i.state is ItemState.ACCEPTED
            and f"feature/{i.slug}/accepted" not in tagged
        ]
        found: set[str] = set()
        roots = {slug}
        changed = True
        while changed:
            changed = False
            for i in queued:
                if i.slug not in found and i.base in roots:
                    found.add(i.slug)
                    roots.add(i.slug)
                    changed = True
        return found

    # --- plan ------------------------------------------------------------------------

    def plan(self) -> FeaturePlan:
        feature = self._active_feature()
        slug = feature.slug
        self._require_branch(
            _feature_branch(slug), f"Run `git switch {_feature_branch(slug)}`."
        )
        text = self._files.read_text(self._app.memo_file)
        if text is None:
            raise BullError(
                f"{self._app.memo_file} is missing.", "Write the memo first."
            )
        memo = self._memo.parse(text)

        # Memo problems are refused here, before anything changes. With `replace`,
        # unchanged units keep their progress and new modules are added in build order.
        known = {m.name for m in self._store.load().modules}
        status = self._store.init_modules(memo, replace=True)

        reopened: dict[str, tuple[int, ...]] = {}
        for entry in memo.modules:
            files = entry.changes.get(slug)
            if not files:
                continue
            status = self._store.reopen(entry.name, files)
            module = next(m for m in status.modules if m.name == entry.name)
            reopened[entry.name] = tuple(
                u.number for u in module.units if set(u.files) & set(files)
            )

        new_modules = tuple(e.name for e in memo.modules if e.name not in known)
        contract_changes = tuple(
            e.name for e in memo.modules if slug in e.contract_changes
        )
        return FeaturePlan(
            reopened=reopened,
            new_modules=new_modules,
            contract_changes=contract_changes,
            skeleton_needed=bool(new_modules or contract_changes),
        )

    # --- accept ----------------------------------------------------------------------

    def accept(self) -> BacklogItem:
        """Ends the active feature and adds its branch to the merge queue.

        On the feature branch the item becomes `accepted` and the feature ends; then
        the same is recorded on the trunk, with the item placed after the trunk's last
        accepted item, or before the first queued item built on it when that is
        earlier. Runs no gates and merges nothing; ends on the trunk. Raises
        `BullError` (before any write) unless the feature is at stage 6 with `accepted`
        recorded, the current branch is its branch, the tree is clean and the item is
        in the backlog.
        """
        feature = self._active_feature()
        slug = feature.slug
        track = feature.track
        if track.stage != _FINAL_STAGE or _ACCEPTED_FEATURE not in track.checkpoints:
            raise BullError(
                f"Feature {slug!r} is not accepted yet.",
                "Finish its stage 6 and record the `accepted` checkpoint.",
            )
        branch = _feature_branch(slug)
        self._require_branch(branch, f"Run `git switch {branch}`.")
        root = self._app.root
        if not self._git.is_clean(root):
            raise BullError(
                "The working tree has uncommitted changes.", "Commit or stash them."
            )
        items, item = self._set_state(
            read_backlog(self._app, self._files), slug, ItemState.ACCEPTED
        )

        write_backlog(self._app, self._files, items)
        self._store.end_feature()
        self._git.commit_all(root, f"docs: feature {slug} accepted")

        self._git.switch(root, self._refs.trunk())
        current = self._store.load().feature
        if current is not None and current.slug == slug:
            self._store.end_feature()
        self._record_item(item, after_accepted=True)
        self._git.commit_all(root, f"docs: feature {slug} queued for merge")
        return item

    # --- abandon ---------------------------------------------------------------------

    def abandon(self) -> BacklogItem:
        feature = self._active_feature()
        trunk = self._refs.trunk()
        self._require_branch(trunk, f"Run `git switch {trunk}`, then abandon again.")

        items, item = self._set_state(
            read_backlog(self._app, self._files), feature.slug, ItemState.ABANDONED
        )
        # Ideas queued on the feature branch would be lost with it: keep them as queued.
        on_trunk = {i.slug for i in items}
        for extra in self._branch_items(_feature_branch(feature.slug)):
            if extra.slug not in on_trunk:
                items.append(replace(extra, state=ItemState.QUEUED))
                on_trunk.add(extra.slug)
        write_backlog(self._app, self._files, items)
        self._store.end_feature()
        return item

    def merge_queue(self) -> list[BacklogItem]:
        """The trunk's `accepted` items, in file order, without a
        `feature/<slug>/accepted` tag; read with `git show`, so it is the same from any
        branch. Raises `FileFormatError` when the trunk's backlog is invalid."""
        tagged = set(self._git.tags(self._app.root, "feature/*/accepted"))
        return [
            i
            for i in self._branch_items(self._refs.trunk())
            if i.state is ItemState.ACCEPTED
            and f"feature/{i.slug}/accepted" not in tagged
        ]

    def _branch_items(self, branch: str) -> list[BacklogItem]:
        """The backlog items committed on `branch`; none when it has no backlog file.

        Raises `FileFormatError` when that file is not a valid backlog.
        """
        path = self._app.backlog_file.relative_to(self._app.root).as_posix()
        text = self._git.show_file(self._app.root, branch, path)
        if text is None:
            return []
        where = f"{branch}:{path}"
        try:
            data: object = json.loads(text)
        except json.JSONDecodeError as e:
            raise FileFormatError(
                f"{where}: invalid JSON at line {e.lineno}: {e.msg}"
            ) from e
        return parse_backlog(data, where)
