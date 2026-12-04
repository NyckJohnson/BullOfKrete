"""tweak contract: tweak rounds and the look files they may change (feature tweak-flow)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from bull.Modules.foundation.Contracts import AppLayout
from bull.Modules.status.Contracts import TweakRound


@dataclass(frozen=True)
class TweakInfo:
    slug: str | None  # None: the first build (no feature slug)
    part: str
    standalone: bool
    start: str
    rounds: tuple[TweakRound, ...]  # status.Contracts.TweakRound
    touched: tuple[str, ...]  # look files changed since start, app-relative POSIX


@dataclass(frozen=True)
class TweakAccepted:
    slug: str | None  # None: the first build
    touched: tuple[str, ...]
    reopened: Mapping[str, tuple[int, ...]]  # module -> reopened unit numbers
    outside_modules: tuple[str, ...]  # touched look files in no module folder (no unit)
    stage: int  # the feature's stage afterwards


class LookFiles(Protocol):
    def patterns(self, app: AppLayout, part: str) -> tuple[str, ...]: ...
    def is_look_file(self, app: AppLayout, path: Path, part: str) -> bool: ...


class Tweaks(Protocol):
    def start(self, title: str | None = None, part: str | None = None) -> TweakInfo: ...
    def round(self, what: str) -> TweakInfo: ...
    def undo(self) -> TweakInfo: ...
    def restart(self) -> TweakInfo: ...
    def accept(self) -> TweakAccepted: ...
    def discard(self) -> str | None: ...  # the slug (None in the first build)
    def info(self) -> TweakInfo | None: ...
