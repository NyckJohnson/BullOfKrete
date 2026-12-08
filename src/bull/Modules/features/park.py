"""Park and unpark the active feature (feature park-and-unpark)."""

from __future__ import annotations

from bull.Modules.features.Contracts import FeatureParker, ParkResult
from bull.Modules.foundation.Contracts import AppLayout, Files
from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.status.Contracts import Refs, StatusStore


class LiveFeatureParker(FeatureParker):
    """Sets the active feature aside on the trunk and brings it back."""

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

    def park(self) -> ParkResult:
        raise NotImplementedError(
            f"{type(self).__name__}.park (feature park-and-unpark)"
        )

    def unpark(self, without_stash: bool = False) -> ParkResult:
        raise NotImplementedError(
            f"{type(self).__name__}.unpark (feature park-and-unpark)"
        )
