"""Merging the bookkeeping files (status, backlog, memo) of two branches."""

from __future__ import annotations

from pathlib import Path

from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.memo.Contracts import MemoReader
from bull.Modules.mergequeue.Contracts import Bookkeeping, MergedFile

_FEATURE = "feature merge-queue-and-night-run"


class LiveBookkeeping(Bookkeeping):
    def __init__(self, git: Git, root: Path, memo_reader: MemoReader) -> None:
        self._git = git
        self._root = root
        self._memo_reader = memo_reader

    def paths(self) -> tuple[str, ...]:
        raise NotImplementedError(f"{type(self).__name__}.paths ({_FEATURE})")

    def merge(
        self,
        path: str,
        base: str | None,
        ours: str | None,
        theirs: str | None,
        memo: str | None = None,
    ) -> MergedFile:
        raise NotImplementedError(f"{type(self).__name__}.merge ({_FEATURE})")
