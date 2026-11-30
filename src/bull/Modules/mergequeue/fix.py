"""`bull queue fix`: reopening a queued feature so it can be fixed and accepted again."""

from __future__ import annotations

from bull.Modules.features.Contracts import Backlog
from bull.Modules.foundation.Contracts import AppLayout
from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.mergequeue.Contracts import Bookkeeping, FixResult
from bull.Modules.status.Contracts import Refs, StatusStore


def fix_queued(
    slug: str,
    *,
    app: AppLayout,
    git: Git,
    refs: Refs,
    store: StatusStore,
    backlog: Backlog,
    bookkeeping: Bookkeeping,
) -> FixResult:
    """Reopen queued feature `slug` (called by `LiveMergeQueue.fix`)."""
    raise NotImplementedError("fix_queued (feature merge-queue-and-night-run)")
