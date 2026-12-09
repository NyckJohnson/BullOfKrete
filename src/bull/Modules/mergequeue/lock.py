"""The queue lock (feature night-run): one queue run at a time, night or by hand."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from bull.Modules.foundation.Contracts import Clock, Files
from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.mergequeue.Contracts import LockInfo, QueueLock


class LiveQueueLock(QueueLock):
    """The lock file `<git common dir>/bull-queue.lock`, shared with every worktree."""

    def __init__(
        self,
        git: Git,
        files: Files,
        clock: Clock,
        env: Mapping[str, str],
        pid_alive: Callable[[int], bool],
        host: str,
    ) -> None:
        self._git = git
        self._files = files
        self._clock = clock
        self._env = env
        self._pid_alive = pid_alive
        self._host = host

    def acquire(self, root: Path, holder: str) -> str:
        raise NotImplementedError(f"{type(self).__name__}.acquire (feature night-run)")

    def release(self, root: Path, token: str) -> None:
        raise NotImplementedError(f"{type(self).__name__}.release (feature night-run)")

    def holder(self, root: Path) -> LockInfo | None:
        raise NotImplementedError(f"{type(self).__name__}.holder (feature night-run)")
