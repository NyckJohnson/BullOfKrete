"""The notices the STOP and NOTIFICATION hooks add to the outbox (feature phone-notifications)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from bull.Modules.foundation.Contracts import Clock
from bull.Modules.hooks.Contracts import HookEvent
from bull.Modules.notify.Contracts import Notice, NoticeKind, Outbox
from bull.Modules.restart.Contracts import RestartKind, Restarts
from bull.Modules.status.Contracts import (
    SessionStore,
    Status,
    StatusStore,
    UnitState,
)

_NIGHT_RECORD = "BULL_NIGHT_RECORD"
_AT_THE_MAC_REASON = "needs you at the Mac"


class StopNotices:
    """Builds the `stopped` and `at-the-mac` notices and adds them to the outbox.

    `app` is the app root (the notice's `app`). Inside a night run (`BULL_NIGHT_RECORD` set in
    `env`) neither method adds anything: the night reports for itself. A `BullError` or
    `OSError` from the stores or the outbox propagates; `LiveHooks` applies the best-effort rule.

    With `restarts` given, a "paused: <reason>" reason gains "; restarts at <HH:MM>" (local
    time) when a USAGE restart with a time is pending (feature auto-resume-after-usage-pause).
    Errors from `Restarts.pending()` propagate too.
    """

    def __init__(
        self,
        app: Path,
        outbox: Outbox,
        store: StatusStore,
        session: SessionStore,
        clock: Clock,
        env: Mapping[str, str],
        restarts: Restarts | None = None,
    ) -> None:
        self._app = app
        self._outbox = outbox
        self._store = store
        self._session = session
        self._clock = clock
        self._env = env
        self._restarts = restarts

    def stopped(self, event: HookEvent) -> None:
        """Adds STOP's `stopped` notice, its reason the first condition that holds."""
        if self._in_night():
            return
        self._add(NoticeKind.STOPPED, self._stop_reason(), event)

    def at_the_mac(self, event: HookEvent) -> None:
        """Adds NOTIFICATION's `at-the-mac` notice ("needs you at the Mac")."""
        if self._in_night():
            return
        self._add(NoticeKind.AT_THE_MAC, _AT_THE_MAC_REASON, event)

    def _in_night(self) -> bool:
        return _NIGHT_RECORD in self._env

    def _add(self, kind: NoticeKind, reason: str, event: HookEvent) -> None:
        notice = Notice(
            app=self._app,
            kind=kind,
            reason=reason,
            detail=event.message or "",
            time=self._clock.now(),
        )
        self._outbox.add(notice)

    def _stop_reason(self) -> str:
        """Open question, then pause, then approval wait, then first blocked unit."""
        asking = self._session.load().asking
        if asking is not None:
            return f"asks: {asking.what}"
        status = self._store.load()
        if status.pause is not None:
            return f"paused: {status.pause.reason}{self._restart_suffix()}"
        return _status_reason(status)

    def _restart_suffix(self) -> str:
        """ "; restarts at HH:MM" (local time) for a pending timed USAGE restart, else ""."""
        if self._restarts is None:
            return ""
        pending = self._restarts.pending()
        if (
            pending is None
            or pending.kind is not RestartKind.USAGE
            or pending.at is None
        ):
            return ""
        return f"; restarts at {pending.at.astimezone().strftime('%H:%M')}"


def _status_reason(status: Status) -> str:
    """The reason for a status without a pause."""
    if status.waiting is not None:
        waiting = status.waiting
        return (
            f"waits for approval: the {waiting.module} contract change ({waiting.what})"
        )
    for module in status.modules:  # status keeps modules in build order
        for unit in module.units:
            if unit.state is UnitState.BLOCKED:
                return f"blocked: {module.name} unit {unit.number}"
    return "waiting for you"
