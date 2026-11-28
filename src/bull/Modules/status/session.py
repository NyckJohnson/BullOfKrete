"""The session's open question and activity, in `.bull/run/session.json` (feature gui)."""

from __future__ import annotations

from bull.Modules.foundation.Contracts import AppLayout, Clock, Files
from bull.Modules.status.Contracts import Activity, SessionState, SessionStore


class LiveSessionStore(SessionStore):
    def __init__(self, app: AppLayout, files: Files, clock: Clock) -> None:
        self._app = app
        self._files = files
        self._clock = clock

    def load(self) -> SessionState:
        raise NotImplementedError(f"{type(self).__name__}.load (feature gui)")

    def ask(self, what: str) -> SessionState:
        raise NotImplementedError(f"{type(self).__name__}.ask (feature gui)")

    def clear_asking(self) -> SessionState:
        raise NotImplementedError(f"{type(self).__name__}.clear_asking (feature gui)")

    def set_activity(
        self, activity: Activity, clear_asking: bool = False
    ) -> SessionState:
        raise NotImplementedError(f"{type(self).__name__}.set_activity (feature gui)")
