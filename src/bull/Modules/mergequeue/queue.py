"""The merge queue: listing, reordering, removing and running queued features."""

from __future__ import annotations

from bull.Modules.features.Contracts import Backlog, FeatureCycle
from bull.Modules.foundation.Contracts import AppLayout, Clock, Files
from bull.Modules.gates.Contracts import Gates
from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.mergequeue.Contracts import (
    Bookkeeping,
    FixResult,
    MergeQueue,
    QueueEntry,
    QueueRun,
)
from bull.Modules.status.Contracts import Refs, StatusStore

_FEATURE = "feature merge-queue-and-night-run"


class LiveMergeQueue(MergeQueue):
    def __init__(
        self,
        app: AppLayout,
        git: Git,
        files: Files,
        clock: Clock,
        refs: Refs,
        store: StatusStore,
        backlog: Backlog,
        cycle: FeatureCycle,
        gates: Gates,
        bookkeeping: Bookkeeping,
    ) -> None:
        self._app = app
        self._git = git
        self._files = files
        self._clock = clock
        self._refs = refs
        self._store = store
        self._backlog = backlog
        self._cycle = cycle
        self._gates = gates
        self._bookkeeping = bookkeeping

    def entries(self) -> list[QueueEntry]:
        raise NotImplementedError(f"{type(self).__name__}.entries ({_FEATURE})")

    def move(self, slug: str, position: int) -> None:
        raise NotImplementedError(f"{type(self).__name__}.move ({_FEATURE})")

    def remove(self, slug: str) -> list[str]:
        raise NotImplementedError(f"{type(self).__name__}.remove ({_FEATURE})")

    def run(self, slug: str | None = None) -> QueueRun:
        raise NotImplementedError(f"{type(self).__name__}.run ({_FEATURE})")

    def fix(self, slug: str) -> FixResult:
        raise NotImplementedError(f"{type(self).__name__}.fix ({_FEATURE})")

    def render(self, run: QueueRun) -> str:
        raise NotImplementedError(f"{type(self).__name__}.render ({_FEATURE})")
