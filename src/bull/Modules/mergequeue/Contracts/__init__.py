"""mergequeue contract: the merge queue and its bookkeeping-file merges."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Protocol

from bull.Modules.foundation.Contracts import BullError


class Outcome(Enum):
    MERGED = "merged"
    FAILED = "failed"
    CONFLICT = "conflict"
    HELD = "held"


@dataclass(frozen=True)
class QueueEntry:
    position: int
    slug: str
    title: str
    branch: str
    base: str | None


@dataclass(frozen=True)
class EntryResult:
    slug: str
    outcome: Outcome
    queue_branch: (
        str | None
    )  # the queue/<date>/<slug> branch it was merged and tested on
    sha: str | None  # MERGED: the trunk's new head
    detail: tuple[
        str, ...
    ]  # FAILED: "<gate>: <label>" lines; CONFLICT: paths; HELD: the reason


@dataclass(frozen=True)
class QueueRun:
    results: tuple[EntryResult, ...]
    push: PushResult | None = None  # feature push-after-merge


@dataclass(frozen=True)
class FixResult:
    slug: str
    branch: str
    conflicts: tuple[str, ...]


@dataclass(frozen=True)
class MergedFile:
    text: str
    conflicts: tuple[str, ...]  # empty when clean; memo: "docs/outline.md § <heading>"


class Bookkeeping(Protocol):
    def paths(self) -> tuple[str, ...]: ...
    def merge(
        self,
        path: str,
        base: str | None,
        ours: str | None,
        theirs: str | None,
        memo: str | None = None,
    ) -> MergedFile: ...


class MergeQueue(Protocol):
    def entries(self) -> list[QueueEntry]: ...
    def move(self, slug: str, position: int) -> None: ...
    def remove(self, slug: str) -> list[str]: ...
    def run(
        self, slug: str | None = None, tag: bool = True
    ) -> QueueRun: ...  # tag: night-run
    def fix(self, slug: str) -> FixResult: ...
    def render(self, run: QueueRun) -> str: ...


# feature night-run
class QueueLockedError(BullError): ...


@dataclass(frozen=True)
class LockInfo:
    holder: str  # holder: "night" | "queue run"
    pid: int
    host: str
    since: datetime


class QueueLock(Protocol):
    def acquire(self, root: Path, holder: str) -> str: ...  # the token
    def release(self, root: Path, token: str) -> None: ...
    def holder(self, root: Path) -> LockInfo | None: ...


@dataclass(frozen=True)
class ScheduleInfo:
    hour: int
    stop_at: int
    apps: tuple[Path, ...]
    installed: bool


class QueueSchedule(Protocol):
    def on(self, app: Path) -> ScheduleInfo: ...
    def off(self, app: Path) -> ScheduleInfo: ...
    def show(self) -> ScheduleInfo: ...


# feature push-after-merge
class PushOutcome(Enum):
    PUSHED = "pushed"
    UP_TO_DATE = "up-to-date"
    NO_REMOTE = "no-remote"
    FAILED = "failed"


@dataclass(frozen=True)
class PushResult:
    outcome: PushOutcome
    remote: str | None
    refs: tuple[str, ...]  # PUSHED: short names the remote gained or moved
    detail: tuple[
        str, ...
    ]  # FAILED: "<ref> (rejected: <reason>)" lines or git's message


class TrunkPusher(Protocol):
    def enabled(self) -> bool: ...
    def push(self, root: Path) -> PushResult: ...
    def render(self, result: PushResult) -> str: ...
