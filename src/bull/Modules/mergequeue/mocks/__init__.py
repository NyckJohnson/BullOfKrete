"""Mocks of the mergequeue contract, for tests and previews."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from bull.Modules.mergequeue.Contracts import (
    Bookkeeping,
    EntryResult,
    FixResult,
    LockInfo,
    MergedFile,
    MergeQueue,
    Outcome,
    PushOutcome,
    PushResult,
    QueueEntry,
    QueueLock,
    QueueLockedError,
    QueueRun,
    QueueSchedule,
    ScheduleInfo,
    TrunkPusher,
)

SAMPLE_SHA = "8d41c07b2e9f3a6c5d1e4b7a0f2c9e8d6b3a1f05"


def sample_entries() -> list[QueueEntry]:
    """Three queued features; `export-csv` started from `dark-mode`."""
    return [
        QueueEntry(
            1, "reset-button", "Reset button", "feature/reset-button/main", None
        ),
        QueueEntry(2, "dark-mode", "Dark mode", "feature/dark-mode/main", None),
        QueueEntry(
            3, "export-csv", "Export to CSV", "feature/export-csv/main", "dark-mode"
        ),
    ]


def sample_run() -> QueueRun:
    """One merged, one failed, one held behind the failed one."""
    return QueueRun(
        (
            EntryResult(
                "reset-button",
                Outcome.MERGED,
                "queue/2026-11-30/reset-button",
                SAMPLE_SHA,
                (),
            ),
            EntryResult(
                "dark-mode",
                Outcome.FAILED,
                "queue/2026-11-30/dark-mode",
                None,
                ("test: tests/theme/test_palette.py::test_contrast",),
            ),
            EntryResult(
                "export-csv", Outcome.HELD, None, None, ("waits for dark-mode",)
            ),
        )
    )


class MockBookkeeping(Bookkeeping):
    """Merges by taking ours (or theirs when ours is missing); set `merged` to override."""

    def __init__(self) -> None:
        self.bookkeeping_paths: tuple[str, ...] = (
            ".bull/status.json",
            ".bull/backlog.json",
            "docs/outline.md",
        )
        self.merged: dict[str, MergedFile] = {}
        self.error: Exception | None = None
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def paths(self) -> tuple[str, ...]:
        self.calls.append(("paths", ()))
        return self.bookkeeping_paths

    def merge(
        self,
        path: str,
        base: str | None,
        ours: str | None,
        theirs: str | None,
        memo: str | None = None,
    ) -> MergedFile:
        self.calls.append(("merge", (path, base, ours, theirs, memo)))
        if self.error is not None:
            raise self.error
        if path in self.merged:
            return self.merged[path]
        return MergedFile(ours if ours is not None else (theirs or ""), ())


class MockMergeQueue(MergeQueue):
    """A queue of three features; each method's answer (or error) can be set."""

    def __init__(self) -> None:
        self.queue: list[QueueEntry] = sample_entries()
        self.removed_held: list[str] = ["export-csv"]
        self.queue_run: QueueRun = sample_run()
        self.fix_result = FixResult("dark-mode", "feature/dark-mode/main", ())
        self.rendered = (
            "merged reset-button (8d41c07, tag feature/reset-button/accepted)\n"
            "failed dark-mode on queue/2026-11-30/dark-mode: "
            "test: tests/theme/test_palette.py::test_contrast; "
            "fix with `bull queue fix dark-mode`\n"
            "held export-csv: waits for dark-mode\n"
            "1 merged, 2 left in the queue\n"
        )
        self.errors: dict[str, Exception] = {}
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def _record(self, name: str, *args: object) -> None:
        self.calls.append((name, args))
        if name in self.errors:
            raise self.errors[name]

    def entries(self) -> list[QueueEntry]:
        self._record("entries")
        return list(self.queue)

    def move(self, slug: str, position: int) -> None:
        self._record("move", slug, position)

    def remove(self, slug: str) -> list[str]:
        self._record("remove", slug)
        return list(self.removed_held)

    def run(self, slug: str | None = None, tag: bool = True) -> QueueRun:
        # Recorded as (slug,) with the default tag, as before night-run.
        if tag:
            self._record("run", slug)
        else:
            self._record("run", slug, tag)
        return self.queue_run

    def fix(self, slug: str) -> FixResult:
        self._record("fix", slug)
        return self.fix_result

    def render(self, run: QueueRun) -> str:
        self._record("render", run)
        return self.rendered


# feature night-run


class MockQueueLock(QueueLock):
    """A free lock; set `held` to make `acquire` raise and `holder` answer it."""

    def __init__(self) -> None:
        self.token = "7f3e9b2c4a1d4e8f9c0b6a5d3e2f1a0b"
        self.held: LockInfo | None = None
        self.errors: dict[str, Exception] = {}
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def _record(self, name: str, *args: object) -> None:
        self.calls.append((name, args))
        if name in self.errors:
            raise self.errors[name]

    def acquire(self, root: Path, holder: str) -> str:
        self._record("acquire", root, holder)
        if self.held is not None:
            raise QueueLockedError(
                "a queue run is in progress "
                f"(since {self.held.since.isoformat()}, pid {self.held.pid})",
                "wait for it to finish",
            )
        return self.token

    def release(self, root: Path, token: str) -> None:
        self._record("release", root, token)

    def holder(self, root: Path) -> LockInfo | None:
        self._record("holder", root)
        return self.held


def sample_lock_info() -> LockInfo:
    """A night run holding the lock since 01:00 UTC on 2026-12-08."""
    return LockInfo(
        "night", 48213, "sams-macbook.local", datetime(2026, 12, 8, 1, 0, tzinfo=UTC)
    )


class MockQueueSchedule(QueueSchedule):
    """Two apps opted in, the job installed; each method's answer (or error) can be set."""

    def __init__(self) -> None:
        self.info = ScheduleInfo(
            1,
            6,
            (Path("/Users/sam/apps/pomodoro"), Path("/Users/sam/apps/recipes")),
            True,
        )
        self.errors: dict[str, Exception] = {}
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def _record(self, name: str, *args: object) -> None:
        self.calls.append((name, args))
        if name in self.errors:
            raise self.errors[name]

    def on(self, app: Path) -> ScheduleInfo:
        self._record("on", app)
        return self.info

    def off(self, app: Path) -> ScheduleInfo:
        self._record("off", app)
        return self.info

    def show(self) -> ScheduleInfo:
        self._record("show")
        return self.info


# feature push-after-merge


def sample_push() -> PushResult:
    """The trunk and one accepted tag pushed to `origin`."""
    return PushResult(
        PushOutcome.PUSHED,
        "origin",
        ("main", "feature/reset-button/accepted"),
        (),
    )


class MockTrunkPusher(TrunkPusher):
    """Enabled, pushing the trunk and one tag; each method's answer (or error) can be set."""

    def __init__(self) -> None:
        self.is_enabled = True
        self.result: PushResult = sample_push()
        self.rendered = "pushed main and 1 tag(s) to origin"
        self.errors: dict[str, Exception] = {}
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def _record(self, name: str, *args: object) -> None:
        self.calls.append((name, args))
        if name in self.errors:
            raise self.errors[name]

    def enabled(self) -> bool:
        self._record("enabled")
        return self.is_enabled

    def push(self, root: Path) -> PushResult:
        self._record("push", root)
        return self.result

    def render(self, result: PushResult) -> str:
        self._record("render", result)
        return self.rendered
