"""Park and unpark the active feature (feature park-and-unpark)."""

from __future__ import annotations

import json

from bull.Modules.features.Contracts import FeatureParker, ParkResult
from bull.Modules.foundation.Contracts import AppLayout, BullError, Files
from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.status.Contracts import ActiveFeature, Refs, StatusStore


def _label(slug: str) -> str:
    """The stash label of a parked feature."""
    return f"bull park {slug}"


class LiveFeatureParker(FeatureParker):
    """Sets the active feature aside on the trunk and brings it back.

    Every refusal is a `BullError` raised before anything is changed: no stash, no
    switch, nothing written.
    """

    def __init__(
        self,
        app: AppLayout,
        git: Git,
        files: Files,
        refs: Refs,
        store: StatusStore,
    ) -> None:
        self._app = app
        self._git = git
        self._files = files
        self._refs = refs
        self._store = store

    # --- helpers ---------------------------------------------------------------------

    def _status_path(self) -> str:
        return self._app.status_file.relative_to(self._app.root).as_posix()

    def _trunk_status(self, trunk: str) -> dict[str, object] | None:
        """The trunk's committed status as a JSON object, or None if missing or unreadable."""
        text = self._git.show_file(self._app.root, trunk, self._status_path())
        if text is None:
            return None
        try:
            data: object = json.loads(text)
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None

    def _check_trunk_status(self, trunk: str, slug: str) -> None:
        """Refuses unless the trunk's committed status has `slug` active, nothing parked.

        An unreadable or missing file counts as not showing `slug` active.
        """
        data = self._trunk_status(trunk)
        if data is not None:
            parked = data.get("parked")
            if isinstance(parked, dict):
                name = parked.get("slug")
                shown = name if isinstance(name, str) else "a feature"
                raise BullError(
                    f"{shown} is already parked",
                    "one feature can be parked at a time: "
                    "`bull feature unpark` brings it back first",
                )
            feature = data.get("feature")
            if isinstance(feature, dict) and feature.get("slug") == slug:
                return
        raise BullError(
            f"the trunk's status doesn't show {slug} active",
            f"check `.bull/status.json` on {trunk}",
        )

    # --- park ------------------------------------------------------------------------

    def park(self) -> ParkResult:
        """Stashes uncommitted work, switches to the trunk and records the feature parked.

        Raises `BullError` for a refusal (before any change), and for any error after
        the stash was made, with the stash's label named in its message.
        """
        root = self._app.root
        status = self._store.load()
        feature = status.feature
        if feature is None:
            message = "no feature is active"
            if status.parked is not None:
                message += f" ({status.parked.feature.slug} is parked)"
            raise BullError(message, "`bull feature start` starts one")
        branch = self._git.current_branch(root)
        if branch is None:
            raise BullError(
                "HEAD is detached: check out a branch first",
                "`git switch <branch>`, then park again",
            )
        operation = self._git.operation_in_progress(root)
        if operation is not None:
            raise BullError(f"a {operation} is in progress", "finish or abort it first")
        if status.tweak is not None:
            raise BullError(
                "tweak rounds are open: accept or discard the tweak first",
                "`bull tweak accept` or `bull tweak discard`",
            )
        trunk = self._refs.trunk()
        if branch == trunk and not self._git.is_clean(root):
            raise BullError(
                f"{trunk} has uncommitted changes: commit first",
                "commit or discard them, then park again",
            )
        self._check_trunk_status(trunk, feature.slug)

        label = _label(feature.slug)
        stash = label if self._git.stash_push(root, label) else None
        try:
            self._finish_park(feature, branch, trunk, stash)
        except Exception as e:
            # Any error once work is stashed must name the stash, so it isn't lost.
            if stash is None:
                raise
            note = f"your uncommitted work is in the stash `{stash}`"
            if isinstance(e, BullError):
                raise BullError(f"{e.message}; {note}", e.fix) from e
            raise BullError(
                f"{e}; {note}",
                f"switch back to {branch} (`git switch {branch}`), then `git stash pop` restores it",
            ) from e
        return ParkResult(feature.slug, branch, feature.track.stage, stash)

    def _finish_park(
        self, feature: ActiveFeature, branch: str, trunk: str, stash: str | None
    ) -> None:
        root = self._app.root
        if branch != trunk:
            self._git.switch(root, trunk)
        self._store.park_feature(feature, branch, stash)
        self._git.commit_all(root, f"chore: park feature {feature.slug}")

    # --- unpark ----------------------------------------------------------------------

    def unpark(self, without_stash: bool = False) -> ParkResult:
        """Makes the parked feature active again, switches to its branch, pops its stash.

        Never merges the trunk into the branch. Raises `BullError` for a refusal
        (before any change), and when the stash doesn't apply (the stash is kept; the
        unpark commit and the switch stay).
        """
        root = self._app.root
        trunk = self._refs.trunk()
        # The real blocker comes first: a feature active on the trunk, from any branch.
        # An unreadable or missing trunk status skips this check.
        trunk_status = self._trunk_status(trunk)
        if trunk_status is not None:
            on_trunk = trunk_status.get("feature")
            if isinstance(on_trunk, dict):
                active = on_trunk.get("slug")
                if isinstance(active, str):
                    raise BullError(
                        f"feature {active} is active: accept or abandon {active} first",
                        "`bull feature accept` or `bull feature abandon`",
                    )
        if self._git.current_branch(root) != trunk:
            raise BullError(
                f"unpark runs on the trunk: switch to {trunk}",
                f"`git switch {trunk}`, then unpark again",
            )
        if not self._git.is_clean(root):
            raise BullError(
                f"{trunk} has uncommitted changes: commit first",
                "commit or discard them, then unpark again",
            )
        status = self._store.load()
        parked = status.parked
        if parked is None:
            raise BullError(
                "no feature is parked", "`bull feature park` parks the active one"
            )
        if status.feature is not None:
            active = status.feature.slug
            raise BullError(
                f"feature {active} is active: accept or abandon {active} first",
                "`bull feature accept` or `bull feature abandon`",
            )
        if not self._git.branch_exists(root, parked.branch):
            raise BullError(
                f"branch {parked.branch} is missing",
                f"restore {parked.branch}, then unpark again",
            )
        slug = parked.feature.slug
        ref: str | None = None
        label = parked.stash
        if without_stash:
            label = None
        elif label is not None:
            ref = self._git.find_stash(root, label)
            if ref is None:
                raise BullError(
                    f"the stash `{label}` is missing",
                    "`bull feature unpark --no-stash` brings the feature back without it",
                )

        self._store.unpark_feature()
        self._git.commit_all(root, f"chore: unpark feature {slug}")
        self._git.switch(root, parked.branch)
        if label is not None and ref is not None:
            try:
                self._git.stash_pop(root, ref)
            except BullError as e:
                raise BullError(
                    f"the stash `{label}` didn't apply: {e.message}",
                    "it is kept: apply it with `git stash apply` and resolve, "
                    "then `git stash drop`",
                ) from e
        return ParkResult(slug, parked.branch, parked.feature.track.stage, label)
