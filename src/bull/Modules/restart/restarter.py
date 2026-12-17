"""The restarts: handoff, pause and resume hooks, and the restart itself.

Feature auto-resume-after-usage-pause.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from bull.Modules.foundation.Contracts import Clock, Files, Runner
from bull.Modules.notify.Contracts import Outbox
from bull.Modules.restart.Contracts import (
    Handoff,
    PendingRestart,
    Restarts,
    SessionDriver,
)
from bull.Modules.settings.Contracts import Settings
from bull.Modules.status.Contracts import SessionStore, StatusStore
from bull.Modules.usage.Contracts import Usage


class LiveRestarts(Restarts):
    """Records handoffs, schedules usage restarts and restarts the app's session."""

    def __init__(
        self,
        root: Path,
        files: Files,
        clock: Clock,
        settings: Settings,
        usage: Usage,
        store: StatusStore,
        session: SessionStore,
        driver: SessionDriver,
        outbox: Outbox,
        runner: Runner,
        env: Mapping[str, str],
        bull_argv: Sequence[str],
        name_for: Callable[[Path], str],
        sleep: Callable[[float], None],
    ) -> None:
        self._root = root
        self._files = files
        self._clock = clock
        self._settings = settings
        self._usage = usage
        self._store = store
        self._session = session
        self._driver = driver
        self._outbox = outbox
        self._runner = runner
        self._env = env
        self._bull_argv = tuple(bull_argv)
        self._name_for = name_for
        self._sleep = sleep

    def pending(self) -> PendingRestart | None:
        raise NotImplementedError(
            f"{type(self).__name__}.pending (feature auto-resume-after-usage-pause)"
        )

    def handoff(self, reason: str) -> Handoff:
        raise NotImplementedError(
            f"{type(self).__name__}.handoff (feature auto-resume-after-usage-pause)"
        )

    def after_pause(self) -> str:
        raise NotImplementedError(
            f"{type(self).__name__}.after_pause (feature auto-resume-after-usage-pause)"
        )

    def after_resume(self) -> None:
        raise NotImplementedError(
            f"{type(self).__name__}.after_resume (feature auto-resume-after-usage-pause)"
        )

    def on_stop(self) -> bool:
        raise NotImplementedError(
            f"{type(self).__name__}.on_stop (feature auto-resume-after-usage-pause)"
        )

    def run(self) -> str:
        raise NotImplementedError(
            f"{type(self).__name__}.run (feature auto-resume-after-usage-pause)"
        )
