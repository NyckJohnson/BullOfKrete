"""restart contract: handoffs, usage-pause timers and session restarts.

Feature auto-resume-after-usage-pause.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Protocol

from bull.Modules.foundation.Contracts import BullError


class RestartError(BullError): ...  # a restart failure cli prints


class RestartKind(Enum):
    BOUNDARY = "boundary"  # a handoff: runs when the turn ends
    USAGE = "usage"  # a usage pause: runs when the timer fires


@dataclass(frozen=True)
class PendingRestart:
    kind: RestartKind
    reason: str
    since: datetime
    at: datetime | None  # USAGE: when the timer fires; BOUNDARY: None


class HandoffVerdict(Enum):
    RESTART = "RESTART"
    STOP = "STOP"


@dataclass(frozen=True)
class Handoff:
    verdict: HandoffVerdict
    reason: str  # RESTART: the handoff's reason; STOP: why it can't restart


class SessionDriver(
    Protocol
):  # implemented in cli's wiring (appinit's Tmux and AppInit)
    def available(self) -> bool: ...  # tmux is installed
    def running(self, root: Path) -> bool: ...  # the app's tmux session runs
    def inside(self, root: Path) -> bool: ...  # this process runs inside that session
    def type_line(self, root: Path, text: str) -> None: ...  # BullError on failure
    def start(
        self, root: Path, prompt: str
    ) -> None: ...  # detached; BullError on failure


class Restarts(Protocol):
    def pending(self) -> PendingRestart | None: ...
    def handoff(self, reason: str) -> Handoff: ...
    def after_pause(self) -> str: ...  # one line for `bull status pause`
    def after_resume(self) -> None: ...
    def on_stop(self) -> bool: ...  # True when it started a boundary restart
    def run(self) -> str: ...  # the restart itself; one line
