"""The night run: each opted-in app's queue run in a fresh worktree (feature night-run)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from bull.Modules.foundation.Contracts import Clock, Files, Layouts, Runner
from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.mergequeue.Contracts import QueueLock
from bull.Modules.night.Contracts import (
    HeadlessLauncher,
    Night,
    NightRecord,
    NightReports,
)
from bull.Modules.settings.Contracts import Settings
from bull.Modules.stacks.Contracts import StackOps
from bull.Modules.status.Contracts import SessionStore, StatusStore
from bull.Modules.usage.Contracts import Usage


class LiveNight(Night):
    """Runs the night for each app, one after another, and writes its record."""

    def __init__(
        self,
        layouts: Layouts,
        git: Git,
        files: Files,
        runner: Runner,
        clock: Clock,
        settings_for: Callable[[Path], Settings],
        usage_for: Callable[[Path], Usage],
        store_for: Callable[[Path], StatusStore],
        session_for: Callable[[Path], SessionStore],
        stacks_for: Callable[[Path], StackOps],
        lock: QueueLock,
        launcher: HeadlessLauncher,
        reports: NightReports,
        bull_argv: Sequence[str],
    ) -> None:
        self._layouts = layouts
        self._git = git
        self._files = files
        self._runner = runner
        self._clock = clock
        self._settings_for = settings_for
        self._usage_for = usage_for
        self._store_for = store_for
        self._session_for = session_for
        self._stacks_for = stacks_for
        self._lock = lock
        self._launcher = launcher
        self._reports = reports
        self._bull_argv = tuple(bull_argv)

    def run(
        self, apps: Sequence[Path] | None = None, scheduled: bool = False
    ) -> list[NightRecord]:
        raise NotImplementedError(f"{type(self).__name__}.run (feature night-run)")
