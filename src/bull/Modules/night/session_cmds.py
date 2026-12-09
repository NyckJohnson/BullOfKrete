"""The commands `/bull:night` runs inside a night worktree (feature night-run)."""

from __future__ import annotations

from collections.abc import Mapping

from bull.Modules.foundation.Contracts import AppLayout, Clock, Files
from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.mergequeue.Contracts import FixResult, MergeQueue, QueueRun
from bull.Modules.night.Contracts import NightSession
from bull.Modules.settings.Contracts import Settings
from bull.Modules.status.Contracts import StatusStore


class LiveNightSession(NightSession):
    """`bull night budget|fix|merge|ask`, on the record named by `BULL_NIGHT_RECORD`."""

    def __init__(
        self,
        app: AppLayout,
        env: Mapping[str, str],
        files: Files,
        clock: Clock,
        settings: Settings,
        store: StatusStore,
        queue: MergeQueue,
        git: Git,
    ) -> None:
        self._app = app
        self._env = env
        self._files = files
        self._clock = clock
        self._settings = settings
        self._store = store
        self._queue = queue
        self._git = git

    def budget(self) -> str | None:
        raise NotImplementedError(f"{type(self).__name__}.budget (feature night-run)")

    def fix(self, slug: str) -> FixResult:
        raise NotImplementedError(f"{type(self).__name__}.fix (feature night-run)")

    def merge(self, slug: str) -> QueueRun:
        raise NotImplementedError(f"{type(self).__name__}.merge (feature night-run)")

    def ask(self, slug: str, text: str) -> None:
        raise NotImplementedError(f"{type(self).__name__}.ask (feature night-run)")
