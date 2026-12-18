"""appinit contract: `bull init`, `bull open` and `bull doctor`."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Protocol

from bull.Modules.stacks.Contracts import CheckItem


@dataclass(frozen=True)
class InitResult:
    """Outcome of `bull init`: the app root and what the command did there."""

    root: Path
    created: bool
    relinked: bool
    adopting: bool


@dataclass(frozen=True)
class DoctorReport:
    """Result of `bull doctor`: core tool checks plus informational per-stack checks."""

    items: tuple[CheckItem, ...]
    stacks: tuple[tuple[str, tuple[CheckItem, ...]], ...]
    optional: tuple[CheckItem, ...] = ()  # feature gui

    @property
    def ok(self) -> bool:
        """True exactly when every core item in `items` passes.

        Per-stack items in `stacks` and optional items in `optional` are informational and
        never affect this.
        """
        return all(item.ok for item in self.items)


class AppInit(Protocol):
    """Sets up an app folder (`bull init`) and builds the `bull open` command line."""

    def init(self, path: Path, adopt: bool = False) -> InitResult: ...
    def open_argv(
        self, path: Path, extra: Sequence[str], tmux: bool = False
    ) -> list[str]: ...
    def start_detached(
        self, path: Path, extra: Sequence[str]
    ) -> str: ...  # feature auto-resume-after-usage-pause


class Doctor(Protocol):
    """Checks the machine's tools (`bull doctor`)."""

    def run(self) -> DoctorReport: ...


# feature gui
class AppKind(Enum):
    APP = "app"
    STACK = "stack"


@dataclass(frozen=True)
class AppEntry:
    """One app or stack repo in the per-user registry, as `bull apps` lists it."""

    name: str
    path: Path
    kind: AppKind
    exists: bool
    tmux_session: str
    running: bool
    night: str | None = None  # feature night-run: the unseen night line


class AppRegistry(Protocol):
    """The per-user app registry (`apps.json` in the user config folder)."""

    def record(self, root: Path, kind: AppKind) -> bool: ...  # True when it wrote
    def entries(self) -> list[AppEntry]: ...
    def forget(self, path: Path) -> None: ...


class Tmux(Protocol):
    """The tmux sessions `bull open --tmux` runs apps in."""

    def available(self) -> bool: ...
    def session_name(self, root: Path) -> str: ...
    def running(self, name: str) -> bool: ...
    def current_session(
        self,
    ) -> str | None: ...  # feature auto-resume-after-usage-pause
    def send_line(
        self, name: str, text: str
    ) -> None: ...  # feature auto-resume-after-usage-pause
