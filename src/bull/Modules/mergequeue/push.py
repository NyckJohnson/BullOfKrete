"""Pushing the trunk and its accepted tags after a queue or night run moved it."""

from __future__ import annotations

from pathlib import Path

from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.mergequeue.Contracts import PushResult, TrunkPusher
from bull.Modules.settings.Contracts import Settings
from bull.Modules.status.Contracts import Refs


class LiveTrunkPusher(TrunkPusher):
    """Pushes the trunk and its `feature/*/accepted` tags to the trunk's remote."""

    def __init__(self, git: Git, settings: Settings, refs: Refs) -> None:
        self._git = git
        self._settings = settings
        self._refs = refs

    def enabled(self) -> bool:
        raise NotImplementedError(
            f"{type(self).__name__}.enabled (feature push-after-merge)"
        )

    def push(self, root: Path) -> PushResult:
        raise NotImplementedError(
            f"{type(self).__name__}.push (feature push-after-merge)"
        )

    def render(self, result: PushResult) -> str:
        raise NotImplementedError(
            f"{type(self).__name__}.render (feature push-after-merge)"
        )
