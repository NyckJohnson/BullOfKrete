"""The queue lock (feature night-run): one queue run at a time, night or by hand."""

from __future__ import annotations

import json
import os
import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from bull.Modules.foundation.Contracts import Clock, Files
from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.mergequeue.Contracts import LockInfo, QueueLock, QueueLockedError

_FILE_NAME = "bull-queue.lock"
_ENV_TOKEN = "BULL_QUEUE_LOCK"
_UNKNOWN = "unknown"


@dataclass(frozen=True)
class _Read:
    """One look at the lock file: its raw text, its info, and its token (None when unparseable)."""

    text: str
    info: LockInfo
    token: str | None


class LiveQueueLock(QueueLock):
    """The lock file `<git common dir>/bull-queue.lock`, shared with every worktree.

    `Files` has no exclusive create, removal or modification time, so those go through
    `pathlib` directly; plain reads go through `Files`.
    """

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
        """Take the lock for `holder` and return its token.

        Raises `QueueLockedError` when a live (or unreadable) lock is held by someone else.
        """
        path = self._path(root)
        current = self._read(path)
        if current is not None:
            if current.token is not None and self._env.get(_ENV_TOKEN) == current.token:
                return current.token
            if not self._is_stale(current):
                raise self._locked_error(current, path)
            self._remove_if_unchanged(path, current.text)
        token = secrets.token_hex(16)
        data = {
            "format": 1,
            "token": token,
            "holder": holder,
            "pid": os.getpid(),
            "host": self._host,
            "since": self._clock.now().isoformat(),
        }
        try:
            with path.open("x", encoding="utf-8") as f:
                f.write(json.dumps(data))
        except FileExistsError:
            # Another process took the lock between our look and our create.
            winner = self._read(path)
            if winner is None:
                raise QueueLockedError(
                    "the queue lock was taken and released by another run",
                    "try again",
                ) from None
            raise self._locked_error(winner, path) from None
        return token

    def release(self, root: Path, token: str) -> None:
        """Remove the lock file only when it holds `token`; a re-entered token leaves it alone."""
        if self._env.get(_ENV_TOKEN) == token:
            return
        path = self._path(root)
        current = self._read(path)
        if current is None or current.token != token:
            return
        self._remove_if_unchanged(path, current.text)

    def holder(self, root: Path) -> LockInfo | None:
        """The lock's info, or None when there is no lock file or only a stale one."""
        current = self._read(self._path(root))
        if current is None or self._is_stale(current):
            return None
        return current.info

    def _path(self, root: Path) -> Path:
        return self._git.common_dir(root) / _FILE_NAME

    def _read(self, path: Path) -> _Read | None:
        """Read the lock file; an unparseable one reads as held by "unknown" since its mtime."""
        text = self._files.read_text(path)
        if text is None:
            return None
        parsed = _parse(text)
        if parsed is not None:
            info, token = parsed
            return _Read(text, info, token)
        try:
            mtime = path.stat().st_mtime
        except FileNotFoundError:
            return None
        since = datetime.fromtimestamp(mtime, tz=UTC)
        return _Read(text, LockInfo(_UNKNOWN, 0, "", since), None)

    def _is_stale(self, current: _Read) -> bool:
        """A parsed lock of this host whose process no longer runs (a pid <= 0 never runs)."""
        if current.token is None or current.info.host != self._host:
            return False
        pid = current.info.pid
        return pid <= 0 or not self._pid_alive(pid)

    def _remove_if_unchanged(self, path: Path, text: str) -> None:
        """Remove the lock file, unless its content changed since it was read."""
        if self._files.read_text(path) == text:
            path.unlink(missing_ok=True)

    def _locked_error(self, current: _Read, path: Path) -> QueueLockedError:
        info = current.info
        since = info.since.strftime("%Y-%m-%d %H:%M")
        if current.token is None:
            return QueueLockedError(
                f"the queue lock is held but unreadable (since {since})",
                f"wait for it to finish; once no queue run or night run is going, delete {path}",
            )
        if info.holder == "night":
            what = "a night run is merging"
        else:
            what = "a queue run is in progress"
        return QueueLockedError(
            f"{what} (since {since}, pid {info.pid})", "wait for it to finish"
        )


def _parse(text: str) -> tuple[LockInfo, str] | None:
    """The lock's info and token, or None when the text is not a well-formed lock."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    token = data.get("token")
    holder = data.get("holder")
    pid = data.get("pid")
    host = data.get("host")
    since_text = data.get("since")
    if not (
        isinstance(token, str)
        and token
        and isinstance(holder, str)
        and isinstance(pid, int)
        and not isinstance(pid, bool)
        and isinstance(host, str)
        and isinstance(since_text, str)
    ):
        return None
    try:
        since = datetime.fromisoformat(since_text)
    except ValueError:
        return None
    return LockInfo(holder, pid, host, since), token
