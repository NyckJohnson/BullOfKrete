"""The session's open question and activity, in `.bull/run/session.json` (feature gui).

The file is machine-local and best-effort: `load` never raises for its content (missing,
unreadable or malformed → the empty state). It never touches status.json or the event log.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from bull.Modules.foundation.Contracts import AppLayout, Clock, FileFormatError, Files
from bull.Modules.status.Contracts import (
    Activity,
    Asking,
    SessionState,
    SessionStore,
    StatusError,
)
from bull.Modules.status.model import time_to_text

_FORMAT = 1
_EMPTY = SessionState(None, None, None)


class _Malformed(Exception):
    """A field of session.json doesn't have its documented shape (internal to `load`)."""


class LiveSessionStore(SessionStore):
    """Reads and writes `app.run_dir / "session.json"` through `Files.write_json`."""

    def __init__(self, app: AppLayout, files: Files, clock: Clock) -> None:
        self._app = app
        self._files = files
        self._clock = clock

    @property
    def _file(self) -> Path:
        return self._app.run_dir / "session.json"

    def load(self) -> SessionState:
        try:
            data = self._files.read_json(self._file)
        except (FileFormatError, OSError):
            # Unreadable (bad content, permissions, I/O error) → the empty state.
            return _EMPTY
        if data is None:
            return _EMPTY
        try:
            return _state_from_json(data)
        except _Malformed:
            return _EMPTY

    def ask(self, what: str) -> SessionState:
        text = what.strip()
        if not text:
            raise StatusError(
                "say what you are asking",
                'run `bull status asking "<what>"` with the question',
            )
        state = self.load()
        new = SessionState(
            Asking(text, self._now()), state.activity, state.activity_since
        )
        self._write(new)
        return new

    def clear_asking(self) -> SessionState:
        state = self.load()
        if state.asking is None:
            return state
        new = SessionState(None, state.activity, state.activity_since)
        self._write(new)
        return new

    def set_activity(
        self, activity: Activity, clear_asking: bool = False
    ) -> SessionState:
        state = self.load()
        asking = None if clear_asking else state.asking
        new = SessionState(asking, activity, self._now())
        self._write(new)
        return new

    def _now(self) -> datetime:
        """The clock's time in UTC; a naive time is taken to be UTC already."""
        now = self._clock.now()
        if now.tzinfo is None:
            return now.replace(tzinfo=UTC)
        return now.astimezone(UTC)

    def _write(self, state: SessionState) -> None:
        self._files.write_json(self._file, _state_to_json(state))


def _state_to_json(state: SessionState) -> dict[str, object]:
    asking: dict[str, object] | None = None
    if state.asking is not None:
        asking = {"what": state.asking.what, "since": time_to_text(state.asking.since)}
    return {
        "format": _FORMAT,
        "asking": asking,
        "activity": state.activity.value if state.activity is not None else None,
        "activity_since": (
            time_to_text(state.activity_since)
            if state.activity_since is not None
            else None
        ),
    }


def _state_from_json(data: object) -> SessionState:
    """The state in `data`; raises `_Malformed` on any shape that isn't format 1."""
    if not isinstance(data, dict):
        raise _Malformed
    fmt = data.get("format")
    if isinstance(fmt, bool) or fmt != _FORMAT:
        raise _Malformed
    return SessionState(
        _read_asking(data.get("asking")),
        _read_activity(data.get("activity")),
        _read_opt_time(data.get("activity_since")),
    )


def _read_asking(value: object) -> Asking | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise _Malformed
    what = value.get("what")
    if not isinstance(what, str):
        raise _Malformed
    since = _read_opt_time(value.get("since"))
    if since is None:
        raise _Malformed
    return Asking(what, since)


def _read_activity(value: object) -> Activity | None:
    if value is None:
        return None
    for member in Activity:
        if member.value == value:
            return member
    raise _Malformed


def _read_opt_time(value: object) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Malformed
    try:
        time = datetime.fromisoformat(value)
    except ValueError:
        raise _Malformed from None
    if time.tzinfo is None:
        raise _Malformed
    return time.astimezone(UTC)
