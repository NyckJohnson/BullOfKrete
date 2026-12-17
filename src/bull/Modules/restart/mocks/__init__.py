"""Mocks of the restart contract, for tests (feature auto-resume-after-usage-pause)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.restart.Contracts import (
    Handoff,
    HandoffVerdict,
    PendingRestart,
    RestartKind,
    Restarts,
    SessionDriver,
)


class MockSessionDriver(SessionDriver):
    """tmux installed; the app's session runs and this process is inside it.

    `typed` holds each typed `(root, text)`, `started` each `(root, prompt)`. Set `error` to
    make `type_line` and `start` raise it.
    """

    def __init__(self) -> None:
        self.is_available = True
        self.is_running = True
        self.is_inside = True
        self.error: BullError | None = None
        self.typed: list[tuple[Path, str]] = []
        self.started: list[tuple[Path, str]] = []
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def available(self) -> bool:
        self.calls.append(("available", ()))
        return self.is_available

    def running(self, root: Path) -> bool:
        self.calls.append(("running", (root,)))
        return self.is_running

    def inside(self, root: Path) -> bool:
        self.calls.append(("inside", (root,)))
        return self.is_inside

    def type_line(self, root: Path, text: str) -> None:
        self.calls.append(("type_line", (root, text)))
        if self.error is not None:
            raise self.error
        self.typed.append((root, text))

    def start(self, root: Path, prompt: str) -> None:
        self.calls.append(("start", (root, prompt)))
        if self.error is not None:
            raise self.error
        self.started.append((root, prompt))


class MockRestarts(Restarts):
    """A usage restart pending for 14:05 today; every answer settable.

    Set `pending_restart`, `handoff_result`, `pause_line`, `stop_result` and `run_line` to
    change what the methods return, and `error` to make `handoff`, `run` raise it.
    """

    def __init__(self) -> None:
        self.pending_restart: PendingRestart | None = PendingRestart(
            kind=RestartKind.USAGE,
            reason="5-hour limit at 97%",
            since=datetime(2026, 12, 16, 9, 42, tzinfo=UTC),
            at=datetime(2026, 12, 16, 14, 5, tzinfo=UTC),
        )
        self.handoff_result: Handoff | None = None
        self.pause_line = "restarts by itself at 14:05"
        self.stop_result = False
        self.run_line = "restarted tally: 5-hour limit at 97%"
        self.error: BullError | None = None
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def pending(self) -> PendingRestart | None:
        self.calls.append(("pending", ()))
        return self.pending_restart

    def handoff(self, reason: str) -> Handoff:
        self.calls.append(("handoff", (reason,)))
        if self.error is not None:
            raise self.error
        if self.handoff_result is not None:
            return self.handoff_result
        return Handoff(verdict=HandoffVerdict.RESTART, reason=reason)

    def after_pause(self) -> str:
        self.calls.append(("after_pause", ()))
        return self.pause_line

    def after_resume(self) -> None:
        self.calls.append(("after_resume", ()))

    def on_stop(self) -> bool:
        self.calls.append(("on_stop", ()))
        return self.stop_result

    def run(self) -> str:
        self.calls.append(("run", ()))
        if self.error is not None:
            raise self.error
        return self.run_line
