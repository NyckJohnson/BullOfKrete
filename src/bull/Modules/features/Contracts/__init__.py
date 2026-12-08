"""features contract: the backlog, ideas and the feature cycle."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Protocol


class ItemState(Enum):
    QUEUED = "queued"
    ACTIVE = "active"
    ACCEPTED = "accepted"
    ABANDONED = "abandoned"
    DROPPED = "dropped"
    MERGED = "merged"  # feature merge-queue-and-night-run


@dataclass(frozen=True)
class BacklogItem:
    slug: str
    title: str
    description: str
    state: ItemState
    added: datetime
    brief: str
    # feature merge-queue-and-night-run: the queued feature it started from
    base: str | None = None
    tweak: bool = False  # feature tweak-flow: a stand-alone tweak


@dataclass(frozen=True)
class Idea:
    title: str
    description: str


@dataclass(frozen=True)
class FeaturePlan:
    reopened: Mapping[str, tuple[int, ...]]
    new_modules: tuple[str, ...]
    contract_changes: tuple[str, ...]
    skeleton_needed: bool


class Backlog(Protocol):
    def items(self) -> list[BacklogItem]: ...
    def add(
        self, idea: Idea, top: bool = False, tweak: bool = False
    ) -> BacklogItem: ...
    def import_ideas(self, ideas: Sequence[Idea]) -> list[BacklogItem]: ...
    def move(self, slug: str, position: int) -> None: ...
    def drop(self, slug: str) -> None: ...
    # feature merge-queue-and-night-run:
    def set_state(
        self, slug: str, state: ItemState, base: str | None = None
    ) -> BacklogItem: ...
    def place(self, slug: str, after: str | None) -> None: ...


class IdeaReader(Protocol):
    def read(self, text: str, section: str | None = None) -> list[Idea]: ...
    def slug(self, title: str, taken: Collection[str]) -> str: ...


class FeatureCycle(Protocol):
    def start(
        self, slug: str | None = None, base: str | None = None, tweak: bool = False
    ) -> BacklogItem: ...
    def plan(self) -> FeaturePlan: ...
    def accept(self) -> BacklogItem: ...
    def abandon(self) -> BacklogItem: ...
    def merge_queue(self) -> list[BacklogItem]: ...  # feature merge-queue-and-night-run


# feature reopen-finished-units
@dataclass(frozen=True)
class ResumeResult:
    slug: str
    branch: str
    stage: int
    conflicts: tuple[str, ...]


class FeatureResumer(Protocol):
    def resume(self, slug: str) -> ResumeResult: ...


# feature park-and-unpark
@dataclass(frozen=True)
class ParkResult:
    slug: str
    branch: str
    stage: int
    stash: str | None  # stash: the label, None when nothing was stashed


class FeatureParker(Protocol):
    def park(self) -> ParkResult: ...
    def unpark(self, without_stash: bool = False) -> ParkResult: ...
