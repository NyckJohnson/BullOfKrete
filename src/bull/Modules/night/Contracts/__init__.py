"""night contract: the night run, its records and reports, and the session's commands."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Protocol

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.mergequeue.Contracts import FixResult, PushResult, QueueRun
from bull.Modules.status.Contracts import ActiveFeature


class NightOutcome(Enum):
    RAN = "ran"
    NOTHING = "nothing-queued"
    MISSED = "missed"
    SKIPPED = "skipped"


class SessionOutcome(Enum):
    FINISHED = "finished"
    USAGE_LIMIT = "usage-limit"
    CUT_OFF = "cut-off"
    FAILED = "failed"


class NightError(BullError): ...


@dataclass(frozen=True)
class Merged:
    slug: str
    sha: str
    tag: str


@dataclass(frozen=True)
class Waiting:
    slug: str
    outcome: str
    detail: tuple[str, ...]  # failed | conflict | held | asks


@dataclass(frozen=True)
class Question:
    slug: str
    text: str


@dataclass(frozen=True)
class SessionRun:
    outcome: SessionOutcome
    detail: str


@dataclass(frozen=True)
class AfterMerge:
    argv: tuple[str, ...]
    exit_code: int
    output: str


@dataclass(frozen=True)
class NightRecord:
    name: str
    app: Path
    started: datetime
    finished: datetime | None
    outcome: NightOutcome
    reason: str
    night_branch: str | None
    main_moved: bool
    main_reason: str
    merged: tuple[Merged, ...]
    fixed: tuple[str, ...]
    fixes_used: int
    waiting: tuple[Waiting, ...]
    questions: tuple[Question, ...]
    session: SessionRun | None
    worktree_kept: Path | None
    after_merge: AfterMerge | None
    set_aside: ActiveFeature | None  # status.Contracts; held during a fix
    push: PushResult | None = None  # feature push-after-merge (mergequeue.Contracts)


class HeadlessLauncher(Protocol):  # implemented by the provider (claude_code)
    def prepare(self, app: Path, worktree: Path) -> None: ...
    def run(
        self, worktree: Path, command: str, env: Mapping[str, str], timeout: float
    ) -> SessionRun: ...


class NightReports(Protocol):
    def latest(self, app: Path) -> NightRecord | None: ...
    def unseen_line(self, app: Path) -> str | None: ...
    def summary_line(self, app: Path) -> str | None: ...  # seen or not
    def mark_seen(self, app: Path) -> str | None: ...  # the record's name, None if none
    def machine_summary(self) -> list[str]: ...


class Night(Protocol):
    def run(
        self, apps: Sequence[Path] | None = None, scheduled: bool = False
    ) -> list[NightRecord]: ...


class NightSession(Protocol):  # the commands /bull:night runs in the worktree
    def budget(self) -> str | None: ...  # None: go on; else why to stop
    def fix(self, slug: str) -> FixResult: ...  # mergequeue.Contracts
    def merge(self, slug: str) -> QueueRun: ...  # mergequeue.Contracts
    def ask(self, slug: str, text: str) -> None: ...
