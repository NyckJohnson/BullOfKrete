"""notify contract: notices, the outbox and the app directory (feature phone-notifications)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Protocol

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.status.Contracts import SessionState


class NotifyError(BullError): ...  # a notify failure cli prints (e.g. not set up)


class NotifyUnreachable(BullError): ...  # no connection, timeout or a 5xx: retryable


class NotifyRateLimited(NotifyUnreachable):
    """Telegram answered 429 (too many requests): wait `retry_after` seconds.

    Feature relay-waits-out-telegram-rate-limits.
    """

    def __init__(self, message: str, retry_after: int, fix: str = "") -> None:
        super().__init__(message, fix)
        self.retry_after = retry_after

    retry_after: int  # seconds Telegram asks to wait (a 429's parameters.retry_after)


class NoticeKind(Enum):
    STOPPED = "stopped"  # the session finished its turn and waits (stop hook)
    AT_THE_MAC = "at-the-mac"  # a permission or choice prompt waits (notification hook)
    NIGHT = "night"  # the night run ended for the app
    RESTARTED = "restarted"  # feature auto-resume-after-usage-pause


@dataclass(frozen=True)
class Notice:
    app: Path  # the app's root
    kind: NoticeKind
    reason: str  # one line, e.g. "asks: approve the memo"
    detail: str  # the session's last message, the prompt's text, or ""
    time: datetime


class Outbox(Protocol):
    def relay_running(self) -> bool: ...
    def add(
        self, notice: Notice
    ) -> bool: ...  # False, nothing written, when no relay runs
    def pending(self) -> list[tuple[str, Notice]]: ...  # (id, notice), oldest first
    def remove(self, notice_id: str) -> None: ...


@dataclass(frozen=True)
class NotifyApp:
    name: str  # the folder name
    path: Path
    tmux_session: str
    running: bool  # its tmux session runs


class AppDirectory(Protocol):  # implemented in cli's wiring (appinit registry, status)
    def apps(
        self,
    ) -> list[NotifyApp]: ...  # registered apps (kind app) whose folder exists
    def session(self, path: Path) -> SessionState: ...
    def summary(self, path: Path) -> str: ...  # one line for `/status`


class RelayControl(Protocol):  # feature bull-open-starts-the-telegram-relay
    def start_background(
        self,
    ) -> int | None: ...  # the started relay's pid; None: not set up, or one runs
    def stop(self) -> int | None: ...  # the stopped relay's pid; None: no relay ran
    def last_log_line(self) -> str | None: ...  # relay.log's last non-empty line
