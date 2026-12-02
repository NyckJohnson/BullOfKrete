"""mergequeue contract: the merge queue and its bookkeeping-file merges."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol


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
    def run(self, slug: str | None = None) -> QueueRun: ...
    def fix(self, slug: str) -> FixResult: ...
    def render(self, run: QueueRun) -> str: ...
