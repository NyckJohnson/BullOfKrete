"""Mocks of the notify contract, for tests and previews."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from bull.Modules.notify.Contracts import (
    AppDirectory,
    Notice,
    NoticeKind,
    NotifyApp,
    Outbox,
)
from bull.Modules.status.Contracts import Activity, SessionState

SAMPLE_APP = Path("/Users/sam/apps/pomodoro")
SAMPLE_OTHER_APP = Path("/Users/sam/apps/tally")


def sample_notices() -> list[Notice]:
    """Three notices from two apps, oldest first."""
    return [
        Notice(
            app=SAMPLE_APP,
            kind=NoticeKind.STOPPED,
            reason="asks: approve the memo",
            detail="The outline is ready: 6 modules, 4 journeys. Approve it?",
            time=datetime(2026, 12, 11, 21, 4, 12, tzinfo=UTC),
        ),
        Notice(
            app=SAMPLE_OTHER_APP,
            kind=NoticeKind.AT_THE_MAC,
            reason="needs you at the Mac",
            detail="Claude wants to run: uv sync",
            time=datetime(2026, 12, 11, 21, 9, 47, tzinfo=UTC),
        ),
        Notice(
            app=SAMPLE_APP,
            kind=NoticeKind.NIGHT,
            reason="night: 2 merged, 1 waiting",
            detail="",
            time=datetime(2026, 12, 12, 6, 30, 0, tzinfo=UTC),
        ),
    ]


class MockOutbox(Outbox):
    """An in-memory outbox; `running` sets `relay_running`, `error` makes calls raise."""

    def __init__(self, running: bool = True) -> None:
        self.running = running
        self.notices: list[tuple[str, Notice]] = []
        self.error: Exception | None = None
        self.calls: list[tuple[str, tuple[object, ...]]] = []
        self._next = 1

    def _check(self) -> None:
        if self.error is not None:
            raise self.error

    def relay_running(self) -> bool:
        self.calls.append(("relay_running", ()))
        self._check()
        return self.running

    def add(self, notice: Notice) -> bool:
        self.calls.append(("add", (notice,)))
        self._check()
        if not self.running:
            return False
        stamp = notice.time.strftime("%Y%m%dT%H%M%S")
        self.notices.append((f"{stamp}-{self._next:04d}", notice))
        self._next += 1
        return True

    def pending(self) -> list[tuple[str, Notice]]:
        self.calls.append(("pending", ()))
        self._check()
        return list(self.notices)

    def remove(self, notice_id: str) -> None:
        self.calls.append(("remove", (notice_id,)))
        self._check()
        self.notices = [(i, n) for i, n in self.notices if i != notice_id]


class MockAppDirectory(AppDirectory):
    """Two registered apps; `pomodoro` runs in tmux and is idle. Every answer is settable."""

    def __init__(self) -> None:
        self.app_list: list[NotifyApp] = [
            NotifyApp("pomodoro", SAMPLE_APP, "bull-pomodoro", True),
            NotifyApp("tally", SAMPLE_OTHER_APP, "bull-tally", False),
        ]
        self.sessions: dict[Path, SessionState] = {
            SAMPLE_APP: SessionState(
                asking=None,
                activity=Activity.IDLE,
                activity_since=datetime(2026, 12, 11, 21, 4, 12, tzinfo=UTC),
            ),
            SAMPLE_OTHER_APP: SessionState(
                asking=None,
                activity=Activity.WORKING,
                activity_since=datetime(2026, 12, 11, 21, 9, 30, tzinfo=UTC),
            ),
        }
        self.summaries: dict[Path, str] = {
            SAMPLE_APP: "pomodoro — stage 5, Timer unit 2: code-writer",
            SAMPLE_OTHER_APP: "tally — stage 4, waits for approval: the prototype",
        }
        self.error: Exception | None = None
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def _check(self) -> None:
        if self.error is not None:
            raise self.error

    def apps(self) -> list[NotifyApp]:
        self.calls.append(("apps", ()))
        self._check()
        return list(self.app_list)

    def session(self, path: Path) -> SessionState:
        self.calls.append(("session", (path,)))
        self._check()
        return self.sessions.get(path, SessionState(None, None, None))

    def summary(self, path: Path) -> str:
        self.calls.append(("summary", (path,)))
        self._check()
        return self.summaries.get(path, f"{path.name} — no status")
